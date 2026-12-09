import os
import re

import pytest
from flask_migrate import upgrade, downgrade
from sqlalchemy import select
from werkzeug.security import check_password_hash
from app import create_app, db
from models import User

PASSWORD = "a-long-test-password"


@pytest.fixture
def client():
    app = create_app({
        "TESTING": True, "SECRET_KEY": "test-only",
        "SESSION_COOKIE_SECURE": False,
        "SQLALCHEMY_DATABASE_URI": os.getenv("TEST_DATABASE_URL", "sqlite:///:memory:"),
    })
    with app.app_context():
        upgrade()
    try:
        yield app.test_client()
    finally:
        with app.app_context():
            db.session.rollback()
            db.session.remove()
            downgrade(revision="base")


def post(client, path, **data):
    page = client.get("/workspace" if path == "/logout" else path)
    token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
    return client.post(path, data={"csrf_token": token, **data})


def register(client, email="test@example.com"):
    return post(client, "/register", email=email, password=PASSWORD, password_confirm=PASSWORD)


def test_registration_login_logout(client):
    assert register(client).status_code == 302
    with client.application.app_context():
        user = db.session.scalar(select(User))
        assert user.email == "test@example.com"
        assert user.password_hash != PASSWORD
        assert check_password_hash(user.password_hash, PASSWORD)
    assert client.get("/workspace").status_code == 200
    assert client.get("/logout").status_code == 405
    assert post(client, "/logout").status_code == 302
    assert client.get("/workspace").status_code == 302
    assert post(client, "/login", email="TEST@example.com", password=PASSWORD).status_code == 302
    assert client.get("/workspace").status_code == 200


def test_csrf(client):
    assert client.post("/login", data={"email": "test@example.com", "password": PASSWORD}).status_code == 400


def test_invalid_registration(client):
    response = post(client, "/register", email="test@example.com", password="short", password_confirm="short")
    assert "12" in response.text
    with client.application.app_context():
        assert db.session.scalar(select(User)) is None


def test_duplicate_email(client):
    register(client)
    assert post(client, "/logout").status_code == 302
    response = register(client, "TEST@example.com")
    assert response.status_code == 200
    with client.application.app_context():
        assert len(db.session.scalars(select(User)).all()) == 1


def test_bad_password_and_limit(client):
    for _ in range(8):
        response = post(client, "/login", email="test@example.com", password="wrong")
        assert "Неверная" in response.text
    assert post(client, "/login", email="test@example.com", password="wrong").status_code == 429


def test_protected_workspace(client):
    assert client.get("/workspace").status_code == 302


def test_old_session_revoked(client):
    register(client)
    with client.application.app_context():
        user = db.session.scalar(select(User))
        user.session_version += 1
        db.session.commit()
    assert client.get("/workspace").status_code == 302
