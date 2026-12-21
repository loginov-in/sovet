import os
import re
from flask_migrate import upgrade, downgrade
from sqlalchemy import select
from app import create_app, db
from models import User, AccountToken, PasswordResetRequest, PASSWORD_RESET_REQUEST_TTL, utcnow

def test_operator_reset_and_closed_registration():
    app = create_app({"TESTING": True, "SECRET_KEY": "test-only", "SESSION_COOKIE_SECURE": False,
                      "SQLALCHEMY_DATABASE_URI": os.getenv("TEST_DATABASE_URL", "sqlite:///:memory:")})
    with app.app_context():
        upgrade()
    try:
        runner = app.test_cli_runner()
        assert runner.invoke(args=["create-account","--login","test-user"], input="aB4cD6e!\naB4cD6e!\n").exit_code == 0
        c = app.test_client()
        def post(client, path, **data):
            token = re.search(r'name="csrf_token" value="([^"]+)"', client.get(path).text).group(1)
            return client.post(path, data={"csrf_token":token, **data})
        pw = "aB4cD6e!"
        assert post(c, "/register", login="other-user", password=pw, password_confirm=pw).status_code == 200
        assert post(c, "/login", login="test-user", password=pw).status_code == 302
        assert "Забыли пароль?" in app.test_client().get("/login").text
        assert 'href="/account/recovery"' in app.test_client().get("/login").text
        recovery = app.test_client()
        assert recovery.post("/account/recovery", data={"login": "test-user"}).status_code == 400
        known = post(recovery, "/account/recovery", login="test-user")
        unknown = post(recovery, "/account/recovery", login="unknown-user")
        repeated = post(recovery, "/account/recovery", login="test-user")
        assert known.status_code == unknown.status_code == repeated.status_code == 303
        assert known.location == unknown.location == repeated.location
        assert "Если такой аккаунт есть" in recovery.get(known.location).text
        with app.app_context():
            assert len(db.session.scalars(select(PasswordResetRequest)).all()) == 1
            assert db.session.scalar(select(AccountToken)) is None
            pending = db.session.scalar(select(PasswordResetRequest))
            pending.created_at = utcnow() - PASSWORD_RESET_REQUEST_TTL
            db.session.commit()
        assert "test-user" not in runner.invoke(args=["list-reset-requests"]).output
        assert post(recovery, "/account/recovery", login="test-user").status_code == 303
        assert "test-user" in runner.invoke(args=["list-reset-requests"]).output
        result = runner.invoke(args=["issue-reset-code","--login","test-user"])
        assert result.exit_code == 0
        code = result.output.strip()
        assert "test-user" not in runner.invoke(args=["list-reset-requests"]).output
        other = app.test_client()
        assert post(other, "/login", login="test-user", password=code).status_code == 200
        assert "8–128 символов" in post(other, "/account/reset", login="test-user", code=code,
                                          password="xY2mJ7?", confirm="xY2mJ7?").text
        new = "xY2mJ7?o"
        assert "Готово" in post(other, "/account/reset", login="test-user", code=code, password=new, confirm=new).text
        assert "неверен" in post(other, "/account/reset", login="test-user", code=code, password=new, confirm=new).text
        assert c.get("/workspace").status_code == 302
        assert post(other, "/login", login="test-user", password=new).status_code == 302
        with app.app_context():
            assert len(db.session.scalars(select(User)).all()) == 1
            assert db.session.scalar(select(AccountToken)) is None
    finally:
        with app.app_context():
            db.session.rollback(); db.session.remove(); downgrade(revision="base")
