import hashlib
import hmac
import time
import re

from email_validator import EmailNotValidError, validate_email
from flask import (
    current_app, redirect, render_template, request, session, url_for,
)
from flask_login import LoginManager, current_user, login_required, login_user, logout_user
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from app import db
from models import User, LoginAttempt, Invitation, Membership, utcnow

login_manager = LoginManager()
csrf = CSRFProtect()
DUMMY_HASH = generate_password_hash("not-a-real-user-password")
WINDOW_SECONDS = 900


def normalize_email(value):
    try:
        return validate_email(value.strip(), check_deliverability=False).normalized.casefold()
    except EmailNotValidError:
        return None


def normalize_login(value):
    value = value.strip().casefold()
    return value if re.fullmatch(r"[a-z0-9][a-z0-9_.-]{2,63}", value) else None


def normalize_identifier(value):
    return normalize_login(value) or normalize_email(value)


def allow_attempt(scope, identifier, limit):
    # Shared database counter: works across Gunicorn processes.
    # Do not trust X-Forwarded-For without explicit trusted proxy configuration.
    key = hmac.new(
        current_app.secret_key.encode(),
        f"{scope}:{identifier}".encode(),
        hashlib.sha256,
    ).hexdigest()
    window = int(time.time()) // WINDOW_SECONDS
    insert = pg_insert if db.engine.dialect.name == "postgresql" else sqlite_insert
    stmt = insert(LoginAttempt).values(key=key, window=window, count=1)
    stmt = stmt.on_conflict_do_update(
        index_elements=["key", "window"],
        set_={"count": LoginAttempt.count + 1},
        where=LoginAttempt.count < limit,
    ).returning(LoginAttempt.count)
    result = db.session.execute(stmt).scalar_one_or_none()
    db.session.execute(delete(LoginAttempt).where(LoginAttempt.window < window - 1))
    db.session.commit()
    return result is not None


def init_account(app):
    login_manager.init_app(app)
    login_manager.login_view = "login"
    csrf.init_app(app)

    @login_manager.user_loader
    def load_user(user_id):
        try:
            user = db.session.get(User, int(user_id))
            if user is not None and session.get("session_version") == user.session_version:
                return user
            return None
        except (ValueError, TypeError):
            return None

    @app.after_request
    def security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if app.config.get("PRODUCTION"):
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        response.headers.setdefault("Content-Security-Policy",
                                    "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
        if request.endpoint not in {"static", "health", "ready"}:
            response.headers["Cache-Control"] = "no-store"
        if request.endpoint == "static" and response.status_code >= 400:
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if current_user.is_authenticated:
            return redirect(url_for("workspace"))
        error = None
        if request.method == "POST":
            email = normalize_identifier(request.form.get("login", request.form.get("email", "")))
            password = request.form.get("password", "")
            ip = request.remote_addr or "unknown"
            if not allow_attempt("login-ip", ip, 50) or not allow_attempt("login-account", email or "invalid", 8):
                return render_template("login.html", error="Слишком много попыток. Повторите позже."), 429
            user = db.session.scalar(select(User).where(User.email == email)) if email else None
            valid = len(password) <= 128 and check_password_hash(user.password_hash if user else DUMMY_HASH, password)
            if user and valid:
                session.clear()
                login_user(user)
                session.permanent = True
                session['session_version'] = user.session_version
                return redirect(url_for("workspace"))
            error = "Неверный логин или пароль."
        return render_template("login.html", error=error)

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if current_user.is_authenticated:
            return redirect(url_for("workspace"))
        error = None
        if request.method == "POST":
            if not allow_attempt("register-ip", request.remote_addr or "unknown", 10):
                return render_template("register.html", error="Слишком много попыток. Повторите позже."), 429
            email = normalize_email(request.form.get("email", ""))
            password = request.form.get("password", "")
            if not email:
                error = "Введите корректную электронную почту."
            elif not 12 <= len(password) <= 128:
                error = "Пароль должен содержать от 12 до 128 символов."
            elif password != request.form.get("password_confirm", ""):
                error = "Пароли не совпадают."
            else:
                user = User(email=email, password_hash=generate_password_hash(password))
                db.session.add(user)
                try:
                    db.session.commit()
                except IntegrityError:
                    db.session.rollback()
                    error = "Не удалось создать аккаунт. Попробуйте войти."
                else:
                    if app.config["REQUIRE_EMAIL_VERIFICATION"]:
                        from identity import issue
                        issue(user, "verify")
                        return redirect(url_for("account_code", purpose="verify"))
                    session.clear()
                    login_user(user)
                    session.permanent = True
                    session['session_version'] = user.session_version
                    return redirect(url_for("workspace"))
        return render_template("register.html", error=error)

    @app.post("/logout")
    @login_required
    def logout():
        logout_user()
        session.clear()
        return redirect(url_for("login"))            login = normalize_login(request.form.get("login", ""))
            password = request.form.get("password", "")
            code = request.form.get("code", "").strip()
            if not login:
                error = "Логин: 3–64 символа, латиница, цифры, точка, дефис или подчёркивание."
            elif not 12 <= len(password) <= 128:
                error = "Пароль должен содержать от 12 до 128 символов."
            elif password != request.form.get("password_confirm", ""):
                error = "Пароли не совпадают."
            elif not 1 <= len(code) <= 128:
                error = "Нужен индивидуальный код регистрации."
            else:
                invite = db.session.execute(update(Invitation).where(
                    Invitation.code_hash == hashlib.sha256(code.encode()).hexdigest(),
                    Invitation.revoked_at.is_(None), Invitation.expires_at > utcnow(),
                    Invitation.max_uses == 1, Invitation.use_count == 0,
                ).values(use_count=1).returning(Invitation.organization_id, Invitation.role)).first()
                if not invite:
                    db.session.rollback()
                    error = "Код недействителен, просрочен или уже использован."
                else:
                    user = User(email=login, password_hash=generate_password_hash(password))
                    db.session.add(user)
                    try:
                        db.session.flush()
                        db.session.add(Membership(user_id=user.id, organization_id=invite.organization_id, role=invite.role))
                        db.session.commit()
                    except IntegrityError:
                        db.session.rollback()
                        error = "Не удалось создать аккаунт. Выберите другой логин."
                    else:
                        session.clear()
                        login_user(user)
                        session.permanent = True
                        session["session_version"] = user.session_version
                        return redirect(url_for("workspace"))
        return render_template("register.html", error=error)

    @app.post("/logout")
    @login_required
    def logout():
        logout_user()
        session.clear()
        return redirect(url_for("login"))
