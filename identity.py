import hashlib
import secrets
from datetime import timedelta

import click
from flask import abort, make_response, redirect, render_template, request, url_for
from sqlalchemy import delete, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from werkzeug.security import generate_password_hash

from app import db
from account import allow_attempt, normalize_identifier, normalize_login, valid_password_length, MIN_PASSWORD_LENGTH, MAX_PASSWORD_LENGTH
from models import AccountToken, PasswordResetRequest, PASSWORD_RESET_REQUEST_TTL, User, utcnow


def init_identity(app):
    @app.cli.command("create-account")
    @click.option("--login", required=True)
    @click.password_option()
    def create_account(login, password):
        login = normalize_login(login)
        if not login or not valid_password_length(password):
            raise click.ClickException(f"Invalid login or password length ({MIN_PASSWORD_LENGTH}–{MAX_PASSWORD_LENGTH}).")
        db.session.add(User(email=login, password_hash=generate_password_hash(password)))
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            raise click.ClickException("Account already exists.")

    @app.cli.command("list-reset-requests")
    @click.option("--limit", type=click.IntRange(1, 200), default=50, show_default=True)
    def list_reset_requests(limit):
        pending = db.session.execute(
            select(User.email, PasswordResetRequest.created_at)
            .join(PasswordResetRequest, PasswordResetRequest.user_id == User.id)
            .where(PasswordResetRequest.created_at > utcnow() - PASSWORD_RESET_REQUEST_TTL,
                   PasswordResetRequest.version == User.session_version)
            .order_by(PasswordResetRequest.created_at.desc(), User.id)
            .limit(limit)
        )
        for identifier, created_at in pending:
            click.echo(f"{created_at.isoformat()}\t{identifier}")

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
        db.session.execute(delete(PasswordResetRequest).where(PasswordResetRequest.user_id == user.id))
        db.session.commit()
        click.echo(code)

    @app.route("/account/recovery", methods=["GET", "POST"])
    def request_password_reset():
        if request.method == "POST":
            identifier = normalize_identifier(request.form.get("login", ""))
            if not allow_attempt("recovery-request-ip", request.remote_addr or "unknown", 30):
                abort(429)
            if identifier and allow_attempt("recovery-request-account", identifier, 4):
                user = db.session.scalar(select(User).where(User.email == identifier).with_for_update())
                if user is not None:
                    now = utcnow()
                    insert = pg_insert if db.engine.dialect.name == "postgresql" else sqlite_insert
                    db.session.execute(insert(PasswordResetRequest).values(
                        user_id=user.id, created_at=now, version=user.session_version,
                    ).on_conflict_do_update(
                        index_elements=[PasswordResetRequest.user_id],
                        set_={"created_at": now, "version": user.session_version},
                        where=or_(PasswordResetRequest.created_at <= now - PASSWORD_RESET_REQUEST_TTL,
                                  PasswordResetRequest.version != user.session_version),
                    ))
                    db.session.commit()
            return redirect(url_for("request_password_reset", submitted=1), code=303)
        response = make_response(render_template("recovery_request.html", submitted=request.args.get("submitted") == "1"))
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.route("/account/<purpose>", methods=["GET", "POST"])
    def account_code(purpose):
        if purpose != "reset":
            abort(404)
        message = None
        complete = False
        if request.method == "POST":
            identifier = normalize_identifier(request.form.get("login", ""))
            if not allow_attempt("reset-ip", request.remote_addr or "unknown", 30) or not allow_attempt("reset-account", identifier or "invalid", 6):
                abort(429)
            password = request.form.get("password", "")
            code = request.form.get("code", "").strip()
            if not valid_password_length(password) or password != request.form.get("confirm"):
                message = f"Пароль: {MIN_PASSWORD_LENGTH}–{MAX_PASSWORD_LENGTH} символов; подтверждение должно совпадать."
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
                    db.session.execute(delete(PasswordResetRequest).where(PasswordResetRequest.user_id == user.id))
                    db.session.commit()
                    complete = True
                    message = "Готово. Теперь можно войти."
        response = make_response(render_template("identity.html", purpose=purpose, message=message, complete=complete))
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/privacy")
    def privacy():
        return render_template("privacy.html")
