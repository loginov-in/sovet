import os
import re
import pytest
from flask_migrate import upgrade, downgrade
from sqlalchemy import select
from werkzeug.security import generate_password_hash
from app import create_app, db
from models import Board, Task, TaskAssignee, Organization, Membership, User


@pytest.fixture
def setup():
    app = create_app({"TESTING": True, "SECRET_KEY": "test-only", "SESSION_COOKIE_SECURE": False,
                      "SQLALCHEMY_DATABASE_URI": os.getenv("TEST_DATABASE_URL", "sqlite:///:memory:")})
    with app.app_context():
        upgrade()
        users = [User(email=f"{n}@example.com", password_hash=generate_password_hash("test-password-1234"))
                 for n in ("owner", "member", "other", "outside")]
        a, b = Organization(name="A", slug="a"), Organization(name="B", slug="b")
        db.session.add_all(users + [a, b]); db.session.flush()
        for user, org, role in [(users[0], a, "owner"), (users[1], a, "member"), (users[2], a, "member"), (users[3], b, "owner")]:
            db.session.add(Membership(user_id=user.id, organization_id=org.id, role=role))
        db.session.commit()
        ids = a.id, b.id, [u.id for u in users]
    try:
        yield app, ids
    finally:
        with app.app_context():
            db.session.rollback(); db.session.remove(); downgrade(revision="base")


def token(c, path):
    return re.search(r'name="csrf_token" value="([^"]+)"', c.get(path).text).group(1)


def login(app, name):
    c = app.test_client()
    assert c.post("/login", data={"csrf_token": token(c, "/login"), "email": f"{name}@example.com",
                                  "password": "test-password-1234"}).status_code == 302
    return c


def post(c, path, **data):
    return c.post(path, data={"csrf_token": token(c, "/workspace"), **data})


def test_task_board_sync(setup):
    app, (org, _, ids) = setup
    owner = login(app, "owner")
    base = f"/workspace/{org}"
    result = post(owner, base + "/boards", name="Project")
    assert result.status_code == 302
    board_url = result.location
    board_id = int(board_url.rsplit("/", 1)[1])
    result = post(owner, base + "/tasks/new", title="Prepare plan", board_id=board_id,
                  assignees=[ids[1], ids[2]], priority="high", due_date="2027-01-01")
    assert result.status_code == 302
    detail = result.location
    member = login(app, "member")
    assert "Prepare plan" in member.get(base).text
    assert "Prepare plan" in member.get(base + "/tasks?mine=1").text
    assert "Prepare plan" in member.get(board_url).text
    assert post(member, detail + "/status", status="done").status_code == 302
    assert "Готово" in owner.get(detail).text
    assert "Prepare plan" not in member.get(base).text
    with app.app_context():
        task = db.session.scalar(select(Task))
        assert task.status == "done"
        assert len(db.session.scalars(select(TaskAssignee)).all()) == 2


def test_cross_tenant_and_permissions(setup):
    app, (org, other, ids) = setup
    owner = login(app, "owner"); outsider = login(app, "outside"); member = login(app, "member")
    base = f"/workspace/{org}"
    foreign = post(outsider, f"/workspace/{other}/boards", name="Private")
    bid = int(foreign.location.rsplit("/", 1)[1])
    assert post(owner, base + "/tasks/new", title="Invalid", board_id=bid).status_code == 400
    assert post(owner, base + "/tasks/new", title="Invalid", assignees=ids[3]).status_code == 400
    assert post(member, base + "/tasks/new", title="No").status_code == 403
    assert post(member, base + "/boards", name="No").status_code == 403
    assert owner.get(foreign.location).status_code == 404
    detail = post(owner, base + "/tasks/new", title="Private task").location
    assert post(member, detail + "/status", status="done").status_code == 403
    assert outsider.get(detail).status_code == 404
    fake = detail.replace(f"/workspace/{org}/", f"/workspace/{other}/")
    assert outsider.get(fake).status_code == 404
    assert owner.post(detail + "/status", data={"status": "done"}).status_code == 400


def test_edit_and_validate(setup):
    app, (org, _, ids) = setup
    c = login(app, "owner")
    detail = post(c, f"/workspace/{org}/tasks/new", title="Old", assignees=ids[1]).location
    assert post(c, detail + "/edit", title="New", assignees=ids[2], status="doing").status_code == 302
    assert "New" in c.get(detail).text
    assert post(c, detail + "/status", status="invalid").status_code == 400
    with app.app_context():
        assert db.session.scalar(select(Task)).status == "doing"
        assert db.session.scalar(select(TaskAssignee)).user_id == ids[2]
