import os

from flask import Flask, jsonify, request
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from sqlalchemy import text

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
    )
    if config:
        app.config.update(config)
    if not app.config["SECRET_KEY"] or not app.config["SQLALCHEMY_DATABASE_URI"]:
        raise RuntimeError("SECRET_KEY and DATABASE_URL are required")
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

    @app.get("/")
    def index():
        return jsonify(service="sovet", version="0.8.0")

    @app.get("/health")
    def health():
        return jsonify(status="ok")

    @app.get("/ready")
    def ready():
        try:
            db.session.execute(text("SELECT 1"))
        except Exception:
            db.session.rollback()
            app.logger.warning("Database readiness check failed")
            return jsonify(status="unavailable"), 503
        return jsonify(status="ok")

    return app
