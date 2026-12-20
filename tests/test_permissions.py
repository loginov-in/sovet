import os
import re
from datetime import timedelta

import pytest
from flask_migrate import upgrade, downgrade
from sqlalchemy import select
from werkzeug.security import generate_password_hash
from app import create_app, db
from models import User, Organization, Membership, Invitation, utcnow
from permissions import digest


@pytest.fixture
def setup():
    app = create_app({"TESTING": True, "SECRET_KEY": "test-only",
                      "SESSION_COOKIE_SECURE": False,
                      "SQLALCHEMY_DATABASE_URI": os.getenv("TEST_DATABASE_URL", "sqlite:///:memory:")})
    with app.app_context():
        upgrade()
        users = [User(email=f"{name}@example.com", password_hash=generate_password_hash("test-password-1234"))
                 for name in ("owner", "admin", "member", "guest", "guest2")]
        org = Organization(name="School", slug="school")
        other = Organization(name="Other", slug="other")
        db.session.add_all(users + [org, other])
        db.session.flush()
        for user, role in zip(users, ("owner", "admin", "member")):
            db.session.add(Membership(user_id=user.id, organization_id=org.id, role=role))
        db.session.add(Membership(user_id=users[3].id, organization_id=other.id, role="owner"))
        db.session.commit()
        ids = [u.id for u in users]
        orgid, otherid = org.id, other.id
    try:
        yield app, orgid, otherid, ids
    finally:
        with app.app_context():
            db.session.rollback()
            db.session.remove()
            downgrade(revision="base")


def token(client, path):
    return re.search(r'name="csrf_token" value="([^"]+)"', client.get(path).text).group(1)


def login(app, name):
    c = app.test_client()
    assert c.post("/login", data={"csrf_token": token(c, "/login"), "email": f"{name}@example.com",
                                  "password": "test-password-1234"}).status_code == 302
    return c


def post(c, path, page="/workspace", **data):
    return c.post(path, data={"csrf_token": token(c, page), **data})


def create(c, org, role="member", uses=1):
    return post(c, f"/workspace/{org}/invitations", role=role, hours=24, uses=uses)


def code(response):
    assert response.status_code == 200
    return re.search(r'class="invite-code">([^<]+)', response.text).group(1)


def test_invitation_redeem_and_limit(setup):
    app, org, _, ids = setup
    raw = code(create(login(app, "owner"), org))
    guest = login(app, "guest")
    assert post(guest, "/join", "/join", code=raw).status_code == 302
    assert post(login(app, "guest2"), "/join", "/join", code=raw).status_code == 200
    with app.app_context():
        invite = db.session.scalar(select(Invitation))
        assert invite.code_hash == digest(raw)
        assert invite.use_count == 1
        assert db.session.get(Membership, (ids[3], org)).role == "member"
        assert db.session.get(Membership, (ids[4], org)) is None


def test_duplicate_join_no_extra_use(setup):
    app, org, _, _ = setup
    raw = code(create(login(app, "owner"), org, uses=2))
    c = login(app, "guest")
    for _ in range(2):
        assert post(c, "/join", "/join", code=raw).status_code == 302
    with app.app_context():
        assert db.session.scalar(select(Invitation)).use_count == 1


def test_expired_revoked(setup):
    app, org, _, _ = setup
    owner = login(app, "owner")
    guest = login(app, "guest")
    raw = code(create(owner, org))
    with app.app_context():
        invite = db.session.scalar(select(Invitation))
        invite.expires_at = utcnow() - timedelta(seconds=1)
        db.session.commit()
    assert post(guest, "/join", "/join", code=raw).status_code == 200
    raw2 = code(create(owner, org))
    with app.app_context():
        iid = db.session.scalar(select(Invitation.id).where(Invitation.code_hash == digest(raw2)))
    assert post(owner, f"/workspace/{org}/invitations/{iid}/revoke").status_code == 302
    assert post(guest, "/join", "/join", code=raw2).status_code == 200


def test_permissions_and_tenant_isolation(setup):
    app, org, other, ids = setup
    member = login(app, "member")
    admin = login(app, "admin")
    owner = login(app, "owner")
    assert member.get(f"/workspace/{org}/members").status_code == 403
    assert create(member, org).status_code == 403
    assert create(admin, org, "admin").status_code == 403
    assert create(owner, org, "owner").status_code == 403
    assert create(owner, other).status_code == 404
    assert post(admin, f"/workspace/{org}/members/{ids[2]}/role", role="admin").status_code == 403
    assert post(owner, f"/workspace/{org}/members/{ids[0]}/remove").status_code == 403
    assert post(owner, f"/workspace/{org}/members/{ids[3]}/role", role="admin").status_code == 404
    raw = code(create(login(app, "guest"), other))
    with app.app_context():
        iid = db.session.scalar(select(Invitation.id).where(Invitation.code_hash == digest(raw)))
    assert post(owner, f"/workspace/{org}/invitations/{iid}/revoke").status_code == 404


def test_role_and_removal(setup):
    app, org, _, ids = setup
    owner = login(app, "owner")
    member = login(app, "member")
    assert post(owner, f"/workspace/{org}/members/{ids[2]}/role", role="admin").status_code == 302
    assert member.get(f"/workspace/{org}/members").status_code == 200
    assert post(owner, f"/workspace/{org}/members/{ids[2]}/remove").status_code == 302
    assert member.get(f"/workspace/{org}").status_code == 404


def test_csrf_and_validation(setup):
    app, org, _, _ = setup
    owner = login(app, "owner")
    assert owner.post(f"/workspace/{org}/invitations").status_code == 400
    assert post(owner, f"/workspace/{org}/invitations", hours=0, uses=1).status_code == 400


def test_team_tabs_and_invitation_status(setup):
    app, org, _, _ = setup
    owner = login(app, "owner")
    path = f"/workspace/{org}/members"
    html = owner.get(path).text
    assert 'id="team-search"' in html
    assert 'id="create-invite"' in html
    assert 'data-team-member' in html
    assert owner.get(path + "?tab=bad").status_code == 404
    raw = code(create(owner, org))
    assert raw not in owner.get(path + "?tab=invites").text
    assert "Действует" in owner.get(path + "?tab=invites").text
    with app.app_context():
        invite = db.session.scalar(select(Invitation))
        invite.expires_at = utcnow() - timedelta(seconds=1)
        db.session.commit()
    assert "Просрочено" in owner.get(path + "?tab=invites").text
    assert 'value="admin"' not in login(app, "admin").get(path + "?tab=invites").text


def test_recovery_panel_respects_roles_and_organizations(setup):
    app, org, other, ids = setup
    anon = app.test_client()
    for name in ("owner", "admin", "member", "guest"):
        assert post(anon, "/account/recovery", "/account/recovery",
                    login=f"{name}@example.com").status_code == 303
    path = f"/workspace/{org}/members?tab=recovery"
    assert anon.get(path).status_code == 302
    assert login(app, "member").get(path).status_code == 403
    admin = login(app, "admin")
    result = admin.get(path)
    assert result.status_code == 200 and result.headers["Cache-Control"] == "no-store"
    assert "member@example.com" in result.text
    for private_login in ("owner@example.com", "admin@example.com", "guest@example.com"):
        assert f"<p>{private_login}</p>" not in result.text
    assert admin.get(f"/workspace/{other}/members?tab=recovery").status_code == 404
    owner = login(app, "owner")
    assert "admin@example.com" in owner.get(path).text
    with app.app_context():
        db.session.add(Membership(user_id=ids[2], organization_id=other, role="member"))
        db.session.commit()
    assert "member@example.com" not in owner.get(path).text
    assert "member@example.com" not in login(app, "guest").get(f"/workspace/{other}/members?tab=recovery").text
