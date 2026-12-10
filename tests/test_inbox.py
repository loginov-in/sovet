import os
import re
import pytest
from flask_migrate import upgrade, downgrade
from sqlalchemy import select
from werkzeug.security import generate_password_hash
from app import create_app, db
from models import User, Organization, Membership, Approval, ApprovalHistory, Notification


@pytest.fixture
def setup():
    app = create_app({"TESTING": True, "SECRET_KEY": "test-only", "SESSION_COOKIE_SECURE": False,
                      "SQLALCHEMY_DATABASE_URI": os.getenv("TEST_DATABASE_URL", "sqlite:///:memory:")})
    with app.app_context():
        upgrade()
        users = [User(email=f"{n}@example.com", password_hash=generate_password_hash("test-password-1234"))
                 for n in ("owner", "member", "peer", "outside")]
        a, b = Organization(name="A", slug="a"), Organization(name="B", slug="b")
        db.session.add_all(users + [a, b]); db.session.flush()
        for u, org, role in [(users[0], a, "owner"), (users[1], a, "member"), (users[2], a, "member"), (users[3], b, "owner")]:
            db.session.add(Membership(user_id=u.id, organization_id=org.id, role=role))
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


def create(c, base):
    result = post(c, base + "/approvals/new", title="School project", description="Plan", kind="event")
    assert result.status_code == 303
    return result.location


def test_approval_lifecycle(setup):
    app, (org, _, ids) = setup
    base = f"/workspace/{org}"
    author, owner = login(app, "member"), login(app, "owner")
    detail = create(author, base)
    assert "School project" in owner.get(base + "/inbox").text
    assert "School project" in author.get(base + "/inbox").text
    assert post(owner, detail + "/decision", status="revision").status_code == 400
    assert post(owner, detail + "/decision", status="revision", comment="More detail").status_code == 303
    assert "More detail" in author.get(detail).text
    assert post(owner, detail + "/decision", status="approved").status_code == 409
    assert post(author, detail + "/revise", title="Updated project", description="New plan", kind="event").status_code == 303
    assert post(owner, detail + "/decision", status="approved").status_code == 303
    assert "Согласовано" in author.get(detail).text
    with app.app_context():
        assert db.session.scalar(select(Approval)).status == "approved"
        assert len(db.session.scalars(select(ApprovalHistory)).all()) == 4
        assert len(db.session.scalars(select(Notification)).all()) == 4


def test_permissions(setup):
    app, (org, other, _) = setup
    base = f"/workspace/{org}"
    author, owner, peer, outside = [login(app, n) for n in ("member", "owner", "peer", "outside")]
    detail = create(author, base)
    assert peer.get(detail).status_code == 404
    assert outside.get(detail).status_code == 404
    assert outside.get(detail.replace(f"/workspace/{org}/", f"/workspace/{other}/")).status_code == 404
    assert post(author, detail + "/decision", status="approved").status_code == 403
    own = create(owner, base)
    assert post(owner, own + "/decision", status="approved").status_code == 403
    assert owner.post(detail + "/decision", data={"status":"approved"}).status_code == 400


def test_notifications_personal_and_task_assignment(setup):
    app, (org, _, ids) = setup
    base = f"/workspace/{org}"
    owner, author, peer = [login(app, n) for n in ("owner", "member", "peer")]
    detail = create(author, base)
    with app.app_context():
        notice = db.session.scalar(select(Notification))
        nid = notice.id
    assert post(peer, base + f"/inbox/{nid}/open").status_code == 404
    assert post(owner, base + f"/inbox/{nid}/open").location == detail
    assert 'unread-badge' not in owner.get(base + "/inbox").text
    task = post(owner, base + "/tasks/new", title="Assigned work", assignees=ids[1])
    assert task.status_code == 302
    assert "Assigned work" in author.get(base + "/inbox?tab=unread").text
    assert "Assigned work" not in peer.get(base + "/inbox").text
    assert post(author, base + "/inbox/read").status_code == 303
    assert "Assigned work" not in author.get(base + "/inbox?tab=unread").text
