import os
import re
import pytest
from flask_migrate import upgrade, downgrade
from sqlalchemy import select
from app import create_app, db
from models import User, AccountToken
import identity

def test_verification_and_reset(monkeypatch):
    codes = []
    monkeypatch.setattr(identity, "send_code", lambda email, code, purpose: codes.append(code))
    app = create_app({"TESTING": True, "SECRET_KEY": "test-only", "REQUIRE_EMAIL_VERIFICATION": True,
                      "SESSION_COOKIE_SECURE": False, "SQLALCHEMY_DATABASE_URI": os.getenv("TEST_DATABASE_URL", "sqlite:///:memory:")})
    with app.app_context():
        upgrade()
    try:
        c = app.test_client()
        def post(path, **data):
            token = re.search(r'name="csrf_token" value="([^"]+)"', c.get(path).text).group(1)
            return c.post(path, data={"csrf_token":token, **data})
        email = "test@example.com"
        pw = "test-password-1234"
        assert post("/register", email=email, password=pw, password_confirm=pw).location.endswith("/account/verify")
        assert c.get("/workspace").status_code == 302
        code = codes[-1]
        assert "Готово" in post("/account/verify", email=email, code=code).text
        assert "неверен" in post("/account/verify", email=email, code=code).text
        assert post("/login", email=email, password=pw).status_code == 302
        assert c.get("/workspace").status_code == 200
        other = app.test_client()
        token = re.search(r'name="csrf_token" value="([^"]+)"', other.get("/account/reset").text).group(1)
        other.post("/account/reset", data={"csrf_token":token,"email":email,"action":"send"})
        new = "new-password-1234"
        assert "Готово" in other.post("/account/reset", data={"csrf_token":token,"email":email,"code":codes[-1],"password":new,"confirm":new}).text
        assert c.get("/workspace").status_code == 302
        with app.app_context():
            assert db.session.scalar(select(User)).email_verified
            assert db.session.scalar(select(AccountToken)) is None
    finally:
        with app.app_context():
            db.session.rollback(); db.session.remove(); downgrade(revision="base")
