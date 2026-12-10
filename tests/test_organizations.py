import os
import re

import pytest
from flask_migrate import upgrade, downgrade
from sqlalchemy import select
from werkzeug.security import generate_password_hash

from app import create_app, db
from models import Membership, Organization, User

PASSWORD = "test-password-1234"


@pytest.fixture
def setup():
    app = create_app({
        "TESTING": True, "SECRET_KEY": "test-only",
        "SESSION_COOKIE_SECURE": False,
        "SQLALCHEMY_DATABASE_URI": os.getenv("TEST_DATABASE_URL", "sqlite:///:memory:"),
    })
    with app.app_context():
        upgrade()
        user = User(email="first@example.com", password_hash=generate_password_hash(PASSWORD))
        other = User(email="other@example.com", password_hash=generate_password_hash(PASSWORD))
        a = Organization(name="Alpha school", slug="alpha")
        b = Organization(name="Beta school", slug="beta")
        c = Organization(name="Private school", slug="private")
        db.session.add_all([user, other, a, b, c])
        db.session.flush()
        db.session.add_all([
            Membership(user_id=user.id, organization_id=a.id, role="owner"),
            Membership(user_id=user.id, organization_id=b.id, role="member"),
            Membership(user_id=other.id, organization_id=c.id, role="owner"),
        ])
        db.session.commit()
        ids = (user.id, a.id, b.id, c.id)
    try:
        yield app, ids
    finally:
        with app.app_context():
            db.session.rollback()
            db.session.remove()
            downgrade(revision="base")


def token(client, path):
    return re.search(r'name="csrf_token" value="([^"]+)"', client.get(path).text).group(1)


def sign_in(app):
    client = app.test_client()
    response = client.post("/login", data={"csrf_token": token(client, "/login"),
                                           "email": "first@example.com", "password": PASSWORD})
    assert response.status_code == 302
    return client


def test_workspace_list_is_scoped(setup):
    app, _ = setup
    page = sign_in(app).get("/workspace").text
    assert "Alpha school" in page and "Beta school" in page
    assert "Private school" not in page


def test_switch_spaces(setup):
    app, (_, a, b, _) = setup
    client = sign_in(app)
    for org in (a, b):
        response = client.post(f"/workspace/{org}/select", data={"csrf_token": token(client, "/workspace")})
        assert response.status_code == 302
        assert client.get(response.location).status_code == 200
        with client.session_transaction() as session:
            assert session["organization_id"] == org


def test_cross_tenant_access_denied(setup):
    app, (_, a, _, c) = setup
    client = sign_in(app)
    assert client.get(f"/workspace/{c}").status_code == 404
    assert client.post(f"/workspace/{c}/select", data={"csrf_token": token(client, "/workspace")}).status_code == 404
    with client.session_transaction() as session:
        session["organization_id"] = c
    assert client.get(f"/workspace/{c}").status_code == 404
    assert client.get(f"/workspace/{a}").status_code == 200


def test_revoked_membership_denied(setup):
    app, (user, a, _, _) = setup
    client = sign_in(app)
    client.post(f"/workspace/{a}/select", data={"csrf_token": token(client, "/workspace")})
    with app.app_context():
        db.session.delete(db.session.get(Membership, (user, a)))
        db.session.commit()
    assert client.get(f"/workspace/{a}").status_code == 404
    assert client.get("/workspace").status_code == 200
    with client.session_transaction() as session:
        assert "organization_id" not in session


def test_anonymous_and_csrf(setup):
    app, (_, a, _, _) = setup
    assert app.test_client().get(f"/workspace/{a}").status_code == 302
    assert sign_in(app).post(f"/workspace/{a}/select").status_code == 400


def test_cli_creates_owner_atomically(setup):
    app, (user, _, _, _) = setup
    args = ["create-organization", "--name", "New school", "--slug", "new-school",
            "--owner-email", "first@example.com"]
    runner = app.test_cli_runner()
    assert runner.invoke(args=args).exit_code == 0
    assert runner.invoke(args=args).exit_code != 0
    with app.app_context():
        org = db.session.scalar(select(Organization).where(Organization.slug == "new-school"))
        assert db.session.get(Membership, (user, org.id)).role == "owner"
    bad = runner.invoke(args=["create-organization", "--name", "Orphan", "--slug", "orphan",
                              "--owner-email", "missing@example.com"])
    assert bad.exit_code != 0
    with app.app_context():
        assert db.session.scalar(select(Organization).where(Organization.slug == "orphan")) is None


def test_council_configuration_and_isolation(setup):
    from models import CouncilUnit, CouncilPosition, CouncilAssignment
    app, (uid, a, b, c) = setup
    client = sign_in(app)
    csrf = token(client, "/workspace")
    def post(path, **data):
        return client.post(path, data={"csrf_token":csrf, **data})
    assert client.get(f"/workspace/{a}/council").status_code == 404
    assert post(f"/workspace/{b}/council-settings", template="simple").status_code == 403
    assert post(f"/workspace/{c}/council-settings", template="simple").status_code == 404
    assert post(f"/workspace/{a}/council-settings", template="simple").status_code == 303
    assert client.get(f"/workspace/{a}/council").status_code == 200
    with app.app_context():
        pos = db.session.scalar(select(CouncilPosition).where(CouncilPosition.organization_id == a).order_by(CouncilPosition.id))
        pid = pos.id
    assert post(f"/workspace/{a}/council/positions/{pid}/assign", user_id=uid).status_code == 303
    assert post(f"/workspace/{a}/council-settings", enabled="0").status_code == 303
    assert client.get(f"/workspace/{a}/council").status_code == 404
    assert post(f"/workspace/{a}/council-settings", enabled="1").status_code == 303
    with app.app_context():
        assert db.session.get(CouncilAssignment, (pid, uid)) is not None
        assert db.session.get(Membership, (uid, a)).role == "owner"


def test_workspace_creation_opt_in(setup):
    app, (uid, _, _, _) = setup
    client = sign_in(app)
    assert client.get("/workspace/new").status_code == 403
    app.config["ALLOW_WORKSPACE_CREATION"] = True
    response = client.post("/workspace/new", data={"csrf_token":token(client,"/workspace/new"),"name":"New school","slug":"self-service","kind":"school","template":"simple"})
    assert response.status_code == 303
    with app.app_context():
        org = db.session.scalar(select(Organization).where(Organization.slug == "self-service"))
        assert db.session.get(Membership, (uid, org.id)).role == "owner"


def test_position_editor_atomic_and_scoped(setup):
    from models import CouncilPosition, CouncilAssignment
    app, (uid, a, b, c) = setup
    client = sign_in(app)
    csrf = token(client, "/workspace")
    def post(path, **data):
        return client.post(path, data={"csrf_token": csrf, **data})
    assert post(f"/workspace/{a}/council-settings", template="simple").status_code == 303
    with app.app_context():
        other = db.session.scalar(select(User).where(User.email == "other@example.com"))
        other_id = other.id
        db.session.add(Membership(user_id=other_id, organization_id=a, role="member"))
        pid = db.session.scalar(select(CouncilPosition.id).where(CouncilPosition.organization_id == a).order_by(CouncilPosition.id))
        db.session.commit()
    path = f"/workspace/{a}/council/positions/{pid}"
    assert post(path, name="Советник", user_ids=[uid, other_id]).status_code == 303
    with app.app_context():
        assert db.session.get(CouncilPosition, pid).name == "Советник"
        assert db.session.get(CouncilAssignment, (pid, uid)) is not None
        assert db.session.get(CouncilAssignment, (pid, other_id)) is not None
    assert post(path, name="Не сохранять", user_ids=[999999]).status_code == 404
    with app.app_context():
        assert db.session.get(CouncilPosition, pid).name == "Советник"
    assert post(f"/workspace/{b}/council/positions/{pid}", name="Чужая").status_code == 403
    assert post(path, name="Советник", user_ids=[other_id]).status_code == 303
    with app.app_context():
        assert db.session.get(CouncilAssignment, (pid, uid)) is None
        assert db.session.get(CouncilAssignment, (pid, other_id)) is not None
    assert post(path, name="Советник").status_code == 303
    with app.app_context():
        assert db.session.get(CouncilAssignment, (pid, other_id)) is None


def test_newyear_dashboard_scoped(setup):
    from models import Board, Task
    app, (_, a, b, c) = setup
    client = sign_in(app)
    path = f"/workspace/{a}/newyear"
    assert client.get(path).status_code == 200
    assert client.get(f"/workspace/{c}/newyear").status_code == 404
    assert client.post(path + "/board").status_code == 400
    csrf = token(client, "/workspace")
    assert client.post(f"/workspace/{b}/newyear/board", data={"csrf_token":csrf}).status_code == 403
    for _ in range(2):
        assert client.post(path+"/board", data={"csrf_token":csrf}).status_code == 303
    with app.app_context():
        boards = db.session.scalars(select(Board).where(Board.organization_id == a, Board.name == "Новый год 2027")).all()
        assert len(boards) == 1
        other = Board(organization_id=c, name="Новый год 2027")
        db.session.add(other)
        db.session.flush()
        db.session.add_all([Task(organization_id=a,board_id=boards[0].id,title="Local holiday task"), Task(organization_id=c,board_id=other.id,title="Private holiday task")])
        db.session.commit()
    html = client.get(path).text
    assert "Local holiday task" in html
    assert "Private holiday task" not in html
