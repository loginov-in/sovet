import re
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from authlib.oauth2.rfc7636 import create_s256_code_challenge
from sqlalchemy import select

from app import db
from models import MobileAccessToken, MobileAuthorizationCode, Task, TaskAssignee, User
from test_events import create_event
from test_inbox import login, post, setup, token

BASE_URL = "https://localhost"
API = "/api/v1/mobile"
CALLBACK = BASE_URL + "/mobile/callback"
VERIFIER = "these-are-synthetic-values-for-tests-only-abcde"
STATE = "synthetic-tests-only-state-abcdef"


@pytest.fixture(autouse=True)
def config(monkeypatch):
    monkeypatch.setenv("MOBILE_AUTH_REDIRECT_URI", CALLBACK)


def path(**overrides):
    args = dict(
        response_type="code", client_id="sovet-android", redirect_uri=CALLBACK, state=STATE, scope="mobile",
        code_challenge_method="S256", code_challenge=create_s256_code_challenge(VERIFIER),
    )
    return "/mobile/authorize?" + urlencode(args | overrides)


def consent(browser, url=None):
    url = url or path()
    page = browser.get(url, base_url=BASE_URL)
    csrf = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
    response = browser.post(url, base_url=BASE_URL, headers={"Referer": BASE_URL + url},
                            data=dict(csrf_token=csrf, approval="allow"))
    assert response.status_code == 302, response.text
    parts = urlsplit(response.location)
    assert parts.netloc == "localhost" and parts.path == "/mobile/callback"
    query = parse_qs(parts.query)
    assert query["state"] == [STATE]
    return query["code"][0]


def exchange(client, code, **overrides):
    data = dict(grant_type="authorization_code", client_id="sovet-android", code=code,
                code_verifier=VERIFIER, redirect_uri=CALLBACK)
    return client.post("/mobile/token", base_url=BASE_URL, data=data | overrides)


def bearer(app, name):
    client = app.test_client()
    response = exchange(client, consent(login(app, name)))
    assert response.status_code == 200, response.text
    assert response.json["expires_in"] == 3600
    return client, {"Authorization": "Bearer " + response.json["access_token"]}


def request(client, verb, suffix, headers=None, **options):
    return client.open(API + suffix, method=verb, base_url=BASE_URL, headers=headers, **options)


def test_oauth_browser_login_and_one_time_pkce(setup):
    app, (org, _, users) = setup
    browser, device = app.test_client(), app.test_client()
    assert request(device, "GET", "/me").status_code == 401
    assert browser.get(path(code_challenge_method="plain"), base_url=BASE_URL).status_code == 400
    assert browser.get(path(redirect_uri="https://invalid.example/mobile/callback"), base_url=BASE_URL).status_code == 400
    assert browser.get(path(), base_url=BASE_URL).location == "/login"
    signed_in = browser.post("/login", base_url=BASE_URL, headers={"Referer": BASE_URL + "/login"}, data={
        "csrf_token": token(browser, "/login"), "login": "member@example.com", "password": "test-password-1234",
    })
    assert signed_in.location == path() or dict(parse_qs(urlsplit(signed_in.location).query)) == parse_qs(urlsplit(path()).query)
    assert request(browser, "GET", "/me").status_code == 401
    assert browser.post(path(), base_url=BASE_URL, data={"approval": "allow"}).status_code == 400
    code = consent(browser)
    with app.app_context():
        saved = db.session.scalar(select(MobileAuthorizationCode))
        assert saved.digest != code
    bad = exchange(device, code, code_verifier="synthetic-wrong-verifier-that-is-long-enough-111")
    assert bad.status_code == 400 and bad.json["error"] == "invalid_grant"
    response = exchange(device, code)
    assert response.status_code == 200, response.text
    assert response.cache_control.no_store
    raw = response.json["access_token"]
    assert exchange(device, code).json["error"] == "invalid_grant"
    headers = {"Authorization": "Bearer " + raw}
    profile = request(device, "GET", "/me", headers)
    assert profile.json == {"user": {"id": users[1], "name": "Участник"},
                            "organizations": [{"id": org, "name": "A", "role": "member"}], "next_page": None}
    assert profile.cache_control.no_store
    with app.app_context():
        saved = db.session.scalar(select(MobileAccessToken))
        assert saved.digest != raw
        assert db.session.scalar(select(MobileAuthorizationCode)) is None
    assert request(device, "DELETE", "/session", headers).status_code == 204
    assert request(device, "GET", "/me", headers).status_code == 401


def test_mobile_events_share_registration_and_hide_other_data(setup, monkeypatch):
    app, (org, other, _) = setup
    owner = login(app, "owner")
    member, headers = bearer(app, "member")
    web = f"/workspace/{org}/events"
    location = create_event(owner, web, registration_until="2099-12-20T13:00",
                            guest_enabled="1").location
    event_id = int(location.split("/")[-1])
    live = f"/organizations/{org}/events"
    detail = f"{live}/{event_id}"
    target = detail + "/registration"
    outside = f"/organizations/{other}/events"
    assert request(member, "GET", outside, headers).status_code == 404
    assert request(member, "GET", f"{outside}/{event_id}", headers).status_code == 404
    assert request(member, "PUT", f"{outside}/{event_id}/registration", headers, json={"registered": True}).status_code == 404
    row = request(member, "GET", live, headers).json["items"][0]
    assert row["id"] == event_id and row["registered"] is False
    assert row["starts_at"] == "2099-12-20T11:30:00+00:00"
    assert "guest_link" not in row and "participants" not in row
    assert request(member, "PUT", target, headers, json={"registered": 1}).status_code == 400
    for _ in range(2):
        reg = request(member, "PUT", target, headers, json={"registered": True})
        assert reg.status_code == 200 and reg.json["registered"] is True
    assert "member@example.com" in owner.get(location).text
    assert len(request(member, "GET", live + "?filter=mine", headers).json["items"]) == 1
    assert request(member, "PUT", target, headers, json={"registered": False}).status_code == 200
    assert request(member, "GET", live + "?filter=mine", headers).json["items"] == []
    monkeypatch.setattr("events.utcnow", lambda: datetime(2099, 12, 20, 10, 0, tzinfo=timezone.utc))
    closed = request(member, "PUT", target, headers, json={"registered": True})
    assert closed.status_code == 409 and closed.json["error"] == "registration_closed"
    assert not request(member, "GET", detail, headers).json["registered"]


def test_mobile_tasks_only_assigned_and_access_revoked(setup):
    app, (org, other, users) = setup
    owner = login(app, "owner")
    member, headers = bearer(app, "member")
    with app.app_context():
        own = Task(title="Афиша", organization_id=org)
        foreign = Task(title="Не моё поручение", organization_id=org)
        db.session.add_all([own, foreign])
        db.session.flush()
        db.session.add_all([TaskAssignee(task_id=own.id, organization_id=org, user_id=users[1]),
                            TaskAssignee(task_id=foreign.id, organization_id=org, user_id=users[2])])
        ids = own.id, foreign.id
        db.session.commit()
    base = f"/organizations/{org}/tasks"
    assert [row["id"] for row in request(member, "GET", base, headers).json["items"]] == [ids[0]]
    assert request(member, "GET", f"{base}/{ids[1]}", headers).status_code == 404
    assert request(member, "GET", f"/organizations/{other}/tasks", headers).status_code == 404
    assert request(member, "PUT", f"{base}/{ids[1]}/status", headers, json={"status": "done"}).status_code == 404
    assert request(member, "PUT", f"{base}/{ids[0]}/status", headers, json={"status": "done"}).json["status"] == "done"
    assert request(member, "GET", base, headers).json["items"] == []
    assert len(request(member, "GET", base + "?filter=done", headers).json["items"]) == 1
    assert post(owner, f"/workspace/{org}/members/{users[1]}/remove").status_code == 302
    assert request(member, "GET", base, headers).status_code == 404
    with app.app_context():
        db.session.get(User, users[1]).session_version += 1
        db.session.commit()
    assert request(member, "GET", "/me", headers).status_code == 401


def test_mobile_is_off_by_default_and_requires_https(setup):
    app, _ = setup
    client = app.test_client()
    assert client.get(path()).status_code == 404
    assert client.get(API + "/me").status_code == 404
    app.config["MOBILE_AUTH_REDIRECT_URI"] = ""
    assert client.get(path(), base_url=BASE_URL).status_code == 404
    assert request(client, "GET", "/me").status_code == 404
    assert client.post("/mobile/token", base_url=BASE_URL).status_code == 404


def test_mobile_authorization_waits_for_existing_mfa(setup):
    import pyotp
    from cryptography.fernet import Fernet
    from models import TotpFactor, utcnow

    app, (_, _, users) = setup
    browser = app.test_client()
    key = Fernet.generate_key()
    secret = pyotp.random_base32()
    app.config["MFA_ENCRYPTION_KEY"] = key.decode()
    with app.app_context():
        db.session.add(TotpFactor(
            user_id=users[1], encrypted_secret=Fernet(key).encrypt(secret.encode()),
            enabled=True, expires_at=utcnow() + timedelta(minutes=5), last_step=-1,
        ))
        db.session.commit()
    assert browser.get(path(), base_url=BASE_URL).location == "/login"
    sign_in = browser.post("/login", base_url=BASE_URL, headers={"Referer": BASE_URL + "/login"}, data={
        "csrf_token": token(browser, "/login"), "login": "member@example.com", "password": "test-password-1234",
    })
    assert sign_in.location == "/login/verify"
    assert browser.get(path(), base_url=BASE_URL).location == "/login"
    with app.app_context():
        assert db.session.scalar(select(MobileAuthorizationCode)) is None
    verification = browser.post("/login/verify", base_url=BASE_URL, headers={"Referer": BASE_URL + "/login/verify"}, data={
        "csrf_token": token(browser, "/login/verify"), "code": pyotp.TOTP(secret).now(),
    })
    assert urlsplit(verification.location).path == "/mobile/authorize"
    assert exchange(app.test_client(), consent(browser, verification.location)).status_code == 200


def test_expired_mobile_code_and_token_cannot_be_used(setup):
    from models import utcnow

    app, _ = setup
    browser, device = login(app, "member"), app.test_client()
    code = consent(browser)
    with app.app_context():
        db.session.scalar(select(MobileAuthorizationCode)).expires_at = utcnow() - timedelta(seconds=1)
        db.session.commit()
    assert exchange(device, code).json["error"] == "invalid_grant"
    device, headers = bearer(app, "member")
    with app.app_context():
        db.session.scalar(select(MobileAccessToken)).expires_at = utcnow() - timedelta(seconds=1)
        db.session.commit()
    assert request(device, "GET", "/me", headers).status_code == 401


def test_authorization_code_exchange_is_atomic_on_postgresql(setup):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    app, _ = setup
    if not app.config["SQLALCHEMY_DATABASE_URI"].startswith("postgresql"):
        pytest.skip("Concurrent redemption requires PostgreSQL")
    code = consent(login(app, "member"))
    barrier = Barrier(2)

    def call():
        barrier.wait(timeout=10)
        return exchange(app.test_client(), code).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(call) for _ in range(2)]
        assert sorted(future.result(timeout=20) for future in results) == [200, 400]
    with app.app_context():
        assert len(db.session.scalars(select(MobileAccessToken)).all()) == 1


def test_verified_app_links_use_configured_tls_host_only(config, monkeypatch):
    from app import create_app

    fingerprint = ":".join(["AB"] * 32)
    monkeypatch.setenv("MOBILE_ANDROID_PACKAGE", "ru.my1409.sovet.staging")
    monkeypatch.setenv("MOBILE_ANDROID_CERT_SHA256", fingerprint.lower())
    app = create_app(dict(TESTING=True, SECRET_KEY="synthetic", SQLALCHEMY_DATABASE_URI="sqlite:///:memory:"))
    app_path = "/.well-known/assetlinks.json"
    assert app.test_client().get(app_path).status_code == 404
    assert app.test_client().get(app_path, base_url="https://other.invalid").status_code == 404
    response = app.test_client().get(app_path, base_url=BASE_URL)
    assert response.status_code == 200
    assert response.json == [{
        "relation": ["delegate_permission/common.handle_all_urls"],
        "target": {"namespace": "android_app", "package_name": "ru.my1409.sovet.staging",
                   "sha256_cert_fingerprints": [fingerprint]},
    }]
