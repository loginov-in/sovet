from datetime import timedelta
from urllib.parse import urlsplit

from sqlalchemy import select, func
from models import (CouncilAssignment, CouncilConfig, CouncilPosition, CouncilUnit, EnrollmentLink,
                    EnrollmentRequest, User, Membership, utcnow)
from app import db
from test_permissions import setup, login, post, code, create, token


def configured(setup):
    app, org, other, ids = setup
    app.config["ENROLLMENT_LINKS_ENABLED"] = True
    with app.app_context():
        positions = []
        for ident in (org, other):
            unit = CouncilUnit(organization_id=ident, name="Тестовое министерство")
            db.session.add_all([CouncilConfig(organization_id=ident, enabled=True), unit])
            db.session.flush()
            role = CouncilPosition(organization_id=ident, unit_id=unit.id, name="Министр")
            db.session.add(role)
            db.session.flush()
            positions.append(role.id)
        db.session.commit()
    return app, org, other, positions


def link_for(c, org, uses=10):
    return urlsplit(code(post(c, f"/workspace/{org}/invitations/link", uses=uses, hours=24))).path


def apply(client, link, position, first="Тест"):
    return post(client, link, link, action="submit", first_name=first, last_name="Ученик", position_id=position)


def ids_for(org):
    return list(db.session.scalars(select(EnrollmentRequest.id).where(
        EnrollmentRequest.organization_id == org).order_by(EnrollmentRequest.id)))


def test_full_flow_moderation_scope_activation_and_password(setup):
    app, org, other, (pos, other_pos) = configured(setup)
    owner = login(app, "owner")
    path = link_for(owner, org)
    a, b, outsider = (app.test_client() for _ in range(3))
    assert apply(a, path, other_pos).status_code == 400
    assert apply(a, path, pos, "Первый").status_code == 303
    assert apply(b, path, pos, "Второй").status_code == 303
    assert "Заявка на рассмотрении" in a.get(path).text
    with app.app_context():
        first, second = ids_for(org)
        assert db.session.scalar(select(func.count(User.id))) == 5

    pending = f"/workspace/{org}/members?tab=enrollment"
    assert "Первый Ученик" in owner.get(pending).text
    assert "Первый Ученик" not in login(app, "guest").get(f"/workspace/{other}/members?tab=enrollment").text
    review = f"/workspace/{org}/enrollment/review"
    other_review = f"/workspace/{other}/enrollment/review"
    assert post(login(app, "guest"), other_review, action="approve", request_ids=first).status_code == 404
    assert post(login(app, "member"), review, action="approve", request_ids=first).status_code == 403
    assert post(owner, review, pending, action="approve", request_ids=[first, second]).status_code == 303
    assert "Создать пароль" in a.get(path).text
    assert "Создать пароль" not in outsider.get(path).text
    with app.app_context():
        username = db.session.get(EnrollmentRequest, first).login
        assert db.session.scalar(select(func.count(User.id))) == 5

    assert 'minlength="8"' in a.get(path).text
    assert post(a, path, path, action="activate", password="qW7nX4!", confirm="qW7nX4!").status_code == 400
    password = "qW7nX4!g"
    assert post(a, path, path, action="activate", password=password, confirm="different").status_code == 400
    assert post(a, path, path, action="activate", password=password, confirm=password).status_code == 303
    assert "Аккаунт готов" in a.get(path).text
    assert post(a, path, "/login", action="activate", password=password, confirm=password).status_code == 409
    assert post(a, "/login", "/login", email=username, password=password).status_code == 302
    assert a.get(f"/workspace/{org}").status_code == 200
    with app.app_context():
        user = db.session.scalar(select(User).where(User.email == username))
        assert user.first_name == "Первый"
        assert db.session.get(Membership, (user.id, org)).role == "member"
        assert db.session.get(CouncilAssignment, (pos, user.id)).organization_id == org
        assert db.session.get(EnrollmentRequest, first).first_name == ""


def test_closed_link_and_declined_request(setup):
    app, org, _, (pos, _) = configured(setup)
    owner = login(app, "owner")
    path = link_for(owner, org, uses=1)
    a, b = app.test_client(), app.test_client()
    preflight = a.get(path)
    assert "HttpOnly" in preflight.headers["Set-Cookie"]
    assert apply(a, path, pos).status_code == 303
    assert post(a, path, "/login", action="submit", first_name="Тест", last_name="Ученик", position_id=pos).status_code == 409
    assert "Запись закрыта" in b.get(path).text
    with app.app_context():
        (ident,) = ids_for(org)
        link = db.session.scalar(select(EnrollmentLink))
        assert link.use_count == 1
        link.expires_at = utcnow() - timedelta(seconds=1)
        db.session.commit()
    assert "Заявка на рассмотрении" in a.get(path).text
    assert post(owner, f"/workspace/{org}/enrollment/review", action="reject", request_ids=ident).status_code == 303
    assert "Заявку не одобрили" in a.get(path).text


def test_feature_off_and_existing_codes_unchanged(setup):
    app, org, _, _ = setup
    owner = login(app, "owner")
    assert post(owner, f"/workspace/{org}/invitations/link", hours=24, uses=3).status_code == 404
    assert code(create(owner, org))
