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
