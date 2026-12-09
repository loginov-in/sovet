import os

from flask import Flask, jsonify, request, render_template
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
        SQLALCHEMY_DATABASE_URI=os.getenv("DATABASE_URL"),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.getenv('SESSION_COOKIE_SECURE', 'true').lower() != 'false',
        MAX_CONTENT_LENGTH=32 * 1024,
        REQUIRE_EMAIL_VERIFICATION=os.getenv("REQUIRE_EMAIL_VERIFICATION") == "true",
        SMTP_HOST=os.getenv("SMTP_HOST", ""),
        SMTP_PORT=int(os.getenv("SMTP_PORT", "465")),
        SMTP_FROM=os.getenv("SMTP_FROM", ""),
        SMTP_USER=os.getenv("SMTP_USER", ""),
        SMTP_PASSWORD=os.getenv("SMTP_PASSWORD", ""),
        PRODUCTION=os.getenv('SOVET_ENV') == 'production',
        TRUSTED_PROXY_HOPS=int(os.getenv('TRUSTED_PROXY_HOPS', '0')),
        TRUSTED_HOSTS=[h.strip() for h in os.getenv('TRUSTED_HOSTS', '').split(',') if h.strip()] or None,
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
    )
    if config:
        app.config.update(config)
    if not app.config["SECRET_KEY"] or not app.config["SQLALCHEMY_DATABASE_URI"]:
        raise RuntimeError("SECRET_KEY and DATABASE_URL are required")
    if app.config["PRODUCTION"]:
        app.config["REQUIRE_EMAIL_VERIFICATION"] = True
        if not app.config["SMTP_HOST"] or not app.config["SMTP_FROM"]:
            raise RuntimeError("Production requires SMTP configuration")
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
        if request.endpoint == 'upload_avatar':
            request.max_content_length = 14 * 1024 * 1024 + 65536

    init_account(app)
    from organizations import init_organizations
    init_organizations(app)
    from permissions import init_permissions
    init_permissions(app)
    from tasks import init_tasks
    init_tasks(app)
    from settings import init_settings
    init_settings(app)
    from inbox import init_inbox
    init_inbox(app)
    from identity import init_identity
    init_identity(app)
    from audit import init_audit
    init_audit(app)

    @app.get("/")
    def index():
        return jsonify(service="sovet", version="1.0.0-rc.2")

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
