import os
import re

import pytest
from flask_migrate import upgrade, downgrade
from werkzeug.security import generate_password_hash
from app import create_app, db
from models import User, Organization, Membership


@pytest.fixture
def setup():
    app = create_app({"TESTING": True, "SECRET_KEY": "test-only",
                      "SESSION_COOKIE_SECURE": False,
                      "SQLALCHEMY_DATABASE_URI": os.getenv("TEST_DATABASE_URL", "sqlite:///:memory:")})
    with app.app_context():
        upgrade()
        user = User(email="member@example.com", password_hash=generate_password_hash("test-password-1234"))
        org = Organization(name="Visible school", slug="visible")
        other = Organization(name="Private school", slug="private")
        db.session.add_all([user, org, other])
        db.session.flush()
        db.session.add(Membership(user_id=user.id, organization_id=org.id, role="member"))
        db.session.commit()
        ids = org.id, other.id
    try:
        yield app, ids
    finally:
        with app.app_context():
            db.session.rollback()
            db.session.remove()
            downgrade(revision="base")


def signed_in(app):
    client = app.test_client()
    token = re.search(r'name="csrf_token" value="([^"]+)"', client.get("/login").text).group(1)
    assert client.post("/login", data={"csrf_token": token, "email": "member@example.com",
                                      "password": "test-password-1234"}).status_code == 302
    return client


def test_panel_navigation(setup):
    app, (org, _) = setup
    c = signed_in(app)
    page = c.get(f"/workspace/{org}")
    assert page.status_code == 200
    assert 'class="sidebar"' in page.text and 'class="tabbar"' in page.text
    assert 'aria-current="page"' in page.text
    assert 'Нет новых уведомлений' in page.text
    assert 'Участники и приглашения' not in page.text
    for section in ("inbox", "tasks", "boards", "more", "settings", "profile"):
        assert c.get(f"/workspace/{org}/{section}").status_code == 200
    assert c.get(f"/workspace/{org}/unknown").status_code == 404


def test_panel_tenant_boundaries(setup):
    app, (org, other) = setup
    c = signed_in(app)
    for section in ("inbox", "tasks", "boards", "more", "settings", "profile"):
        assert c.get(f"/workspace/{other}/{section}").status_code == 404
        assert app.test_client().get(f"/workspace/{org}/{section}").status_code == 302
    assert c.get(f"/workspace/{org}/members").status_code == 403


def test_static_assets_and_cache(setup):
    app, (org, _) = setup
    c = signed_in(app)
    assert c.get("/static/panel.css").status_code == 200
    assert c.get("/static/panel.js").status_code == 200
    motion = c.get("/static/motion.css")
    assert motion.status_code == 200
    assert "prefers-reduced-motion" in motion.text
    assert "/static/motion.css" in c.get(f"/workspace/{org}").text
    assert "/static/motion.css" in app.test_client().get("/login").text
    response = c.get(f"/workspace/{org}/profile")
    assert response.headers["Cache-Control"] == "no-store"
    assert "default-src 'self'" in response.headers["Content-Security-Policy"]


def test_dashboard_actions_are_role_scoped(setup):
    app, (org, _) = setup
    c = signed_in(app)
    page = c.get(f"/workspace/{org}").text
    assert 'class="dashboard-grid"' in page
    assert f'/workspace/{org}/approvals/new' in page
    assert f'/workspace/{org}/tasks?mine=1' in page
    assert f'/workspace/{org}/tasks/new' not in page
    assert c.get("/static/home.css").status_code == 200
    with app.app_context():
        membership = db.session.query(Membership).filter_by(organization_id=org).one()
        membership.role = "owner"
        db.session.commit()
    assert f'/workspace/{org}/tasks/new' in c.get(f"/workspace/{org}").text


def test_local_material_symbols(setup):
    app, (org, _) = setup
    c = signed_in(app)
    page = c.get(f"/workspace/{org}")
    assert page.status_code == 200
    assert 'class="material-symbol"' in page.text
    assert 'viewBox="0 -960 960 960"' in page.text
    assert 'fill="currentColor"' in page.text
    assert '/static/icons.css' in page.text
    assert 'fonts.googleapis.com' not in page.text
    assert c.get('/static/icons.css').status_code == 200


def test_theme_bootstrap_precedes_styles(setup):
    app, (org, _) = setup
    c = signed_in(app)
    html = c.get(f"/workspace/{org}").text
    script = '<script src="/static/theme-init.js"></script>'
    assert script in html
    assert html.index(script) < html.index('/static/panel.css')
    assert c.get('/static/theme-init.js').status_code == 200


def test_more_menu_role_boundaries(setup):
    app, (org, _) = setup
    c = signed_in(app)
    page = c.get(f"/workspace/{org}/more")
    assert page.status_code == 200
    assert "Безопасность и вход" in page.text
    assert "Моя организация" not in page.text
    assert "Журнал действий" not in page.text
    assert c.get("/static/mobile.css").status_code == 200
