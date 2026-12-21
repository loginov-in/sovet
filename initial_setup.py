"""One-time owner bootstrap, enabled only by a private deployment token."""
import hmac
import re
from flask import abort, current_app, redirect, render_template, request, url_for
from sqlalchemy import select, text
from werkzeug.security import generate_password_hash
from app import db
from account import allow_attempt, normalize_login, valid_password_length
from models import User, Organization, Membership
from council import TEMPLATES, seed_structure

def setup_available():
    return (len(current_app.config.get("SETUP_TOKEN", "")) >= 32
            and db.session.scalar(select(User.id).limit(1)) is None
            and db.session.scalar(select(Organization.id).limit(1)) is None)

def init_setup(app):
    @app.route("/setup", methods=["GET", "POST"])
    def initial_setup():
        if not setup_available():
            abort(404)
        if request.method == "GET":
            return render_template("initial_setup.html", templates=TEMPLATES)
        if not allow_attempt("setup-ip", request.remote_addr or "unknown", 10):
            abort(429)
        supplied = request.form.get("setup_token", "")
        if not hmac.compare_digest(supplied.encode(), current_app.config["SETUP_TOKEN"].encode()):
            return render_template("initial_setup.html", templates=TEMPLATES, error="Неверный код настройки."), 403
        login = normalize_login(request.form.get("login", ""))
        password = request.form.get("password", "")
        name = request.form.get("name", "").strip()
        slug = request.form.get("slug", "").strip()
        template = request.form.get("template", "classic")
        if not (login and valid_password_length(password) and password == request.form.get("confirm")
                and 1 <= len(name) <= 200 and not any(ord(c) < 32 for c in name)
                and len(slug) <= 100 and re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug)
                and template in TEMPLATES):
            return render_template("initial_setup.html", templates=TEMPLATES, error="Проверьте поля и пароль."), 400
        # Serialize first-owner creation across all production workers.
        if db.engine.dialect.name == "postgresql":
            db.session.execute(text("SELECT pg_advisory_xact_lock(14092028)"))
        elif current_app.config["TESTING"]:
            db.session.execute(text("BEGIN IMMEDIATE"))
        else:
            abort(503)
        if not setup_available():
            db.session.rollback()
            abort(404)
        user = User(email=login, password_hash=generate_password_hash(password))
        org = Organization(name=name, slug=slug, kind="school")
        db.session.add_all([user, org])
        db.session.flush()
        db.session.add(Membership(user_id=user.id, organization_id=org.id, role="owner"))
        seed_structure(org.id, template)
        db.session.commit()
        return redirect(url_for("login"), code=303)
