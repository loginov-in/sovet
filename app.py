import os
import hashlib
import base64

from flask import Flask, jsonify, request, render_template
from flask_wtf.csrf import CSRFError
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from sqlalchemy import text
from werkzeug.middleware.proxy_fix import ProxyFix
from datetime import timedelta
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory

db = SQLAlchemy()
migrate = Migrate()


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=os.getenv("SECRET_KEY"),
        SETUP_TOKEN=os.getenv("SETUP_TOKEN", ""),
        ALLOW_WORKSPACE_CREATION=os.getenv("ALLOW_WORKSPACE_CREATION", "false").lower() == "true",
        SQLALCHEMY_DATABASE_URI=os.getenv("DATABASE_URL"),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.getenv('SESSION_COOKIE_SECURE', 'true').lower() != 'false',
        MAX_CONTENT_LENGTH=32 * 1024,
        MFA_ENCRYPTION_KEY=os.getenv("MFA_ENCRYPTION_KEY", "") or (base64.urlsafe_b64encode(hashlib.sha256(os.environ["MFA_KEY_SEED"].encode()).digest()).decode() if os.getenv("MFA_KEY_SEED") else ""),
        PASSKEY_ORIGIN=os.getenv("PASSKEY_ORIGIN", ""),
        PASSKEY_RP_ID=os.getenv("PASSKEY_RP_ID", ""),
        PRODUCTION=os.getenv('SOVET_ENV') == 'production',
        TRUSTED_PROXY_HOPS=int(os.getenv('TRUSTED_PROXY_HOPS', '0')),
        TRUSTED_HOSTS=[h.strip() for h in os.getenv('TRUSTED_HOSTS', '').split(',') if h.strip()] or None,
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
        MOBILE_AUTH_REDIRECT_URI=os.getenv("MOBILE_AUTH_REDIRECT_URI", ""),
        MOBILE_ANDROID_PACKAGE=os.getenv("MOBILE_ANDROID_PACKAGE", ""),
        MOBILE_ANDROID_CERT_SHA256=os.getenv("MOBILE_ANDROID_CERT_SHA256", ""),
        SCHOOL_MEDIA_HOSTS=os.getenv("SCHOOL_MEDIA_HOSTS", ""),
        ENROLLMENT_LINKS_ENABLED=os.getenv("ENROLLMENT_LINKS_ENABLED") == "true",
        SCHOOL_JOIN_ENABLED=os.getenv("SCHOOL_JOIN_ENABLED") == "true",
    )
    if config:
        app.config.update(config)
    if not app.config["SECRET_KEY"] or not app.config["SQLALCHEMY_DATABASE_URI"]:
        raise RuntimeError("SECRET_KEY and DATABASE_URL are required")
    if app.config["PRODUCTION"]:
        if len(app.config["SECRET_KEY"]) < 32 or not app.config["SESSION_COOKIE_SECURE"] or not app.config["TRUSTED_HOSTS"]:
            raise RuntimeError("Production requires a strong secret, secure cookies and TRUSTED_HOSTS")
        if not app.config["SQLALCHEMY_DATABASE_URI"].startswith("postgresql"):
            raise RuntimeError("Production requires PostgreSQL")
    hops = app.config["TRUSTED_PROXY_HOPS"]
    if hops not in (0, 1):
        raise RuntimeError("Only zero or one explicitly trusted proxy is supported")
    if hops:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=hops, x_proto=hops)
    db.init_app(app)

    import models  # Register model metadata before migration commands.
    migrate.init_app(app, db)
    from account import init_account
    @app.before_request
    def upload_limit():
        if request.endpoint == "school_media_upload":
            from school_website import MEDIA_UPLOAD_LIMITS
            request.max_content_length = MEDIA_UPLOAD_LIMITS[request.view_args["kind"]] + 65536
            request.max_form_parts = 6
        if request.endpoint in ('upload_avatar', 'upload_organization_logo'):
            request.max_content_length = 14 * 1024 * 1024 + 65536
        if request.endpoint in ("school_website_editor", "school_website_preview"):
            request.max_content_length = 192 * 1024
        if request.endpoint == "school_join" and request.method == "POST":
            request.max_content_length = 8192

    init_account(app)
    from organizations import init_organizations
    init_organizations(app)
    from permissions import init_permissions
    init_permissions(app)
    from enrollment import init_enrollment
    init_enrollment(app)
    from events import init_events
    init_events(app)
    from initiatives import init_initiatives
    init_initiatives(app)
    from school_website import init_school_website
    init_school_website(app)
    from council import init_council
    init_council(app)
    from tasks import init_tasks
    init_tasks(app)
    from settings import init_settings
    init_settings(app)
    from passkeys import init_passkeys
    init_passkeys(app)
    from mfa import init_mfa
    init_mfa(app)
    from inbox import init_inbox
    init_inbox(app)
    from identity import init_identity
    init_identity(app)
    from initial_setup import init_setup, setup_available
    init_setup(app)
    from audit import init_audit
    init_audit(app)
    from mobile_auth import init_mobile_auth
    from mobile_api import init_mobile_api
    init_mobile_auth(app)
    init_mobile_api(app)

    @app.get("/")
    def index():
        if app.config["PRODUCTION"] and app.config["SETUP_TOKEN"]:
            from flask import redirect, url_for
            return redirect(url_for("initial_setup" if setup_available() else "login"))
        return jsonify(service="sovet", version="1.0.0-rc.4")

    @app.get("/health")
    def health():
        return jsonify(status="ok")

    @app.get("/ready")
    def ready():
        try:
            db.session.execute(text("SELECT 1"))
            if app.config["PRODUCTION"]:
                expected = ScriptDirectory("migrations").get_heads()
                with db.engine.connect() as connection:
                    actual = MigrationContext.configure(connection).get_current_heads()
                if set(actual) != set(expected):
                    return jsonify(status="migration_required"), 503
        except Exception:
            db.session.rollback()
            app.logger.warning("Database readiness check failed")
            return jsonify(status="unavailable"), 503
        return jsonify(status="ok")

    @app.errorhandler(CSRFError)
    def csrf_error(error):
        # Never replay a rejected POST or disable CSRF validation.
        if request.is_json or request.accept_mimetypes.best == "application/json":
            return jsonify(error="csrf_invalid", message="Обновите страницу и повторите действие."), 400
        return render_template("csrf_error.html"), 400

    @app.errorhandler(500)
    def internal_error(error):
        db.session.rollback()
        return render_template("error.html", status=500, message="Не удалось выполнить запрос. Попробуйте ещё раз."), 500

    @app.errorhandler(404)
    def not_found(error):
        return render_template("error.html", status=404, message="Страница не найдена или недоступна."), 404

    @app.errorhandler(403)
    def forbidden(error):
        return render_template("error.html", status=403, message="Недостаточно прав для этого действия."), 403

    return app
