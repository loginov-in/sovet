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


def test_uploads_are_private_until_published_and_removed_with_site(setup):
    import io
    from datetime import timedelta
    from PIL import Image, PngImagePlugin
    from models import SchoolWebsiteAsset, utcnow
    from school_media_fixtures import MP4, WEBM
    app, (org, other, _) = setup
    owner, member, outsider = [login(app, x) for x in ("owner", "member", "outside")]
    visitor = app.test_client()
    editor = f"/workspace/{org}/website"
    public = "/website/school/a"
    png = io.BytesIO()
    meta = PngImagePlugin.PngInfo()
    meta.add_text("private_note", "not preserved")
    Image.new("RGB", (30, 20), "purple").save(png, format="PNG", pnginfo=meta)
    png = png.getvalue()

    def upload(client, name, blob, instance=org, kind="photo", csrf=True):
        return client.post(f"/api/{kind}/upload/", data={"organization_id": instance, "file": (io.BytesIO(blob), name)},
                           headers={"X-CSRFToken": token(client, "/workspace")} if csrf else {})
    assert upload(owner, "portrait.png", png, csrf=False).status_code == 400
    assert upload(member, "portrait.png", png).status_code == 403
    assert upload(outsider, "portrait.png", png).status_code == 404
    assert upload(owner, "portrait.png", png, instance=other).status_code == 404
    assert upload(owner, "not-image.png", b"not a photo").status_code == 400
    assert upload(owner, "not-video.mp4", png, kind="video").status_code == 400
    picture = upload(owner, "portrait.png", png)
    video = upload(owner, "event.webm", WEBM, kind="video")
    clip = upload(owner, "event.mp4", MP4, kind="video")
    assert picture.status_code == video.status_code == clip.status_code == 201
    photo_url, video_url, clip_url = [res.json["url"] for res in (picture, video, clip)]
    assert visitor.get(photo_url).status_code == 404
    assert visitor.get(video_url).status_code == 404
    assert member.get(photo_url).status_code == 404
    assert outsider.get(photo_url).status_code == 404
    stored = owner.get(photo_url)
    assert stored.content_type == "image/webp"
    assert stored.headers["Cache-Control"] == "no-store"
    with Image.open(io.BytesIO(stored.data)) as image:
        assert image.size == (30, 20)
        assert "private_note" not in image.info
    assert owner.get(clip_url).content_type == "video/mp4"

    draft = {"team.name": ["Тестовый участник"], "team.role": ["Редактор"],
             "team.kind": ["photo"], "team.url": [photo_url],
             "media.kind": ["video"], "media.url": [video_url], "media.alt": ["Тестовый ролик"]}
    assert post(outsider, f"/workspace/{other}/website", **fields(action="publish", **draft)).status_code == 400
    assert post(owner, editor, **fields(action="save", **draft)).status_code == 303
    assert photo_url in owner.get(editor + "/preview").text
    assert visitor.get(photo_url).status_code == 404
    assert post(owner, editor, **fields(action="publish", revision=revision(app, org), **draft)).status_code == 303
    assert photo_url in visitor.get(public).text
    assert visitor.get(photo_url).status_code == 200
    assert visitor.get(clip_url).status_code == 404
    assert visitor.get(photo_url.replace("/a/", "/b/")).status_code == 404
    part = visitor.get(video_url, headers={"Range": "bytes=0-15"})
    assert part.status_code == 206
    assert part.content_type == "video/webm" and part.data == WEBM[:16]

    with app.app_context():
        for asset in db.session.scalars(select(SchoolWebsiteAsset)).all():
            asset.created_at = utcnow() - timedelta(days=3)
        db.session.commit()
    assert upload(owner, "again.png", png).status_code == 201
    assert owner.get(clip_url).status_code == 404
    assert visitor.get(video_url).status_code == 200
    assert post(owner, editor, action="unpublish", revision=revision(app, org)).status_code == 303
    assert visitor.get(photo_url).status_code == 404
    assert owner.get(photo_url).status_code == 200
    assert post(owner, editor, action="delete", confirm="a", revision=revision(app, org)).status_code == 303
    assert owner.get(photo_url).status_code == 404
    with app.app_context():
        assert not db.session.scalars(select(SchoolWebsiteAsset)).all()


def test_school_upload_limits_match_editor_and_enforce_exact_boundary(setup, monkeypatch):
    import io
    from PIL import Image
    from school_media_fixtures import WEBM
    from school_website import MEDIA_UPLOAD_LIMITS

    app, (org, _, _) = setup
    owner = login(app, "owner")
    editor_path = f"/workspace/{org}/website"
    page = owner.get(editor_path).text
    assert MEDIA_UPLOAD_LIMITS == {"photo": 16 * 1024 * 1024, "video": 50 * 1024 * 1024}
    assert "Фото до 16 МБ" in page and "видео MP4/WebM до 50 МБ" in page
    assert 'data-upload-photo-limit="16777216"' in page
    assert 'data-upload-video-limit="52428800"' in page
    headers = {"X-CSRFToken": token(owner, editor_path)}

    photo = io.BytesIO()
    Image.new("RGB", (5, 5), "purple").save(photo, format="PNG")
    for kind, name, payload in (("photo", "photo.png", photo.getvalue()), ("video", "clip.webm", WEBM)):
        # Exercise the actual multipart boundary without large CI fixtures.
        monkeypatch.setitem(MEDIA_UPLOAD_LIMITS, kind, len(payload))
        for size, expected in ((len(payload), 201), (len(payload) + 1, 413)):
            data = payload if size == len(payload) else payload + b"\0"
            response = owner.post(f"/api/{kind}/upload/", headers=headers,
                                  data={"organization_id": org, "file": (io.BytesIO(data), name)})
            assert response.status_code == expected


def test_school_website_team_limit_is_twenty(setup):
    app, (org, _, _) = setup
    owner = login(app, "owner")
    editor = f"/workspace/{org}/website"
    public = "/website/school/a"

    def team(size):
        return {
            "team.name": [f"Участник {index:02}" for index in range(1, size + 1)],
            "team.role": ["Участник ШУС"] * size,
            "team.kind": ["photo"] * size,
            "team.url": [""] * size,
        }

    page = owner.get(editor).text
    assert 'data-sw-list data-limit="20"' in page
    preview = post(owner, editor + "/preview", **fields(**team(20)))
    assert preview.status_code == 200
    assert preview.text.count("<article data-school-member") == 20
    assert post(owner, editor, **fields(action="publish", **team(20))).status_code == 303
    site = app.test_client()
    published = site.get(public)
    assert published.status_code == 200
    assert published.text.count("<article data-school-member") == 20
    assert "Участник 20" in published.text
    saved_revision = revision(app, org)
    over_limit = fields(action="publish", revision=saved_revision, **team(21))
    assert post(owner, editor, **over_limit).status_code == 400
    assert revision(app, org) == saved_revision
    assert site.get(public).text.count("<article data-school-member") == 20


def test_join_is_opt_in_private_and_separate_from_ideas(setup):
    from models import SchoolJoinRequest
    app, (org, other, _) = setup
    owner = login(app, "owner")
    member = login(app, "member")
    outsider = login(app, "outside")
    visitor = app.test_client()
    editor = f"/workspace/{org}/website"
    inbox = editor + "/applications"
    public = "/website/school/a"
    join = public + "/join/2"
    ajax = {"Accept": "application/json"}
    draft = {
        "buttons.label": ["Состав ШУС", "Стать участником"],
        "buttons.url": ["#team", ""],
        "buttons.action": ["link", "join"],
        "buttons.sheet_title": ["", "Вступить в совет"],
    }
    preview = post(owner, editor + "/preview", **fields(**draft))
    assert preview.status_code == 200 and "Вступить в совет" in preview.text
    assert "form-action 'none'" in preview.headers["Content-Security-Policy"]
    assert post(owner, editor, **fields(action="publish", **draft)).status_code == 400
    assert visitor.get(join).status_code == 404

    app.config["SCHOOL_JOIN_ENABLED"] = True
    assert post(owner, editor, **fields(action="publish", **draft)).status_code == 303
    assert visitor.get(join).status_code == 200
    assert visitor.get(public + "/join/1").status_code == 404
    html = visitor.get(public).text
    assert 'href="#team"' in html and f'href="{join}"' in html
    assert 'id="join-sheet-2"' in html
    applicant = dict(first_name="Тест", last_name="Примеров", school_class="8Т", username="@test_member")
    assert visitor.post(join, data=applicant, headers=ajax).status_code == 400
    csrf = token(visitor, join)
    assert visitor.post(join, data={**applicant, "csrf_token": csrf, "username": "https://example.org/"}, headers=ajax).status_code == 400
    for _ in range(2):
        r = visitor.post(join, data={**applicant, "csrf_token": csrf}, headers=ajax)
        assert r.status_code == 200 and r.json == {"ok": True}
    assert "Примеров" not in visitor.get(public).text
    assert visitor.get(inbox).status_code == 302
    assert member.get(inbox).status_code == 403
    assert outsider.get(inbox).status_code == 404
    assert "no-store" in owner.get(inbox).headers["Cache-Control"]
    assert "Примеров" in owner.get(inbox).text

    assert post(owner, f"/workspace/{org}/initiatives/intake", state="open").status_code == 303
    idea = visitor.post("/ideas/a", data={"title": "Тест идеи", "description": "Без контактов", "csrf_token": csrf}, headers=ajax)
    assert idea.status_code == 200 and idea.json == {"ok": True}
    with app.app_context():
        entry = db.session.scalars(select(SchoolJoinRequest)).one()
        entry_id = entry.id
        assert db.session.scalars(select(PublicIdea)).one().title == "Тест идеи"
    assert "Тест идеи" not in owner.get(inbox).text
    assert post(outsider, f"/workspace/{other}/website/applications/{entry_id}/delete").status_code == 404
    assert post(member, inbox + f"/{entry_id}/delete").status_code == 403
    assert post(owner, inbox + f"/{entry_id}/delete").status_code == 303
    assert "Примеров" not in owner.get(inbox).text
    assert post(owner, editor, action="unpublish", revision=revision(app, org)).status_code == 303
    assert visitor.get(join).status_code == 404
