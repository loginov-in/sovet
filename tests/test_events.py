from datetime import datetime, timezone

from sqlalchemy import select

from app import db
from models import CouncilEventRegistration
from test_inbox import login, post, setup  # Shared migrated workspace and CSRF helpers.


def create_event(client, base, **overrides):
    data = {"title": "Встреча ШУС", "description": "Актовый зал", "starts_at": "2099-12-20T14:30"}
    return post(client, base + "/new", **(data | overrides))


def test_event_registration_lifecycle(setup, monkeypatch):
    app, (org, _, _) = setup
    base = f"/workspace/{org}/events"
    owner, member, peer = [login(app, name) for name in ("owner", "member", "peer")]

    for path in (f"/workspace/{org}", f"/workspace/{org}/more"):
        assert base in member.get(path).text
    assert "Создать мероприятие" in owner.get(base).text
    assert "Создать мероприятие" not in member.get(base).text
    created = create_event(owner, base)
    assert created.status_code == 303
    detail = created.location
    assert detail in member.get(base).text
    registration = detail + "/registration"
    status = detail + "/status"

    assert "20.12.2099, 14:30 МСК" in member.get(detail).text
    for _ in range(2):
        assert post(member, registration, action="join").status_code == 303
    assert "Вы записаны" in member.get(base).text
    assert "member@example.com" in owner.get(detail).text
    assert "member@example.com" not in peer.get(detail).text
    with app.app_context():
        assert len(db.session.scalars(select(CouncilEventRegistration)).all()) == 1

    assert post(owner, status, status="closed").status_code == 303
    assert "Запись закрыта" in peer.get(detail).text
    assert post(peer, registration, action="join").status_code == 409
    for _ in range(2):
        assert post(member, registration, action="leave").status_code == 303
    assert "Записались (0)" in owner.get(detail).text
    assert post(owner, status, status="open").status_code == 303
    assert post(peer, registration, action="join").status_code == 303

    monkeypatch.setattr("events.utcnow", lambda: datetime(2099, 12, 20, 11, 30, tzinfo=timezone.utc))
    assert "Запись завершена" in peer.get(detail).text
    assert "Прошедшие" in member.get(base).text
    assert post(member, registration, action="join").status_code == 409
    assert post(peer, registration, action="leave").status_code == 409
    assert post(owner, status, status="open").status_code == 409


def test_event_access_and_form_validation(setup):
    app, (org, other, _) = setup
    base = f"/workspace/{org}/events"
    owner, member, outside = [login(app, name) for name in ("owner", "member", "outside")]
    assert app.test_client().get(base).status_code == 302
    assert member.get(base + "/new").status_code == 403
    assert create_event(member, base).status_code == 403
    assert create_event(owner, base, starts_at="2020-03-04T10:00").status_code == 400
    assert create_event(owner, base, starts_at="2099-02-31T12:00").status_code == 400
    assert create_event(owner, base, title="   ").status_code == 400

    detail = create_event(owner, base).location
    assert outside.get(base).status_code == 404
    assert outside.get(detail).status_code == 404
    cross_tenant_detail = detail.replace(f"/workspace/{org}/", f"/workspace/{other}/")
    assert outside.get(cross_tenant_detail).status_code == 404
    assert post(outside, cross_tenant_detail + "/registration", action="join").status_code == 404
    assert post(member, detail + "/status", status="closed").status_code == 403
    assert member.post(detail + "/registration", data={"action": "join"}).status_code == 400


def test_removing_member_clears_their_registration(setup):
    app, (org, _, users) = setup
    owner, member = [login(app, name) for name in ("owner", "member")]
    detail = create_event(owner, f"/workspace/{org}/events").location
    assert post(member, detail + "/registration", action="join").status_code == 303
    assert post(owner, f"/workspace/{org}/members/{users[1]}/remove").status_code == 302
    assert "Записались (0)" in owner.get(detail).text
    assert member.get(detail).status_code == 404


def test_edit_event_keeps_registrations_and_status(setup, monkeypatch):
    app, (org, other, _) = setup
    owner, member, outside = [login(app, name) for name in ("owner", "member", "outside")]
    detail = create_event(owner, f"/workspace/{org}/events").location
    edit_url = detail + "/edit"
    assert post(member, detail + "/registration", action="join").status_code == 303
    assert post(owner, detail + "/status", status="closed").status_code == 303

    assert edit_url in owner.get(detail).text
    assert edit_url not in member.get(detail).text
    assert 'value="2099-12-20T14:30"' in owner.get(edit_url).text
    assert member.get(edit_url).status_code == 403
    assert post(member, edit_url).status_code == 403
    assert outside.get(edit_url.replace(f"/workspace/{org}/", f"/workspace/{other}/")).status_code == 404

    invalid = post(owner, edit_url, title="Перенос", starts_at="bad")
    assert invalid.status_code == 400
    assert "Встреча ШУС" in member.get(detail).text

    updated = post(owner, edit_url, title="Перенос", description="Библиотека", starts_at="2099-12-21T15:15")
    assert updated.status_code == 303
    assert updated.location == detail
    page = member.get(detail).text
    for value in ("Перенос", "Библиотека", "21.12.2099, 15:15 МСК", "Вы записаны", "Запись закрыта"):
        assert value in page
    assert "Записались (1)" in owner.get(detail).text

    monkeypatch.setattr("events.utcnow", lambda: datetime(2100, 1, 1, tzinfo=timezone.utc))
    assert owner.get(edit_url).status_code == 409
    assert post(owner, edit_url, title="Перенос", starts_at="2100-12-21T15:15").status_code == 409


def test_invitation_links_directly_to_event_after_login(setup):
    from test_inbox import token

    app, (org, _, _) = setup
    owner = login(app, "owner")
    detail = create_event(owner, f"/workspace/{org}/events").location
    page = owner.get(detail).text
    assert "Скопировать приглашение" in page
    assert "Привет! 20 декабря 2099 в 14:30 МСК состоится «Встреча ШУС»." in page
    assert "Запись открыта до начала мероприятия." in page
    assert "войдите в SOVET и нажмите «Записаться»" in page
    assert f"http://localhost{detail}" in page
    app.config["PRODUCTION"] = True
    assert f"https://localhost{detail}" in owner.get(detail).text
    app.config["PRODUCTION"] = False

    guest = app.test_client()
    login_path = guest.get(detail).location
    response = guest.post(login_path, data={
        "csrf_token": token(guest, login_path), "login": "member@example.com", "password": "test-password-1234",
    })
    assert response.location == detail
    assert "Приглашение для чата" not in guest.get(detail).text
    assert post(guest, detail + "/registration", action="join").status_code == 303
    assert post(owner, detail + "/status", status="closed").status_code == 303
    assert "Приглашение для чата" not in owner.get(detail).text


def guest_path(owner, detail):
    import re
    return re.search(r"/events/guest/[A-Za-z0-9_-]{32}", owner.get(detail).text).group()


def test_guest_application_moderation_and_excel(setup):
    from io import BytesIO
    from zipfile import ZipFile
    from test_inbox import token
    from models import CouncilEventGuest

    app, (org, _, _) = setup
    owner, member, outsider = [login(app, name) for name in ("owner", "member", "outside")]
    detail = create_event(owner, f"/workspace/{org}/events", title="=1+1", guest_enabled="1").location
    path = guest_path(owner, detail)
    assert member.get(path).location == detail
    assert post(member, detail + "/registration", action="join").status_code == 303
    guest, other_guest = app.test_client(), app.test_client()
    assert guest.post(path, data={"name": "Анна Примерова"}).status_code == 400
    assert guest.post(path, data={"name": "Анна @email.ru", "csrf_token": token(guest, path)}).status_code == 400
    data = {"name": "Анна Примерова", "csrf_token": token(guest, path)}
    for _ in range(2):
        assert guest.post(path, data=data).status_code == 303
    assert "Заявка ждёт подтверждения" in guest.get(path).text
    assert "Анна Примерова" not in other_guest.get(path).text
    assert "Анна Примерова" not in member.get(detail).text

    export = detail + "/participants.xlsx"
    assert guest.get(export).status_code == 302
    assert member.get(export).status_code == 403
    assert outsider.get(export).status_code == 404

    def spreadsheet():
        response = owner.get(export)
        assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
        assert response.mimetype.endswith("spreadsheetml.sheet")
        with ZipFile(BytesIO(response.data)) as archive:
            assert b"<f>" not in archive.read("xl/worksheets/sheet1.xml")
            return archive.read("xl/sharedStrings.xml").decode()

    assert "Анна Примерова" not in spreadsheet()
    with app.app_context():
        guest_id = db.session.execute(select(CouncilEventGuest.id)).scalar_one()
    review = f"{detail}/guests/{guest_id}"
    assert post(member, review, status="confirmed").status_code == 403
    another_event = create_event(owner, f"/workspace/{org}/events", guest_enabled="1").location
    assert post(owner, f"{another_event}/guests/{guest_id}", status="confirmed").status_code == 404
    assert post(owner, review, status="confirmed").status_code == 303
    assert "Ты записан" in guest.get(path).text
    assert "Записались (2)" in owner.get(detail).text
    assert "Анна Примерова" in spreadsheet()
    assert "member@example.com" not in spreadsheet()
    assert "=1+1" in spreadsheet()
    assert post(owner, review, status="declined").status_code == 303
    assert "Анна Примерова" not in spreadsheet()


def test_deadline_is_enforced_on_submit_and_link_remains_readable(setup, monkeypatch):
    from test_inbox import token

    app, (org, _, _) = setup
    owner, member = [login(app, name) for name in ("owner", "member")]
    base = f"/workspace/{org}/events"
    assert create_event(owner, base, registration_until="2099-12-20T14:31").status_code == 400
    detail = create_event(owner, base, registration_until="2099-12-20T13:00", guest_enabled="1").location
    path = guest_path(owner, detail)
    guest = app.test_client()
    stale_token = token(guest, path)
    assert guest.get(path).headers["Cache-Control"] == "no-store"

    monkeypatch.setattr("events.utcnow", lambda: datetime(2099, 12, 20, 10, 0, tzinfo=timezone.utc))
    assert "Запись закрыта" in guest.get(path).text
    assert "Актовый зал" in guest.get(path).text
    assert guest.post(path, data={"name": "Анна Примерова", "csrf_token": stale_token}).status_code == 409
    assert post(member, detail + "/registration", action="join").status_code == 409
    assert post(owner, detail + "/edit", title="Встреча ШУС", starts_at="2099-12-20T14:30").status_code == 303
    assert guest.get(path).status_code == 404


def test_postgres_simultaneous_guest_submissions(setup):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    import pytest
    from models import CouncilEventGuest
    from test_inbox import token

    app, (org, _, _) = setup
    with app.app_context():
        if db.engine.dialect.name != "postgresql":
            pytest.skip("Concurrent event writes use PostgreSQL row locks.")
    owner = login(app, "owner")
    path = guest_path(owner, create_event(owner, f"/workspace/{org}/events", guest_enabled="1").location)

    # Six separate sessions plus eight simultaneous requests from one browser.
    sessions = []
    for _ in range(7):
        guest = app.test_client()
        csrf = token(guest, path)
        cookie = guest.get_cookie(app.config["SESSION_COOKIE_NAME"])
        sessions.append((csrf, cookie.value))
    requests = sessions[:6] + [sessions[-1]] * 8
    ready = Barrier(len(requests), timeout=15)

    def send(pair):
        csrf, cookie = pair
        client = app.test_client()
        client.set_cookie(app.config["SESSION_COOKIE_NAME"], cookie)
        ready.wait()
        return client.post(path, data={"csrf_token": csrf, "name": "Участник Примеров"}).status_code

    with ThreadPoolExecutor(max_workers=len(requests)) as pool:
        assert list(pool.map(send, requests)) == [303] * len(requests)
    with app.app_context():
        assert len(db.session.scalars(select(CouncilEventGuest)).all()) == len(sessions)


def test_guest_copy_shows_matching_deadline_and_does_not_invite_after_it(setup, monkeypatch):
    app, (org, _, _) = setup
    owner = login(app, "owner")
    detail = create_event(
        owner, f"/workspace/{org}/events", guest_enabled="1", registration_until="2099-12-19T13:00",
    ).location
    path = guest_path(owner, detail)
    from html import unescape
    import re

    def invitation():
        raw = owner.get(detail).text
        return unescape(re.search(r"<pre[^>]+data-invitation-text[^>]*>(.*?)</pre>", raw, re.S).group(1))
    text = invitation()
    assert "Запись до 19 декабря 2099, 13:00 МСК." in text
    assert "Если нет аккаунта SOVET, оставьте заявку." in text
    assert "Ответ организатора появится на той же странице в этом браузере." in text
    assert text.count(path) == 1
    assert text.endswith(path)

    monkeypatch.setattr("events.utcnow", lambda: datetime(2099, 12, 19, 10, 0, tzinfo=timezone.utc))
    closed = invitation()
    assert "Запись закрыта." in closed
    assert "оставьте заявку" not in closed
    assert closed.endswith(path)
