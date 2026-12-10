"""WebAuthn using an explicitly configured origin and RP ID."""
import hashlib
import json
import secrets
from datetime import timedelta
from urllib.parse import urlsplit

from flask import abort, current_app, jsonify, request, session, url_for, redirect, flash
from flask_login import current_user, login_user
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash
from webauthn import (generate_registration_options, generate_authentication_options,
                      verify_registration_response, verify_authentication_response,
                      options_to_json, base64url_to_bytes)
from webauthn.helpers.structs import AuthenticatorSelectionCriteria, PublicKeyCredentialDescriptor, UserVerificationRequirement, ResidentKeyRequirement
from webauthn.helpers.exceptions import WebAuthnException

from app import db
from account import allow_attempt, normalize_identifier
from models import User, Passkey, PasskeyChallenge, utcnow
from organizations import organization_required


def configuration():
    origin = current_app.config["PASSKEY_ORIGIN"]
    rp = current_app.config["PASSKEY_RP_ID"]
    try:
        parsed = urlsplit(origin)
        valid = (parsed.hostname == rp and not parsed.username and not parsed.password
                 and not parsed.path and not parsed.query and not parsed.fragment
                 and (parsed.scheme == "https" or (not current_app.config["PRODUCTION"]
                      and parsed.scheme == "http" and rp == "localhost")))
        if valid and rp:
            return origin, rp
    except ValueError:
        pass
    return None


def require_origin():
    config = configuration()
    if not config or request.headers.get("Origin") != config[0]:
        abort(403)
    return config


def payload():
    data = request.get_json()
    if not isinstance(data, dict):
        abort(400)
    return data


def keys(user_id):
    return db.session.scalars(select(Passkey).where(Passkey.user_id == user_id).order_by(Passkey.id)).all()


def begin(user, purpose, options):
    token = secrets.token_urlsafe(32)
    digest = hashlib.sha256(token.encode()).hexdigest()
    db.session.execute(delete(PasskeyChallenge).where(PasskeyChallenge.expires_at <= utcnow()))
    db.session.add(PasskeyChallenge(digest=digest, user_id=user.id, purpose=purpose,
                   version=user.session_version, expires_at=utcnow()+timedelta(minutes=3)))
    db.session.commit()
    data = json.loads(options_to_json(options))
    session["passkey_pending"] = {"token": token, "challenge": data["challenge"], "purpose": purpose}
    return jsonify(data)


def consume(purpose):
    pending = session.pop("passkey_pending", None)
    if not pending or pending.get("purpose") != purpose:
        abort(400)
    digest = hashlib.sha256(pending["token"].encode()).hexdigest()
    row = db.session.execute(delete(PasskeyChallenge).where(
        PasskeyChallenge.digest == digest, PasskeyChallenge.purpose == purpose,
        PasskeyChallenge.expires_at > utcnow()).returning(
            PasskeyChallenge.user_id, PasskeyChallenge.version)).first()
    db.session.commit()
    if not row:
        abort(400)
    return row, base64url_to_bytes(pending["challenge"])


def locked_user(user_id):
    return db.session.scalar(select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True))


def init_passkeys(app):
    @app.context_processor
    def passkey_config():
        return {"passkeys_enabled": bool(configuration())}

    @app.post("/workspace/<int:organization_id>/passkeys/options")
    @organization_required
    def passkey_register_options(organization_id):
        _, rp = require_origin()
        data = payload()
        if not allow_attempt("passkey-register", str(current_user.id), 8):
            abort(429)
        user = locked_user(current_user.id)
        password = data.get("password")
        if not isinstance(password, str) or len(password) > 128 or not check_password_hash(user.password_hash, password):
            abort(403)
        existing = keys(user.id)
        if len(existing) >= 10:
            abort(400)
        options = generate_registration_options(rp_id=rp, rp_name="SOVET ID",
            user_id=str(user.id).encode(), user_name=user.email,
            exclude_credentials=[PublicKeyCredentialDescriptor(id=k.credential_id) for k in existing],
            authenticator_selection=AuthenticatorSelectionCriteria(
                resident_key=ResidentKeyRequirement.PREFERRED,
                user_verification=UserVerificationRequirement.REQUIRED))
        return begin(user, "register", options)

    @app.post("/workspace/<int:organization_id>/passkeys/verify")
    @organization_required
    def passkey_register_verify(organization_id):
        origin, rp = require_origin()
        data = payload()
        row, challenge = consume("register")
        user = locked_user(current_user.id)
        if row.user_id != user.id or row.version != user.session_version or len(keys(user.id)) >= 10:
            abort(403)
        try:
            verified = verify_registration_response(credential=data, expected_challenge=challenge,
                expected_rp_id=rp, expected_origin=origin, require_user_verification=True)
            if len(verified.credential_id) > 1024:
                abort(400)
            db.session.add(Passkey(user_id=user.id, credential_id=verified.credential_id,
                public_key=verified.credential_public_key, sign_count=verified.sign_count))
            db.session.commit()
        except (WebAuthnException, ValueError, TypeError, IntegrityError):
            db.session.rollback()
            abort(400)
        return jsonify(ok=True)

    @app.post("/workspace/<int:organization_id>/passkeys/<int:key_id>/remove")
    @organization_required
    def passkey_remove(organization_id, key_id):
        if not allow_attempt("passkey-remove", str(current_user.id), 8):
            abort(429)
        user = locked_user(current_user.id)
        password = request.form.get("password", "")
        if len(password) > 128 or not check_password_hash(user.password_hash, password):
            abort(403)
        key = db.session.get(Passkey, key_id)
        if not key or key.user_id != user.id:
            abort(404)
        db.session.delete(key)
        user.session_version += 1
        db.session.commit()
        session["session_version"] = user.session_version
        flash("Ключ доступа удалён.", "success")
        return redirect(url_for("settings_page", organization_id=organization_id, tab="security"), code=303)

    @app.post("/passkeys/login/options")
    def passkey_login_options():
        _, rp = require_origin()
        if current_user.is_authenticated:
            abort(400)
        data = payload()
        identifier = data.get("login", "")
        if not isinstance(identifier, str) or len(identifier) > 254:
            abort(400)
        identifier = normalize_identifier(identifier)
        if not allow_attempt("passkey-ip", request.remote_addr or "unknown", 50) or not allow_attempt("passkey-account", identifier or "invalid", 8):
            abort(429)
        user = db.session.scalar(select(User).where(User.email == identifier))
        existing = keys(user.id) if user else []
        # Unknown accounts return indistinguishable option shape with a random descriptor.
        options = generate_authentication_options(rp_id=rp,
            allow_credentials=[PublicKeyCredentialDescriptor(id=k.credential_id) for k in existing]
                or [PublicKeyCredentialDescriptor(id=secrets.token_bytes(32))],
            user_verification=UserVerificationRequirement.REQUIRED)
        if not existing:
            session.pop("passkey_pending", None)
            return jsonify(json.loads(options_to_json(options)))
        return begin(user, "login", options)

    @app.post("/passkeys/login/verify")
    def passkey_login_verify():
        origin, rp = require_origin()
        if current_user.is_authenticated:
            abort(400)
        data = payload()
        row, challenge = consume("login")
        user = locked_user(row.user_id)
        if not user or row.version != user.session_version:
            abort(403)
        try:
            credential_id = base64url_to_bytes(data.get("id", ""))
            key = db.session.scalar(select(Passkey).where(Passkey.user_id == user.id,
                Passkey.credential_id == credential_id).with_for_update())
            if not key:
                abort(403)
            verified = verify_authentication_response(credential=data, expected_challenge=challenge,
                expected_rp_id=rp, expected_origin=origin, credential_public_key=key.public_key,
                credential_current_sign_count=key.sign_count, require_user_verification=True)
            key.sign_count = verified.new_sign_count
            db.session.commit()
        except (WebAuthnException, ValueError, TypeError):
            db.session.rollback()
            abort(400)
        session.clear()
        login_user(user)
        session.permanent = True
        session["session_version"] = user.session_version
        return jsonify(redirect=url_for("workspace"))
