from sqlalchemy import func, select

from app import db
from models import PublicIdea, Task
from test_inbox import login, post, setup, token


def test_public_idea_to_private_dashboard_and_task(setup):
    app, (org, other, _) = setup
    owner, member, outsider = [login(app, name) for name in ("owner", "member", "outside")]
    visitor = app.test_client()
    public = "/ideas/a"
    dashboard = f"/workspace/{org}/initiatives"
    fields = {"title": "Уголок для чтения", "description": "Поставить полку в холле."}

    assert visitor.get(public).status_code == 404
    assert visitor.get(dashboard).status_code == 302
    assert outsider.get(dashboard).status_code == 404
    assert post(member, dashboard + "/intake", state="open").status_code == 403
    assert post(owner, dashboard + "/intake", state="open").status_code == 303
    open_page = owner.get(dashboard).text
    assert public in open_page
    assert "Скопировать ссылку на форму" in open_page
    assert "Предложений пока нет" in open_page
    assert visitor.post(public, data=fields).status_code == 400
    assert visitor.post(public, data={"csrf_token": token(visitor, public), "title": " "}).status_code == 400
    response = visitor.post(public, data={"csrf_token": token(visitor, public), **fields}, follow_redirects=True)
    assert "Идея отправлена" in response.text
    assert fields["title"] not in visitor.get(public).text

    with app.app_context():
        idea_id = db.session.scalar(select(PublicIdea.id))
    detail = f"{dashboard}/{idea_id}"
    assert fields["title"] in member.get(dashboard).text
    assert "Вынести решение" in owner.get(detail).text
    assert "Вынести решение" not in member.get(detail).text
    assert outsider.get(detail).status_code == 404
    assert outsider.get(f"/workspace/{other}/initiatives/{idea_id}").status_code == 404
    assert post(member, detail + "/comment", body="Уточним место у библиотекаря.").status_code == 303
    assert "Уточним место" in owner.get(detail).text
    assert "Уточним место" not in visitor.get(public).text
    assert post(member, detail + "/decision", status="accepted", decision="Поддерживаем.").status_code == 403
    for _ in range(2):
        assert post(owner, detail + "/decision", status="accepted", decision="Поддерживаем.").status_code == 303
    assert post(owner, detail + "/decision", status="rejected", decision="Нет.").status_code == 409
    with app.app_context():
        assert db.session.scalar(select(func.count(Task.id))) == 1
        task_id = db.session.get(PublicIdea, idea_id).task_id
    task = f"/workspace/{org}/tasks/{task_id}"
    assert task in member.get(detail).text
    assert "Поддерживаем." in member.get(detail).text
    assert "Вынести решение" not in owner.get(detail).text
    assert detail in member.get(task).text
    assert "<dt>Всего поручений</dt><dd>1</dd>" in member.get(dashboard).text
    accepted = member.get(dashboard + "?status=accepted").text
    assert 'aria-current="page">Принятые <span>1</span>' in accepted
    assert fields["title"] in accepted
    assert 'aria-label="Комментариев: 1"' in accepted
    pending = member.get(dashboard + "?status=pending").text
    assert fields["title"] not in pending
    assert "Показать все предложения" in pending
    assert member.get(dashboard + "?status=unknown").status_code == 404
    assert "<dt>Всего поручений</dt><dd>0</dd>" in outsider.get(f"/workspace/{other}/initiatives").text

    assert post(owner, dashboard + "/intake", state="closed").status_code == 303
    assert visitor.get(public).status_code == 404
    assert owner.get(detail).status_code == 200


def test_public_idea_intake_limits_repeated_submissions(setup):
    app, (org, _, _) = setup
    owner, visitor = login(app, "owner"), app.test_client()
    assert post(owner, f"/workspace/{org}/initiatives/intake", state="open").status_code == 303
    csrf = token(visitor, "/ideas/a")
    for number in range(8):
        response = visitor.post("/ideas/a", data={
            "csrf_token": csrf, "title": f"Идея {number}", "description": "Описание идеи.",
        })
        assert response.status_code == 303
    assert visitor.post("/ideas/a", data={
        "csrf_token": csrf, "title": "Девятая идея", "description": "Описание идеи.",
    }).status_code == 429
