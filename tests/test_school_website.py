from sqlalchemy import select

from app import db
from models import Membership, Organization, PublicIdea, SchoolWebsite
from school_website import default_site, TEXTS
from test_inbox import login, post, setup, token


def fields(**extra):
    defaults = default_site()
    return {**{key: defaults[key] for key in TEXTS}, **extra}


def revision(app, org):
    with app.app_context():
        site = db.session.get(SchoolWebsite, org)
        return site.revision if site else ""


def test_school_website_draft_publish_and_delete(setup):
    app, (org, _, ids) = setup
    owner, member, outsider = [login(app, x) for x in ("owner", "member", "outside")]
    anonymous = app.test_client()
    path = f"/workspace/{org}/website"
    public = "/website/school/a"
    assert owner.get(path).status_code == 200
    assert anonymous.get(public).status_code == 404
    assert anonymous.get(path + "/preview").status_code == 302
    assert outsider.get(path).status_code == 404
    assert owner.post(path, data=fields(action="publish")).status_code == 400
    assert post(member, path, **fields(action="publish")).status_code == 403

    seed = {"team.name": ["Тестовый участник"], "team.role": ["Редактор"],
            "team.kind": ["photo"], "team.url": ["/static/school-media/example.webp"],
            "buttons.label": ["Написать"], "buttons.url": ["#idea"],
            "social.label": ["Telegram"], "social.url": ["https://t.me/example"],
            "news.title": ["Тестовая публикация"], "news.category": ["Медиа"],
            "news.url": [""], "news.kind": ["photo"], "news.alt": [""], "news.link": [""]}
    assert post(owner, path, **fields(action="save", **seed)).status_code == 303
    assert anonymous.get(public).status_code == 404
    preview = owner.get(path + "/preview")
    assert preview.status_code == 200
    assert preview.headers["X-Frame-Options"] == "SAMEORIGIN"
    assert "form-action 'none'" in preview.headers["Content-Security-Policy"]
    html = preview.text
    order = [html.index(f'id="{key}"') for key in ("top", "idea", "news", "team", "footer")]
    assert sorted(order) == order
    assert "Тестовый участник" in html and "Тестовая публикация" in html
    old = revision(app, org)
    unstored = post(owner, path + "/preview", **fields(headline="Несохранённое изменение"))
    assert "Несохранённое изменение" in unstored.text and revision(app, org) == old
    assert post(owner, path, **fields(action="publish", revision=old, **seed)).status_code == 303
    assert post(owner, path, **fields(action="save", revision=old)).status_code == 409
    assert anonymous.get(public).headers["X-Frame-Options"] == "DENY"
    assert "Тестовый участник" in anonymous.get(public).text
    assert post(owner, path, **fields(action="save", revision=revision(app, org), headline="Новый черновик")).status_code == 303
    assert "Новый черновик" in owner.get(path + "/preview").text
    assert "Новый черновик" not in anonymous.get(public).text
    assert "Тестовый участник" in anonymous.get(public).text

    assert post(owner, f"/workspace/{org}/initiatives/intake", state="open").status_code == 303
    r = anonymous.post("/ideas/a", data={"csrf_token": token(anonymous, public),
        "title": "Синтетическая идея", "description": "Данные для проверки."}, follow_redirects=True)
    assert "Идея отправлена" in r.text
    assert post(owner, path, action="unpublish", revision=revision(app, org)).status_code == 303
    assert anonymous.get(public).status_code == 404
    assert post(owner, path, action="delete", confirm="not-a", revision=revision(app, org)).status_code == 400
    with app.app_context():
        db.session.get(Membership, (ids[1], org)).role = "admin"
        db.session.commit()
    assert post(member, path, action="delete", confirm="a", revision=revision(app, org)).status_code == 403
    assert post(owner, path, action="delete", confirm="a", revision=revision(app, org)).status_code == 303
    with app.app_context():
        assert db.session.get(SchoolWebsite, org) is None
        assert db.session.get(Organization, org) is not None
        assert db.session.scalar(select(PublicIdea).where(PublicIdea.organization_id == org)) is not None
        assert db.session.get(Membership, (ids[1], org)).role == "admin"


def test_school_media_scope_and_safe_urls(setup):
    app, (org, other, _) = setup
    app.config["SCHOOL_MEDIA_HOSTS"] = "assets.example.com, bad;unsafe"
    owner, member = login(app, "owner"), login(app, "member")
    path = f"/workspace/{org}/website"
    photo, video = "/api/photo/url/", "/api/video/url/"
    payload = {"organization_id": org, "url": "https://assets.example.com/poster.webp"}
    headers = {"X-CSRFToken": token(owner, path)}
    assert owner.post(photo, json=payload).status_code == 400
    assert owner.post(photo, json=payload, headers=headers).json == {"kind": "photo", "url": payload["url"]}
    assert owner.post(video, json={**payload, "url": "https://assets.example.com/report.mp4"}, headers=headers).json["kind"] == "video"
    assert owner.post(photo, json={**payload, "organization_id": other}, headers=headers).status_code == 404
    assert member.post(photo, json=payload, headers={"X-CSRFToken": token(member, "/workspace")}).status_code == 403
    for url in ("//assets.example.com/test.jpg", "https://unlisted.example.com/test.jpg",
                "https://assets.example.com:444/test.jpg", "https://assets.example.com/test.svg",
                "https://assets.example.com/user", "https://assets.example.com@unlisted.example.com/test.jpg"):
        assert owner.post(photo, json={**payload, "url": url}, headers=headers).status_code == 400
    for url in ("javascript:alert(1)", "https://example.com\\a", "//example.com", "https://user@example.com"):
        r = post(owner, path, **fields(action="save", **{"buttons.label": ["Test"], "buttons.url": [url]}))
        assert r.status_code == 400
    assert "https://assets.example.com" in owner.get(path + "/preview").headers["Content-Security-Policy"]
    assert "bad;unsafe" not in owner.get(path + "/preview").headers["Content-Security-Policy"]
