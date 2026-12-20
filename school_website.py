"""Organization-scoped school websites and allowlisted media URL registration."""
import re
import secrets
from urllib.parse import urlsplit

from flask import abort, current_app, g, jsonify, make_response, redirect, render_template, request, url_for
from sqlalchemy import select

from app import db
from audit import record
from models import Organization, SchoolWebsite
from organizations import organization_required
from permissions import lock_manager

CATEGORIES = ("Медиа", "IT", "Спорт", "Школа")
HOSTNAME = re.compile(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?\.[a-z]{2,63}\Z")
MEDIA_EXTENSIONS = {"photo": (".jpg", ".jpeg", ".png", ".webp", ".avif", ".gif"),
                    "video": (".mp4", ".webm")}
FIELDS = {
    "media": (("url", 900), ("kind", 5), ("alt", 160)),
    "buttons": (("label", 60), ("url", 900)),
    "news": (("title", 160), ("category", 16), ("url", 900), ("kind", 5), ("alt", 160), ("link", 900)),
    "team": (("name", 100), ("role", 100), ("url", 900), ("kind", 5)),
    "social": (("label", 60), ("url", 900)),
}
LIMITS = {"media": 2, "buttons": 4, "news": 8, "team": 12, "social": 6}
TEXTS = {
    "headline": ("Пространство ученических решений.", 120),
    "idea_title": ("Есть идея, как сделать школу ещё лучше?", 120),
    "news_title": ("Что мы делаем?", 100),
    "news_intro": ("Всё, чем живёт ученический совет.", 240),
    "team_title": ("Команда ШУС", 100),
    "team_intro": ("Люди, которые развивают школу, реализуют инициативы и воплощают идеи учеников в жизнь.", 240),
    "footer": ("Школьный ученический совет", 120),
}


def default_site():
    return {**{key: value for key, (value, _) in TEXTS.items()},
            **{key: [] for key in FIELDS},
            "buttons": [{"label": "Состав ШУС", "url": "#team"},
                        {"label": "Стать участником", "url": "/register"}]}


def media_hosts():
    return sorted({x for value in current_app.config["SCHOOL_MEDIA_HOSTS"].split(",")
                   if HOSTNAME.fullmatch(x := value.strip().lower())})


def split_url(value):
    if not isinstance(value, str) or not value or len(value) > 900:
        raise ValueError("Вставьте ссылку длиной до 900 символов.")
    if re.search(r"[\x00-\x20\x7f\\]", value):
        raise ValueError("В ссылке есть недопустимые символы.")
    try:
        return urlsplit(value)
    except ValueError:
        raise ValueError("Проверьте формат ссылки.") from None


def https_host(parts):
    host = parts.hostname
    if parts.scheme != "https" or not host or not HOSTNAME.fullmatch(host) or parts.netloc.lower() not in {host, host + ":443"}:
        raise ValueError("Нужна обычная HTTPS-ссылка без логина и пароля.")
    return host


def link_url(value):
    parts = split_url(value)
    if value == "/register" or re.fullmatch(r"#[a-z][a-z0-9-]{0,50}", value):
        return value
    https_host(parts)
    return value


def media_url(value, kind):
    parts = split_url(value)
    if kind not in MEDIA_EXTENSIONS or not parts.path.lower().endswith(MEDIA_EXTENSIONS[kind]):
        raise ValueError("Нужна прямая ссылка на изображение или на видео MP4/WebM.")
    local = not parts.scheme and not parts.netloc and re.fullmatch(
        r"/static/school-media/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_.-]+", parts.path)
    if not local and https_host(parts) not in media_hosts():
        raise ValueError("Этот домен не разрешён для школьных медиа.")
    return value


def normalize(form):
    result = {}
    for key, (_, limit) in TEXTS.items():
        value = form.get(key, "").strip()
        if not value or len(value) > limit or "\x00" in value:
            raise ValueError(f"Заполните «{TEXTS[key][0]}» (до {limit} символов).")
        result[key] = value
    for section, fields in FIELDS.items():
        columns = [form.getlist(f"{section}.{field}") for field, _ in fields]
        if len({len(values) for values in columns}) != 1 or len(columns[0]) > LIMITS[section]:
            raise ValueError("Превышен лимит карточек или получены неполные поля.")
        rows = []
        for values in zip(*columns):
            row = {key: value.strip() for (key, _), value in zip(fields, values)}
            if any(len(row[key]) > limit or "\x00" in row[key] for key, limit in fields):
                raise ValueError("Одно из полей слишком длинное.")
            if section in {"buttons", "social"}:
                if not row["label"]:
                    raise ValueError("Укажите подпись ссылки.")
                row["url"] = link_url(row["url"])
            if section in {"media", "news", "team"} and row["url"]:
                row["url"] = media_url(row["url"], row["kind"])
                if section == "team" and row["kind"] != "photo":
                    raise ValueError("В карточку участника можно добавить только фото.")
                if section != "team" and row["kind"] == "photo" and not row["alt"]:
                    raise ValueError("Добавьте описание фотографии.")
            elif section == "media":
                raise ValueError("Добавьте ссылку на медиа или уберите пустую карточку.")
            if section == "news":
                if not row["title"] or row["category"] not in CATEGORIES:
                    raise ValueError("Заполните название и выберите рубрику новости.")
                if row["link"]:
                    row["link"] = link_url(row["link"])
            if section == "team" and (not row["name"] or not row["role"]):
                raise ValueError("Заполните имя и должность участника.")
            rows.append(row)
        result[section] = rows
    return result


def require_manager():
    if g.membership.role not in {"owner", "admin"}:
        abort(403)


def site_response(org, content, preview=False):
    r = make_response(render_template("school_website.html", organization=org, content=content,
                                      categories=CATEGORIES, preview=preview))
    hosts = " ".join("https://" + host for host in media_hosts())
    ancestors = "'self'" if preview else "'none'"
    form_action = "'none'" if preview else "'self'"
    r.headers["Content-Security-Policy"] = (
        f"default-src 'self'; img-src 'self' {hosts}; media-src 'self' {hosts}; "
        f"object-src 'none'; frame-ancestors {ancestors}; base-uri 'none'; form-action {form_action}"
    )
    r.headers["Referrer-Policy"] = "no-referrer"
    if preview:
        r.headers["X-Frame-Options"] = "SAMEORIGIN"
        r.headers["X-Robots-Tag"] = "noindex, nofollow"
    return r


def init_school_website(app):
    @app.get("/website/school/<slug>")
    def school_website(slug):
        org = db.session.scalar(select(Organization).where(Organization.slug == slug))
        site = db.session.get(SchoolWebsite, org.id) if org else None
        if site is None or site.published is None:
            abort(404)
        return site_response(org, site.published)

    @app.route("/workspace/<int:organization_id>/website/preview", methods=["GET", "POST"])
    @organization_required
    def school_website_preview(organization_id):
        require_manager()
        site = db.session.get(SchoolWebsite, organization_id)
        if request.method == "POST":
            try:
                content = normalize(request.form)
            except ValueError as exc:
                response = make_response(render_template("school_website_preview_error.html", error=str(exc)), 400)
                response.headers["X-Frame-Options"] = "SAMEORIGIN"
                response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'self'; object-src 'none'; form-action 'none'"
                return response
        else:
            content = site.draft if site else default_site()
        return site_response(g.organization, content, preview=True)

    @app.route("/workspace/<int:organization_id>/website", methods=["GET", "POST"])
    @organization_required
    def school_website_editor(organization_id):
        require_manager()
        def editor(site, error=None, status=200, form=None):
            content = site.draft if site else default_site()
            if form is not None:
                content = {key: form.get(key, "")[:limit] for key, (_, limit) in TEXTS.items()}
                for section, fields in FIELDS.items():
                    columns = [form.getlist(f"{section}.{field}")[:LIMITS[section]] for field, _ in fields]
                    content[section] = [dict((field, value[:limit]) for (field, limit), value in zip(fields, values))
                                        for values in zip(*columns)]
            return render_template("school_website_editor.html", section="school-website",
                                   organization=g.organization, role=g.membership.role, site=site,
                                   content=content, texts=TEXTS,
                                   limits=LIMITS, categories=CATEGORIES, error=error), status

        if request.method == "GET":
            return editor(db.session.get(SchoolWebsite, organization_id))

        role = lock_manager(organization_id)
        site = db.session.get(SchoolWebsite, organization_id)
        action = request.form.get("action")
        if action not in {"save", "publish", "unpublish", "delete"}:
            abort(400)
        if request.form.get("revision", "") != (site.revision if site else ""):
            return editor(site, "Сайт уже изменился. Проверьте новую версию перед сохранением.", 409)
        if action in {"unpublish", "delete"}:
            if site is None:
                abort(404)
            if action == "delete":
                if role != "owner":
                    abort(403)
                if request.form.get("confirm") != g.organization.slug:
                    abort(400)
                db.session.delete(site)
            else:
                site.published = None
                site.revision = secrets.token_hex(16)
        else:
            try:
                content = normalize(request.form)
            except ValueError as exc:
                return editor(site, str(exc), 400, request.form)
            if site is None:
                site = SchoolWebsite(organization_id=organization_id)
                db.session.add(site)
            site.draft = content
            if action == "publish":
                site.published = content
            site.revision = secrets.token_hex(16)
        record(organization_id, "school_website." + action)
        db.session.commit()
        return redirect(url_for("school_website_editor", organization_id=organization_id, saved=action), code=303)

    @app.post("/api/photo/url/", defaults={"kind": "photo"})
    @app.post("/api/video/url/", defaults={"kind": "video"})
    def school_media_resolve(kind):
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or type(payload.get("organization_id")) is not int:
            return jsonify(error="Укажите организацию и ссылку."), 400
        # Same authenticated tenant and manager policy as the editor. No remote fetch.
        return school_media_for_org(payload["organization_id"], kind, payload.get("url"))

    @organization_required
    def school_media_for_org(organization_id, kind, raw_url):
        require_manager()
        try:
            return jsonify(kind=kind, url=media_url(raw_url, kind))
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
