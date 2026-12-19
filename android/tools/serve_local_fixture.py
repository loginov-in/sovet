#!/usr/bin/env python3
"""Synthetic loopback-only fixture for the optional Kotlin HTTPS integration test."""
import argparse
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

from authlib.oauth2.rfc7636 import create_s256_code_challenge
from flask_migrate import upgrade
from werkzeug.security import generate_password_hash
from werkzeug.serving import make_server

from app import create_app, db
from models import CouncilEvent, Membership, Organization, Task, TaskAssignee, User

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("workdir", type=Path)
args = parser.parse_args()
os.umask(0o077)
root = args.workdir.resolve()
origin = "https://localhost:8768"
callback = origin + "/mobile/callback"
verifier = "synthetic-loopback-test-verifier-not-for-production-2026"
app = create_app(dict(
    SECRET_KEY="synthetic-local-session-secret-no-production-data",
    SQLALCHEMY_DATABASE_URI=f"sqlite:///{root / 'fixture.sqlite3'}",
    MOBILE_AUTH_REDIRECT_URI=callback, SESSION_COOKIE_SECURE=True, PRODUCTION=False, SETUP_TOKEN="",
))
with app.app_context():
    upgrade()
    user = User(email="mobile-fixture", password_hash=generate_password_hash("local-fixture-password-123"))
    org = Organization(name="Тестовая школа", slug="android-integration-fixture")
    db.session.add_all([org, user])
    db.session.flush()
    db.session.add(Membership(user_id=user.id, organization_id=org.id, role="member"))
    db.session.add(CouncilEvent(organization_id=org.id, title="Проверка API", description="Тестовая встреча",
                 starts_at=datetime.now(timezone.utc) + timedelta(days=3)))
    task = Task(organization_id=org.id, title="Проверить сборку")
    db.session.add(task)
    db.session.flush()
    db.session.add(TaskAssignee(task_id=task.id, user_id=user.id, organization_id=org.id))
    db.session.commit()

browser, device = app.test_client(), app.test_client()
authorize = "/mobile/authorize?" + urlencode(dict(
    redirect_uri=callback, response_type="code", client_id="sovet-android", scope="mobile",
    state="loopback-synthetic-state-test-only", code_challenge_method="S256",
    code_challenge=create_s256_code_challenge(verifier),
))

def csrf(response):
    match = re.search(r'name="csrf_token" value="([^"]+)"', response.text)
    assert match, response.status_code
    return match.group(1)

assert browser.get(authorize, base_url=origin).status_code == 302
logged = browser.post("/login", base_url=origin, headers={"Referer": origin + "/login"}, data={
    "login": "mobile-fixture", "password": "local-fixture-password-123",
    "csrf_token": csrf(browser.get("/login", base_url=origin)),
})
assert logged.status_code == 302 and urlsplit(logged.location).path == "/mobile/authorize"
approved = browser.post(authorize, base_url=origin, headers={"Referer": origin + authorize}, data={
    "approval": "allow", "csrf_token": csrf(browser.get(authorize, base_url=origin)),
})
assert approved.status_code == 302
code = parse_qs(urlsplit(approved.location).query)["code"][0]
result = device.post("/mobile/token", base_url=origin, data={
    "grant_type": "authorization_code", "client_id": "sovet-android", "redirect_uri": callback,
    "code": code, "code_verifier": verifier,
})
assert result.status_code == 200
(root / "token").write_text(result.json["access_token"], encoding="utf-8")
make_server("127.0.0.1", 8768, app, threaded=True,
            ssl_context=(str(root / "localhost.crt"), str(root / "localhost.key"))).serve_forever()
