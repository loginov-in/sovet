import os
import re
from flask_migrate import upgrade, downgrade
from sqlalchemy import select
from app import create_app, db
from models import User, AccountToken

def test_operator_reset_and_closed_registration():
    app = create_app({"TESTING": True, "SECRET_KEY": "test-only", "SESSION_COOKIE_SECURE": False,
                      "SQLALCHEMY_DATABASE_URI": os.getenv("TEST_DATABASE_URL", "sqlite:///:memory:")})
    with app.app_context():
        upgrade()
    try:
        runner = app.test_cli_runner()
        assert runner.invoke(args=["create-account","--login","test-user"], input="test-password-1234\ntest-password-1234\n").exit_code == 0
        c = app.test_client()
        def post(client, path, **data):
            token = re.search(r'name="csrf_token" value="([^"]+)"', client.get(path).text).group(1)
            return client.post(path, data={"csrf_token":token, **data})
        pw = "test-password-1234"
        assert post(c, "/register", login="other-user", password=pw, password_confirm=pw).status_code == 200
        assert post(c, "/login", login="test-user", password=pw).status_code == 302
        result = runner.invoke(args=["issue-reset-code","--login","test-user"])
        assert result.exit_code == 0
        code = result.output.strip()
        other = app.test_client()
        new = "new-password-1234"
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
