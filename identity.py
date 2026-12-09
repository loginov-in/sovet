import hashlib
import secrets
import smtplib
import ssl
from datetime import timedelta
from email.message import EmailMessage

from flask import abort, current_app, render_template, request, url_for
from sqlalchemy import delete, select
from werkzeug.security import generate_password_hash

from app import db
from account import allow_attempt, normalize_email
from models import AccountToken, User, utcnow


def send_code(email, code, purpose):
    cfg = current_app.config
    if not cfg["SMTP_HOST"] or not cfg["SMTP_FROM"]:
        raise RuntimeError("SMTP not configured")
    msg = EmailMessage()
    msg["From"] = cfg["SMTP_FROM"]
    msg["To"] = email
    msg["Subject"] = "SOVET — подтверждение почты" if purpose == "verify" else "SOVET — восстановление пароля"
    msg.set_content("Одноразовый код: " + code + "\nДействует 30 минут. Никому не передавайте код.")
    with smtplib.SMTP_SSL(cfg["SMTP_HOST"], cfg["SMTP_PORT"], timeout=10, context=ssl.create_default_context()) as client:
        if cfg["SMTP_USER"]:
            client.login(cfg["SMTP_USER"], cfg["SMTP_PASSWORD"])
        client.send_message(msg)


def issue(user, purpose):
    uid = user.id
    user = db.session.scalar(select(User).where(User.id == uid).with_for_update().execution_options(populate_existing=True))
    if (purpose == "verify" and user.email_verified) or (purpose == "reset" and not user.email_verified):
        return
    code = secrets.token_urlsafe(24)
    db.session.execute(delete(AccountToken).where(AccountToken.user_id == uid, AccountToken.purpose == purpose))
    db.session.add(AccountToken(digest=hashlib.sha256(code.encode()).hexdigest(), user_id=uid, purpose=purpose,
                                expires_at=utcnow()+timedelta(minutes=30), version=user.session_version))
    email = user.email
    db.session.commit()
    try:
        send_code(email, code, purpose)
    except (OSError, smtplib.SMTPException, RuntimeError):
        current_app.logger.warning("Account email delivery failed")


def consume(email, code, purpose, password=None):
    if not email or not 1 <= len(code) <= 128:
        return False
    user = db.session.scalar(select(User).where(User.email == email).with_for_update())
    if not user:
        return False
    row = db.session.scalar(select(AccountToken).where(AccountToken.digest == hashlib.sha256(code.encode()).hexdigest(),
        AccountToken.user_id == user.id, AccountToken.purpose == purpose,
        AccountToken.expires_at > utcnow(), AccountToken.version == user.session_version))
    if row is None or (purpose == "reset" and not user.email_verified):
        return False
    if purpose == "verify":
        user.email_verified = True
    else:
        user.password_hash = generate_password_hash(password)
        user.session_version += 1
    db.session.execute(delete(AccountToken).where(AccountToken.user_id == user.id))
    db.session.commit()
    return True


def init_identity(app):
    @app.route("/account/<purpose>", methods=["GET", "POST"])
    def account_code(purpose):
        if purpose not in ("verify", "reset"):
            abort(404)
        message = None
        if request.method == "POST":
            email = normalize_email(request.form.get("email", ""))
            if not allow_attempt("identity-ip", request.remote_addr or "unknown", 30) or not allow_attempt("identity-"+purpose, email or "invalid", 6):
                abort(429)
            if request.form.get("action") == "send":
                user = db.session.scalar(select(User).where(User.email == email)) if email else None
                if user:
                    issue(user, purpose)
                message = "Если аккаунт подходит для этой операции, код отправлен. Проверьте почту."
            else:
                password = request.form.get("password", "")
                if purpose == "reset" and (not 12 <= len(password) <= 128 or password != request.form.get("confirm")):
                    message = "Пароль: 12–128 символов; подтверждение должно совпадать."
                elif consume(email, request.form.get("code", "").strip(), purpose, password):
                    message = "Готово. Теперь можно войти."
                else:
                    message = "Код неверен, просрочен или уже использован."
        return render_template("identity.html", purpose=purpose, message=message)

    @app.get("/privacy")
    def privacy():
        return render_template("privacy.html")
