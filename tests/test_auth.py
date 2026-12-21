import os
import re

import pytest
from flask_migrate import upgrade, downgrade
from sqlalchemy import select
from werkzeug.security import check_password_hash
from app import create_app, db
from models import User, Organization, Invitation, utcnow
from datetime import timedelta
import hashlib
import secrets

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


def register(client, email="test-user", password=PASSWORD):
    raw = secrets.token_urlsafe(24)
    with client.application.app_context():
        org = db.session.scalar(select(Organization))
        if not org:
            org = Organization(name="Test", slug="test")
            db.session.add(org)
            db.session.flush()
        db.session.add(Invitation(organization_id=org.id, code_hash=hashlib.sha256(raw.encode()).hexdigest(),
            role="member", expires_at=utcnow()+timedelta(hours=1), max_uses=1))
        db.session.commit()
    return post(client, "/register", login=email, code=raw, password=password, password_confirm=password)


def test_registration_login_logout(client):
    assert register(client).status_code == 302
    with client.application.app_context():
        user = db.session.scalar(select(User))
        assert user.email == "test-user"
        assert user.password_hash != PASSWORD
        assert check_password_hash(user.password_hash, PASSWORD)
    assert client.get("/workspace").status_code == 200
    assert client.get("/logout").status_code == 405
    assert post(client, "/logout").status_code == 302
    assert client.get("/workspace").status_code == 302
    assert post(client, "/login", email="TEST-USER", password=PASSWORD).status_code == 302
    assert client.get("/workspace").status_code == 200


def test_csrf(client):
    assert client.post("/login", data={"email": "test-user", "password": PASSWORD}).status_code == 400


def test_invalid_registration(client):
    for password in ("aB3dE5f", "x" * 129):
        response = register(client, password=password)
        assert "от 8 до 128 символов" in response.text
    with client.application.app_context():
        assert db.session.scalar(select(User)) is None


def test_registration_with_eight_character_password(client):
    assert 'minlength="8"' in client.get("/register").text
    password = "aB3dE5f!"
    assert register(client, password=password).status_code == 302
    assert post(client, "/logout").status_code == 302
    assert post(client, "/login", login="test-user", password=password).status_code == 302


def test_duplicate_email(client):
    register(client)
    assert post(client, "/logout").status_code == 302
    response = register(client, "TEST-USER")
    assert response.status_code == 200
    with client.application.app_context():
        assert len(db.session.scalars(select(User)).all()) == 1


def test_bad_password_and_limit(client):
    for _ in range(8):
        response = post(client, "/login", email="test-user", password="wrong")
        assert "Неверный" in response.text
    assert post(client, "/login", email="test-user", password="wrong").status_code == 429


def test_protected_workspace(client):
    assert client.get("/workspace").status_code == 302


def test_old_session_revoked(client):
    register(client)
    with client.application.app_context():
        user = db.session.scalar(select(User))
        user.session_version += 1
        db.session.commit()
    assert client.get("/workspace").status_code == 302

def test_csrf_mismatch_fails_closed(client):
    other = client.application.test_client()
    foreign = re.search(r'name="csrf_token" value="([^"]+)"', other.get("/login").text).group(1)
    client.get("/login")
    result = client.post("/login", data={"csrf_token": foreign, "login": "test-user", "password": PASSWORD})
    assert result.status_code == 400
    assert "Обновите страницу" in result.text
    assert result.headers["Cache-Control"] == "no-store"
    with client.application.app_context():
        assert db.session.scalar(select(User)) is None
    assert client.post("/login", json={}).json["error"] == "csrf_invalid"
    assert register(client).status_code == 302

def test_initial_setup_one_time(client):
    client.application.config["SETUP_TOKEN"] = "a" * 64
    fields = dict(setup_token="wrong", login="first-owner", password=PASSWORD,
                  confirm=PASSWORD, name="Test school", slug="test-school", template="classic")
    assert post(client, "/setup", **fields).status_code == 403
    fields["setup_token"] = "a" * 64
    assert client.post("/setup", data=fields).status_code == 400
    fields.update(password="A7jF2z!", confirm="A7jF2z!")
    assert post(client, "/setup", **fields).status_code == 400
    fields.update(password="A7jF2z!x", confirm="A7jF2z!x")
    assert post(client, "/setup", **fields).status_code == 303
    assert client.get("/setup").status_code == 404
    assert post(client, "/login", login="first-owner", password=fields["password"]).status_code == 302
    assert "Test school" in client.get("/workspace").text

def test_setup_disabled(client):
    assert client.get("/setup").status_code == 404
