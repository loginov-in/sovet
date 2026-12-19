"""TOTP enrollment, login gate and one-time recovery codes."""
import hashlib
import hmac
import io
import re
import secrets
import time
from datetime import timedelta

import pyotp
import qrcode
from cryptography.fernet import Fernet, InvalidToken
from flask import abort, current_app, flash, g, redirect, render_template, request, send_file, session, url_for
from flask_login import current_user, login_user
from sqlalchemy import delete, select
from werkzeug.security import check_password_hash

from app import db
from account import allow_attempt
from models import User, TotpFactor, RecoveryCode, utcnow
from organizations import organization_required


def cipher():
    try:
        return Fernet(current_app.config["MFA_ENCRYPTION_KEY"].encode())
    except (ValueError, TypeError):
        return None


def factor(user_id):
    return db.session.get(TotpFactor, user_id)


def locked_user(user_id):
    return db.session.scalar(select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True))


def secret(row):
    box = cipher()
    if not box:
        abort(503)
    try:
        return box.decrypt(row.encrypted_secret).decode()
    except InvalidToken:
        abort(503)


def active(user_id):
    row = factor(user_id)
    return bool(row and row.enabled)


def check_totp(row, code):
    if not re.fullmatch(r"[0-9]{6}", code):
        return False
    totp = pyotp.TOTP(secret(row))
    step = int(time.time()) // 30
    for candidate in (step, step-1, step+1):
        if candidate > row.last_step and hmac.compare_digest(totp.generate_otp(candidate), code):
            row.last_step = candidate
            return True
    return False


def recovery_digest(code):
    return hashlib.sha256(code.strip().lower().encode()).hexdigest()


def check_recovery(user_id, code):
    if not re.fullmatch(r"[0-9a-fA-F]{32}", code):
        return False
    return db.session.execute(delete(RecoveryCode).where(
        RecoveryCode.user_id == user_id, RecoveryCode.digest == recovery_digest(code)
    ).returning(RecoveryCode.digest)).scalar_one_or_none() is not None


def finish_primary(user):
    # Caller holds the user lock and has verified the first factor.
    uid, version = user.id, user.session_version
    needs_mfa = active(uid)
    db.session.commit()
    destination = (session.pop("mobile_after_login", None)
                   or session.pop("event_after_login", None) or url_for("workspace"))
    session.clear()
    if needs_mfa:
        session["mfa_pending"] = {"uid": uid, "version": version, "expires": int(time.time())+300}
        session["mfa_pending"]["destination"] = destination
        return url_for("mfa_login")
    login_user(user)
    session.permanent = True
    session["session_version"] = version
    return destination


def settings_redirect(org):
    return redirect(url_for("settings_page", organization_id=org, tab="totp"), code=303)


def recent_pending(row):
    if not row or row.enabled:
        return False
    expires = row.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=utcnow().tzinfo)
    return expires > utcnow()


def init_mfa(app):
    @app.route("/login/verify", methods=["GET", "POST"])
    def mfa_login():
        if current_user.is_authenticated:
            return redirect(url_for("workspace"))
        pending = session.get("mfa_pending")
        if not pending or pending["expires"] < time.time():
            session.clear()
            return redirect(url_for("login"))
        error = None
        if request.method == "POST":
            if not allow_attempt("mfa-ip", request.remote_addr or "unknown", 40) or not allow_attempt("mfa-user", str(pending["uid"]), 8):
                session.clear()
                abort(429)
            user = locked_user(pending["uid"])
            row = factor(user.id) if user else None
            if not user or user.session_version != pending["version"] or not row or not row.enabled:
                session.clear()
                return redirect(url_for("login"))
            code = request.form.get("code", "").strip()
            if check_totp(row, code) or check_recovery(user.id, code):
                version = user.session_version
                db.session.commit()
                session.clear()
                login_user(user)
                session.permanent = True
                session["session_version"] = version
                return redirect(pending.get("destination") or url_for("workspace"))
            error = "Неверный или уже использованный код."
        return render_template("mfa_login.html", error=error)

    @app.post("/workspace/<int:organization_id>/mfa/start")
    @organization_required
    def mfa_start(organization_id):
        box = cipher()
        if not box:
            abort(503)
        if not allow_attempt("mfa-settings", str(current_user.id), 8):
            abort(429)
        user = locked_user(current_user.id)
        password = request.form.get("password", "")
        if len(password) > 128 or not check_password_hash(user.password_hash, password):
            abort(403)
        row = factor(user.id)
        if row and row.enabled:
            abort(409)
        encrypted = box.encrypt(pyotp.random_base32().encode())
        if row:
            row.encrypted_secret = encrypted
            row.expires_at = utcnow()+timedelta(minutes=10)
            row.last_step = -1
        else:
            db.session.add(TotpFactor(user_id=user.id, encrypted_secret=encrypted,
                enabled=False, expires_at=utcnow()+timedelta(minutes=10), last_step=-1))
        db.session.commit()
        session["mfa_enroll"] = user.session_version
        return settings_redirect(organization_id)

    @app.get("/workspace/<int:organization_id>/mfa/qr")
    @organization_required
    def mfa_qr(organization_id):
        row = factor(current_user.id)
        if session.get("mfa_enroll") != current_user.session_version or not recent_pending(row):
            abort(404)
        uri = pyotp.TOTP(secret(row)).provisioning_uri(name=current_user.email, issuer_name="SOVET ID")
        output = io.BytesIO()
        qrcode.make(uri).save(output, format="PNG")
        output.seek(0)
        return send_file(output, mimetype="image/png", max_age=0)

    @app.post("/workspace/<int:organization_id>/mfa/confirm")
    @organization_required
    def mfa_confirm(organization_id):
        if not allow_attempt("mfa-confirm", str(current_user.id), 8):
            abort(429)
        user = locked_user(current_user.id)
        row = factor(user.id)
        if session.get("mfa_enroll") != user.session_version or not recent_pending(row):
            abort(400)
        if not check_totp(row, request.form.get("code", "").strip()):
            flash("Неверный код. Попробуйте новый код из приложения.", "error")
            return settings_redirect(organization_id)
        codes = [secrets.token_hex(16) for _ in range(8)]
        db.session.execute(delete(RecoveryCode).where(RecoveryCode.user_id == user.id))
        db.session.add_all([RecoveryCode(user_id=user.id, digest=recovery_digest(c)) for c in codes])
        row.enabled = True
        user.session_version += 1
        db.session.commit()
        session.pop("mfa_enroll", None)
        session["session_version"] = user.session_version
        return render_template("mfa_recovery.html", organization=g.organization, role=g.membership.role,
                               tab="totp", codes=codes)

    @app.post("/workspace/<int:organization_id>/mfa/disable")
    @organization_required
    def mfa_disable(organization_id):
        if not allow_attempt("mfa-settings", str(current_user.id), 8):
            abort(429)
        user = locked_user(current_user.id)
        row = factor(user.id)
        password = request.form.get("password", "")
        code = request.form.get("code", "").strip()
        if not row or not row.enabled or len(password) > 128 or not check_password_hash(user.password_hash, password):
            abort(403)
        if not (check_totp(row, code) or check_recovery(user.id, code)):
            abort(403)
        db.session.delete(row)
        db.session.execute(delete(RecoveryCode).where(RecoveryCode.user_id == user.id))
        user.session_version += 1
        db.session.commit()
        session["session_version"] = user.session_version
        flash("Двухфакторная защита отключена. Остальные сессии завершены.", "success")
        return settings_redirect(organization_id)
