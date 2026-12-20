"""Organization-scoped school websites and allowlisted media URL registration."""
import io
import re
import secrets
import warnings
from datetime import timedelta
from urllib.parse import urlsplit

from flask import abort, current_app, g, jsonify, make_response, redirect, render_template, request, send_file, session, url_for
from flask_login import current_user
from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import delete, func, select

from account import allow_attempt
from app import db
from audit import record
from models import Membership, Organization, SchoolJoinRequest, SchoolWebsite, SchoolWebsiteAsset, utcnow
from organizations import organization_required
from permissions import lock_manager

CATEGORIES = ("Медиа", "IT", "Спорт", "Школа")
HOSTNAME = re.compile(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?\.[a-z]{2,63}\Z")
MEDIA_EXTENSIONS = {"photo": (".jpg", ".jpeg", ".png", ".webp", ".avif", ".gif"),
                    "video": (".mp4", ".webm")}
MEDIA_UPLOAD_LIMITS = {"photo": 16 * 1024 * 1024, "video": 50 * 1024 * 1024}
MEDIA_STORAGE_LIMIT = 128 * 1024 * 1024
MEDIA_ASSET_LIMIT = 200
MEDIA_EXT_BY_TYPE = {"image/webp": "webp", "video/mp4": "mp4", "video/webm": "webm"}
ASSET_PATH = re.compile(r"/website/school/([a-z0-9-]+)/media/([a-f0-9]{32})\.(webp|mp4|webm)\Z")
FIELDS = {
    "media": (("url", 900), ("kind", 5), ("alt", 160)),
    "buttons": (("label", 60), ("url", 900)),
    "news": (("title", 160), ("category", 16), ("url", 900), ("kind", 5), ("alt", 160), ("link", 900)),
    "team": (("name", 100), ("role", 100), ("url", 900), ("kind", 5)),
    "social": (("label", 60), ("url", 900)),
}
LIMITS = {"media": 2, "buttons": 4, "news": 8, "team": 20, "social": 6}
TEXTS = {
    "headline": ("Пространство ученических решений.", 120),
    "idea_title": ("Есть идея, как сделать школу ещё лучше?", 120),
    "news_title": ("Что мы делаем?", 100),
    "news_intro": ("Всё, чем живёт ученический совет.", 240),
    "team_title": ("Команда ШУС", 100),
    "team_intro": ("Люди, которые развивают школу, реализуют инициативы и воплощают идеи учеников в жизнь.", 240),
    "footer": ("Школьный ученический совет", 120),
}


JOIN_COPY = {
    "sheet_title": ("Вступление в ШУС", 80),
    "sheet_intro": ("Оставь контакты, чтобы команда совета могла с тобой связаться.", 240),
    "sheet_submit": ("Отправить заявку", 40),
    "sheet_success": ("Заявку увидит команда ШУС. Если нужно, с тобой свяжутся по юзернейму.", 180),
}
BUTTON_OPTIONS = (("action", 8), *((key, limit) for key, (_, limit) in JOIN_COPY.items()))


def section_columns(form, section, fields):
    columns = [form.getlist(f"{section}.{field}") for field, _ in fields]
    if section == "buttons":
        columns += [form.getlist(f"buttons.{field}") or [""] * len(columns[0])
                    for field, _ in BUTTON_OPTIONS]
        fields += BUTTON_OPTIONS
    return fields, columns


def join_buttons(content):
    return {n: button for n, button in enumerate((content or {}).get("buttons", []), 1)
            if button.get("action") == "join"}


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


def stored_path(asset, slug):
    return url_for("school_media_file", slug=slug, asset_id=asset.id, extension=MEDIA_EXT_BY_TYPE[asset.mime])


def referenced_assets(content, org):
    if not content:
        return set()
    return {match[2] for name in ("media", "news", "team") for item in content.get(name, [])
            if (match := ASSET_PATH.fullmatch(item.get("url", ""))) and match[1] == org.slug}


def prune_pending_assets(org):
    site = db.session.get(SchoolWebsite, org.id)
    used = (referenced_assets(site.draft, org) | referenced_assets(site.published, org)) if site else set()
    predicate = [SchoolWebsiteAsset.organization_id == org.id,
                 SchoolWebsiteAsset.created_at < utcnow() - timedelta(hours=48)]
    if used:
        predicate.append(SchoolWebsiteAsset.id.notin_(used))
    db.session.execute(delete(SchoolWebsiteAsset).where(*predicate))


def prepare_photo(data):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP", "AVIF", "GIF")) as img:
                if img.width * img.height > 24_000_000 or getattr(img, "is_animated", False):
                    raise ValueError("Загрузите одно фото размером до 24 мегапикселей.")
                image = ImageOps.exif_transpose(img).convert("RGBA")
                image.thumbnail((2000, 2000), Image.Resampling.LANCZOS)
                image.info.clear()
                out = io.BytesIO()
                image.save(out, format="WEBP", quality=86)
                return out.getvalue(), "image/webp"
    except (OSError, SyntaxError, UnidentifiedImageError, Image.DecompressionBombError,
            Image.DecompressionBombWarning) as exc:
        raise ValueError("Это не поддерживаемое изображение. Выберите JPG, PNG, WebP, AVIF или GIF.") from exc


def video_mime(data):
    # Verify the container structure, not the user-supplied MIME type, without decoding media.
    if data.startswith(b"\x1a\x45\xdf\xa3"):
        # EBML header contains the exact WebM DocType and is followed by a Segment.
        first = data[4:5]
        size_width = next((i for i in range(1, 5) if first and first[0] & (1 << (8 - i))), 0)
        if size_width and len(data) >= 4 + size_width:
            end = 4 + size_width + (int.from_bytes(data[4:4 + size_width], "big") & ((1 << (7 * size_width)) - 1))
            if end <= 4096 and b"\x42\x82\x84webm" in data[4 + size_width:end] and data[end:end + 4] == b"\x18\x53\x80\x67":
                return "video/webm"
    elif data[4:8] == b"ftyp":
        offset, kinds = 0, set()
        for _ in range(4096):
            if offset == len(data):
                if {b"ftyp", b"moov", b"mdat"} <= kinds:
                    return "video/mp4"
                break
            if offset + 8 > len(data):
                break
            size = int.from_bytes(data[offset:offset + 4], "big")
            tag = data[offset + 4:offset + 8]
            if size < 8 or offset + size > len(data) or (tag in {b"moov", b"mdat"} and size == 8):
                break
            if offset == 0:
                if not 16 <= size <= 1024 or size % 4:
                    break
                brands = [data[i:i + 4] for i in range(8, size, 4) if i != 12]
                if not any(b in {b"isom", b"iso2", b"iso5", b"iso6", b"mp41", b"mp42", b"avc1"} for b in brands):
                    break
            kinds.add(tag)
            offset += size
    raise ValueError("Загрузите видео в формате MP4 или WebM. Для iPhone подойдёт экспорт в MP4.")


def media_url(value, kind, org=None):
    parts = split_url(value)
    if kind not in MEDIA_EXTENSIONS or not parts.path.lower().endswith(MEDIA_EXTENSIONS[kind]):
        raise ValueError("Нужна прямая ссылка на изображение или на видео MP4/WebM.")
    if match := ASSET_PATH.fullmatch(value):
        asset = db.session.get(SchoolWebsiteAsset, match[2]) if org and match[1] == org.slug else None
        if not asset or asset.organization_id != org.id or asset.kind != kind or MEDIA_EXT_BY_TYPE[asset.mime] != match[3]:
            raise ValueError("Этот файл недоступен для сайта вашей организации.")
        return value
    local = not parts.scheme and not parts.netloc and re.fullmatch(
        r"/static/school-media/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_.-]+", parts.path)
    if not local and https_host(parts) not in media_hosts():
        raise ValueError("Этот домен не разрешён для школьных медиа.")
    return value


def normalize(form, org=None):
    result = {}
    for key, (_, limit) in TEXTS.items():
        value = form.get(key, "").strip()
        if not value or len(value) > limit or "\x00" in value:
            raise ValueError(f"Заполните «{TEXTS[key][0]}» (до {limit} символов).")
        result[key] = value
    for section, fields in FIELDS.items():
        fields, columns = section_columns(form, section, fields)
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
                action = row.get("action") or "link"
                if action == "join" and section == "buttons":
                    row["url"] = ""
                    row["action"] = action
                    for key, (default, _) in JOIN_COPY.items():
                        row[key] = row[key] or default
                elif action == "link":
                    row = {"label": row["label"], "url": link_url(row["url"])}
                else:
                    raise ValueError("Выберите действие кнопки.")
            if section in {"media", "news", "team"} and row["url"]:
                row["url"] = media_url(row["url"], row["kind"], org)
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
                                      categories=CATEGORIES, preview=preview, joins=join_buttons(content),
                                      join_enabled=current_app.config["SCHOOL_JOIN_ENABLED"]))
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
                content = normalize(request.form, g.organization)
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
                    fields, columns = section_columns(form, section, fields)
                    columns = [values[:LIMITS[section]] for values in columns]
                    content[section] = [dict((field, value[:limit]) for (field, limit), value in zip(fields, values))
                                        for values in zip(*columns)]
            return render_template("school_website_editor.html", section="school-website",
                                   organization=g.organization, role=g.membership.role, site=site,
                                   content=content, texts=TEXTS,
                                   limits=LIMITS, media_upload_limits=MEDIA_UPLOAD_LIMITS,
                                   categories=CATEGORIES, join_copy=JOIN_COPY, error=error), status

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
                db.session.execute(delete(SchoolWebsiteAsset).where(SchoolWebsiteAsset.organization_id == organization_id))
                db.session.execute(delete(SchoolJoinRequest).where(SchoolJoinRequest.organization_id == organization_id))
                db.session.delete(site)
            else:
                site.published = None
                site.revision = secrets.token_hex(16)
        else:
            try:
                content = normalize(request.form, g.organization)
            except ValueError as exc:
                return editor(site, str(exc), 400, request.form)
            if action == "publish" and join_buttons(content) and not current_app.config["SCHOOL_JOIN_ENABLED"]:
                return editor(site, "Приём заявок выключен на сервере. Можно сохранить черновик и проверить форму в предпросмотре.", 400, request.form)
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

    @app.route("/website/school/<slug>/join/<int:button_id>", methods=["GET", "POST"])
    def school_join(slug, button_id):
        if not current_app.config["SCHOOL_JOIN_ENABLED"]:
            abort(404)
        org_id = db.session.scalar(select(Organization.id).where(Organization.slug == slug))
        site = db.session.get(SchoolWebsite, org_id) if org_id is not None else None
        button = join_buttons(site.published).get(button_id) if site is not None else None
        if button is None:
            abort(404)

        wants_json = request.method == "POST" and request.accept_mimetypes.best == "application/json"

        def page(error=None, status=200, sent=False, fields=None):
            if wants_json:
                return (jsonify(error=error), status) if error else (jsonify(ok=True), status)
            response = make_response(render_template(
                "school_join_form.html", slug=slug, button_id=button_id, item=button,
                error=error, sent=sent, values=fields or {},
            ), status)
            response.headers["Cache-Control"] = "no-store"
            return response

        if request.method == "GET":
            return page()
        values = {key: request.form.get(key, "").strip() for key in
                  ("first_name", "last_name", "school_class", "username")}
        if (not all(re.fullmatch(r"[^\W\d_][^\d\x00-\x1f<>]{0,59}", values[key])
                    for key in ("first_name", "last_name"))
                or not re.fullmatch(r"[0-9A-Za-zА-Яа-яЁё .«»\-]{1,16}", values["school_class"])
                or not re.fullmatch(r"@?[A-Za-z0-9_]{3,32}", values["username"])):
            return page("Проверь имя, фамилию, класс и юзернейм без ссылки.", 400, fields=values)
        values["username"] = "@" + values["username"].lstrip("@").lower()
        ip = request.remote_addr or "unknown"
        if (not allow_attempt(f"school-join-session-{org_id}", session.get("csrf_token") or ip, 5)
                or not allow_attempt(f"school-join-ip-{org_id}", ip, 30)
                or not allow_attempt("school-join-org", str(org_id), 120)):
            return page("Слишком много попыток. Попробуй чуть позже.", 429, fields=values)
        # Lock the organization first, just like publishing and deletion.
        if db.session.scalar(select(Organization.id).where(
            Organization.id == org_id,
        ).with_for_update()) is None:
            abort(404)
        site = db.session.get(SchoolWebsite, org_id, populate_existing=True)
        current_button = join_buttons(site.published).get(button_id) if site is not None else None
        if current_button != button:
            return page("Форма изменилась. Обнови страницу и попробуй снова.", 409, fields=values)
        existing = db.session.scalar(select(SchoolJoinRequest.id).filter_by(
            organization_id=org_id, **values,
        ).limit(1))
        if existing is None:
            db.session.add(SchoolJoinRequest(organization_id=org_id, **values))
        db.session.commit()
        return page(sent=True)

    @app.get("/workspace/<int:organization_id>/website/applications")
    @organization_required
    def school_join_requests(organization_id):
        require_manager()
        rows = db.paginate(select(SchoolJoinRequest).where(
            SchoolJoinRequest.organization_id == organization_id,
        ).order_by(SchoolJoinRequest.id.desc()), per_page=30)
        response = make_response(render_template("school_join_requests.html", organization=g.organization,
                                                 section="school-website", role=g.membership.role, rows=rows))
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.post("/workspace/<int:organization_id>/website/applications/<int:request_id>/delete")
    @organization_required
    def school_join_delete(organization_id, request_id):
        lock_manager(organization_id)
        result = db.session.execute(delete(SchoolJoinRequest).where(
            SchoolJoinRequest.id == request_id, SchoolJoinRequest.organization_id == organization_id,
        ))
        if not result.rowcount:
            abort(404)
        record(organization_id, "school_join.delete", request_id)
        db.session.commit()
        return redirect(url_for("school_join_requests", organization_id=organization_id), code=303)

    @app.post("/api/photo/upload/", defaults={"kind": "photo"})
    @app.post("/api/video/upload/", defaults={"kind": "video"})
    def school_media_upload(kind):
        org_id = request.form.get("organization_id", type=int)
        if not org_id or "file" not in request.files:
            return jsonify(error="Выберите файл для загрузки."), 400
        return school_media_upload_for_org(org_id, kind)

    @organization_required
    def school_media_upload_for_org(organization_id, kind):
        require_manager()
        if not allow_attempt(f"school-upload-{organization_id}", str(current_user.id), 20):
            return jsonify(error="Слишком много загрузок. Попробуйте позже."), 429
        limit = MEDIA_UPLOAD_LIMITS[kind]
        data = request.files["file"].stream.read(limit + 1)
        if not data or len(data) > limit:
            return jsonify(error=f"Файл пустой или больше {limit // (1024 * 1024)} МБ."), 413
        try:
            raw, mime = prepare_photo(data) if kind == "photo" else (data, video_mime(data))
        except ValueError as exc:
            return jsonify(error=str(exc)), 400

        lock_manager(organization_id)
        prune_pending_assets(g.organization)
        total, count = db.session.execute(
            select(func.coalesce(func.sum(SchoolWebsiteAsset.size), 0), func.count(SchoolWebsiteAsset.id))
            .where(SchoolWebsiteAsset.organization_id == organization_id)
        ).one()
        if total + len(raw) > MEDIA_STORAGE_LIMIT or count >= MEDIA_ASSET_LIMIT:
            db.session.commit()
            return jsonify(error="Хранилище сайта заполнено. Уберите ненужное медиа или добавьте ссылку."), 409
        asset = SchoolWebsiteAsset(id=secrets.token_hex(16), organization_id=organization_id, kind=kind,
                                   size=len(raw), mime=mime, data=raw)
        db.session.add(asset)
        url = stored_path(asset, g.organization.slug)
        record(organization_id, "school_website.media_upload")
        db.session.commit()
        return jsonify(kind=kind, url=url), 201

    @app.get("/website/school/<slug>/media/<asset_id>.<extension>")
    def school_media_file(slug, asset_id, extension):
        if not ASSET_PATH.fullmatch(request.path):
            abort(404)
        org = db.session.scalar(select(Organization).where(Organization.slug == slug))
        if not org:
            abort(404)
        site = db.session.get(SchoolWebsite, org.id)
        if not site or asset_id not in referenced_assets(site.published, org):
            membership = db.session.get(Membership, (current_user.id, org.id)) if current_user.is_authenticated else None
            if membership is None or membership.role not in {"owner", "admin"}:
                abort(404)
        asset = db.session.get(SchoolWebsiteAsset, asset_id)
        if not asset or asset.organization_id != org.id or MEDIA_EXT_BY_TYPE[asset.mime] != extension:
            abort(404)
        mime, data = asset.mime, asset.data
        db.session.rollback()  # Do not retain a DB transaction while serving the file.
        response = send_file(io.BytesIO(data), mimetype=mime, conditional=True,
                             download_name=f"{asset_id}.{extension}", etag=False)
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
        return response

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
            return jsonify(kind=kind, url=media_url(raw_url, kind, g.organization))
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
