import hashlib
import secrets
from datetime import timedelta

import click
from flask import abort, render_template, request
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from werkzeug.security import generate_password_hash

from app import db
from account import allow_attempt, normalize_identifier, normalize_login
from models import AccountToken, User, utcnow


def init_identity(app):
    @app.cli.command("create-account")
    @click.option("--login", required=True)
    @click.password_option()
    def create_account(login, password):
        login = normalize_login(login)
        if not login or not 12 <= len(password) <= 128:
            raise click.ClickException("Invalid login or password length (12–128).")
        db.session.add(User(email=login, password_hash=generate_password_hash(password)))
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            raise click.ClickException("Account already exists.")

    @app.cli.command("issue-reset-code")
    @click.option("--login", required=True)
    def issue_reset_code(login):
        identifier = normalize_identifier(login)
        user = db.session.scalar(select(User).where(User.email == identifier).with_for_update())
        if user is None:
            raise click.ClickException("Account not found.")
        code = secrets.token_urlsafe(24)
        db.session.execute(delete(AccountToken).where(AccountToken.user_id == user.id))
        db.session.add(AccountToken(digest=hashlib.sha256(code.encode()).hexdigest(),
            user_id=user.id, purpose="reset", expires_at=utcnow()+timedelta(minutes=30), version=user.session_version))
        db.session.commit()
        click.echo(code)

    @app.route("/account/<purpose>", methods=["GET", "POST"])
    def account_code(purpose):
        if purpose != "reset":
            abort(404)
        message = None
        if request.method == "POST":
            identifier = normalize_identifier(request.form.get("login", ""))
            if not allow_attempt("reset-ip", request.remote_addr or "unknown", 30) or not allow_attempt("reset-account", identifier or "invalid", 6):
                abort(429)
            password = request.form.get("password", "")
            code = request.form.get("code", "").strip()
            if not 12 <= len(password) <= 128 or password != request.form.get("confirm"):
                message = "Пароль: 12–128 символов; подтверждение должно совпадать."
            else:
                user = db.session.scalar(select(User).where(User.email == identifier).with_for_update()) if identifier else None
                row = db.session.scalar(select(AccountToken).where(AccountToken.digest == hashlib.sha256(code.encode()).hexdigest(),
                    AccountToken.user_id == user.id, AccountToken.purpose == "reset",
                    AccountToken.expires_at > utcnow(), AccountToken.version == user.session_version)) if user and 1 <= len(code) <= 128 else None
                if row is None:
                    db.session.rollback()
                    message = "Код неверен, просрочен или уже использован."
                else:
                    user.password_hash = generate_password_hash(password)
                    user.session_version += 1
                    db.session.execute(delete(AccountToken).where(AccountToken.user_id == user.id))
                    db.session.commit()
                    message = "Готово. Теперь можно войти."
        return render_template("identity.html", purpose=purpose, message=message)

    @app.get("/privacy")
    def privacy():
        return render_template("privacy.html")
