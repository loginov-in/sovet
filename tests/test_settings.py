import io
import os
import re
import pytest
from flask_migrate import upgrade, downgrade
from PIL import Image
from werkzeug.security import generate_password_hash
from app import create_app, db
from models import User, Organization, Membership, UserAvatar, OrganizationLogo


@pytest.fixture
def setup():
    app = create_app({"TESTING": True, "SECRET_KEY": "test-only", "SESSION_COOKIE_SECURE": False,
                      "SQLALCHEMY_DATABASE_URI": os.getenv("TEST_DATABASE_URL", "sqlite:///:memory:")})
    with app.app_context():
        upgrade()
        users = [User(email=f"{n}@example.com", password_hash=generate_password_hash("test-password-1234"))
                 for n in ("owner", "member", "outside")]
        a, b = Organization(name="A", slug="a"), Organization(name="B", slug="b")
        db.session.add_all(users + [a, b]); db.session.flush()
        for u, org, role in [(users[0], a, "owner"), (users[1], a, "member"), (users[2], b, "owner")]:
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


def test_profile_and_organization(setup):
    app, (org, _, ids) = setup
    c = login(app, "owner")
    path = f"/workspace/{org}/settings"
    assert post(c, path + "/profile", first_name="Alex", last_name="Example", role="admin").status_code == 303
    assert "Alex Example" in c.get(path).text
    assert post(c, path + "/organization", name="New school").status_code == 303
    assert post(login(app, "member"), path + "/organization", name="Forbidden").status_code == 403
    with app.app_context():
        assert db.session.get(User, ids[0]).first_name == "Alex"
        assert db.session.get(Membership, (ids[0], org)).role == "owner"
        assert db.session.get(Organization, org).name == "New school"


def test_avatar_upload_access_remove(setup):
    app, (org, other, ids) = setup
    owner = login(app, "owner")
    image = io.BytesIO()
    Image.new("RGB", (800, 600), "red").save(image, "PNG")
    image.seek(0)
    path = f"/workspace/{org}/settings/avatar"
    assert post(owner, path, avatar=(image, "photo.png")).status_code == 303
    url = f"/workspace/{org}/avatars/{ids[0]}"
    response = login(app, "member").get(url)
    assert response.status_code == 200 and response.mimetype == "image/jpeg"
    assert Image.open(io.BytesIO(response.data)).size == (256, 256)
    outsider = login(app, "outside")
    assert outsider.get(url).status_code == 404
    assert outsider.get(f"/workspace/{other}/avatars/{ids[0]}").status_code == 404
    assert post(owner, path + "/remove").status_code == 303
    assert owner.get(url).status_code == 404


def test_invalid_avatar_and_csrf(setup):
    app, (org, _, ids) = setup
    c = login(app, "owner")
    path = f"/workspace/{org}/settings/avatar"
    assert post(c, path, avatar=(io.BytesIO(b"<svg/>"), "fake.png")).status_code == 303
    assert c.post(path, data={"avatar": (io.BytesIO(b"bad"), "a.png")}).status_code == 400
    with app.app_context():
        assert db.session.get(UserAvatar, ids[0]) is None


def test_password_change(setup):
    app, (org, _, ids) = setup
    c = login(app, "owner")
    path = f"/workspace/{org}/settings/password"
    response = post(c, path, old_password="test-password-1234",
                    new_password="pX2fL9!", confirm_password="pX2fL9!")
    assert response.status_code == 303
    assert "8–128 символов" in c.get(response.location).text
    assert post(c, path, old_password="test-password-1234",
                new_password="pX2fL9!s", confirm_password="pX2fL9!s").status_code == 303
    other = app.test_client()
    assert other.post("/login", data={"csrf_token": token(other, "/login"), "email": "owner@example.com",
                                      "password": "pX2fL9!s"}).status_code == 302


def test_avatar_size_limit(setup):
    app, (org, _, ids) = setup
    c = login(app, "owner")
    path = f"/workspace/{org}/settings/avatar"
    image = io.BytesIO()
    Image.new("RGB", (800, 600), "blue").save(image, "PNG")
    # A valid PNG padded to exactly 14 MiB exercises the upload boundary.
    data = image.getvalue().ljust(14 * 1024 * 1024, b"\x00")
    assert post(c, path, avatar=(io.BytesIO(data), "photo.png")).status_code == 303
    with app.app_context():
        avatar = db.session.get(UserAvatar, ids[0])
        assert avatar is not None
        original = avatar.data
    response = post(c, path, avatar=(io.BytesIO(data + b"x"), "large.png"))
    assert response.status_code == 303
    assert "14 МБ" in c.get(f"/workspace/{org}/settings").text
    with app.app_context():
        assert db.session.get(UserAvatar, ids[0]).data == original


def test_organization_brand_and_permissions(setup):
    app, (org, other, ids) = setup
    owner, member, outsider = [login(app, n) for n in ("owner", "member", "outside")]
    base = f"/workspace/{org}"
    assert owner.get(base + "/organization").status_code == 200
    assert member.get(base + "/organization").status_code == 403
    assert outsider.get(base + "/organization").status_code == 404
    assert post(owner, base + "/settings/organization", name="New school", kind="lyceum").status_code == 303
    assert post(owner, base + "/settings/organization", name="Bad", kind="invalid").status_code == 400
    image = io.BytesIO()
    Image.new("RGB", (300, 200), "blue").save(image, "PNG")
    data = image.getvalue()
    assert post(member, base + "/organization/logo", logo=(io.BytesIO(data), "a.png")).status_code == 403
    assert post(owner, base + "/organization/logo", logo=(io.BytesIO(data), "a.png")).status_code == 303
    assert member.get(base + "/logo").mimetype == "image/jpeg"
    assert outsider.get(base + "/logo").status_code == 404
    assert post(owner, base + "/organization/logo", logo=(io.BytesIO(b"<svg/>"), "bad.png")).status_code == 303
    with app.app_context():
        assert db.session.get(Organization, org).kind == "lyceum"
        assert db.session.get(OrganizationLogo, org) is not None
    assert post(owner, base + "/organization/logo/remove").status_code == 303
    assert member.get(base + "/logo").status_code == 404

def test_settings_sections(setup):
    app, (org, _, _) = setup
    c = login(app, "member")
    base = f"/workspace/{org}/settings"
    for tab in ("account", "security", "appearance"):
        assert c.get(base + "?tab=" + tab).status_code == 200
    assert c.get(base + "?tab=bad").status_code == 404
    assert "data-theme-picker" in c.get(base + "?tab=appearance").text
    assert "org-kind" not in c.get(base).text


def test_fullscreen_settings_shell(setup):
    app, (org, _, _) = setup
    owner = login(app, "owner")
    member = login(app, "member")
    base = f"/workspace/{org}"
    for path in ("/settings", "/settings?tab=security", "/settings?tab=appearance", "/profile", "/organization", "/members", "/audit"):
        response = owner.get(base + path)
        assert response.status_code == 200
        assert 'class="settings-sidebar"' in response.text
        assert 'class="sidebar"' not in response.text
        assert 'class="topbar"' not in response.text
        assert 'class="tabbar"' not in response.text
        assert "Вернуться в приложение" in response.text
    page = owner.get(base + "/organization").text
    assert 'id="edit-org-name"' in page and 'id="edit-org-kind"' in page
    assert 'id="edit-org-logo"' in page
    assert post(owner, base + "/settings/organization", kind="gymnasium").status_code == 303
    with app.app_context():
        assert db.session.get(Organization, org).name == "A"
        assert db.session.get(Organization, org).kind == "gymnasium"
    assert "Моя организация" not in member.get(base + "/settings").text


def test_totp_login_gate_and_recovery(setup):
    import pyotp
    from cryptography.fernet import Fernet
    from models import TotpFactor, RecoveryCode
    app, (org, _, ids) = setup
    app.config["MFA_ENCRYPTION_KEY"] = Fernet.generate_key().decode()
    c = login(app, "owner")
    base = f"/workspace/{org}"
    assert post(c, base + "/mfa/start", password="wrong").status_code == 403
    assert post(c, base + "/mfa/start", password="test-password-1234").status_code == 303
    assert c.get(base + "/mfa/qr").mimetype == "image/png"
    with app.app_context():
        row = db.session.get(TotpFactor, ids[0])
        secret = Fernet(app.config["MFA_ENCRYPTION_KEY"].encode()).decrypt(row.encrypted_secret).decode()
        assert not row.enabled
    code = pyotp.TOTP(secret).now()
    response = post(c, base + "/mfa/confirm", code=code)
    assert response.status_code == 200
    codes = re.findall(r"<code>([0-9a-f]{32})</code>", response.text)
    assert len(codes) == 8
    fresh = app.test_client()
    response = fresh.post("/login", data={"csrf_token":token(fresh,"/login"),"login":"owner@example.com","password":"test-password-1234"})
    assert response.location.endswith("/login/verify")
    assert fresh.get(base).status_code == 302
    assert fresh.post("/login/verify", data={"csrf_token":token(fresh,"/login/verify"),"code":code}).status_code == 200
    assert fresh.post("/login/verify", data={"csrf_token":token(fresh,"/login/verify"),"code":codes[0]}).status_code == 302
    assert fresh.get(base).status_code == 200
    with app.app_context():
        assert db.session.query(RecoveryCode).filter_by(user_id=ids[0]).count() == 7
