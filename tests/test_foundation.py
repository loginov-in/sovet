import pytest
from sqlalchemy.exc import OperationalError
from app import create_app, db


@pytest.fixture
def app():
    return create_app({"TESTING": True, "SECRET_KEY": "test-only",
                       "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})


def test_index(app):
    assert app.test_client().get("/").json["service"] == "sovet"


def test_health(app):
    assert app.test_client().get("/health").json == {"status": "ok"}


def test_ready(app):
    assert app.test_client().get("/ready").status_code == 200


def test_database_unavailable(app, monkeypatch):
    def fail(*args, **kwargs):
        raise OperationalError("SELECT 1", {}, Exception("test failure"))
    monkeypatch.setattr(db.session, "execute", fail)
    assert app.test_client().get("/ready").status_code == 503


def test_missing_config():
    with pytest.raises(RuntimeError):
        create_app({"SECRET_KEY": None, "SQLALCHEMY_DATABASE_URI": None})


def test_production_requires_secure_config():
    with pytest.raises(RuntimeError):
        create_app({"PRODUCTION": True, "SECRET_KEY": "short",
                    "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:", "SESSION_COOKIE_SECURE": False})


def test_security_headers_and_error(app):
    response = app.test_client().get("/missing")
    assert response.status_code == 404
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Cache-Control"] == "no-store"
    assert "camera=()" in response.headers["Permissions-Policy"]
