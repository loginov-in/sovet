import io
import warnings

from flask import abort, flash, g, redirect, render_template, request, send_file, session, url_for
from flask_login import current_user
from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.security import check_password_hash, generate_password_hash

from app import db
from account import allow_attempt
from models import Membership, User, UserAvatar
from organizations import organization_required
from permissions import lock_manager

MAX_AVATAR = 14 * 1024 * 1024


def clean_avatar(upload):
    data = upload.stream.read(MAX_AVATAR + 1)
    if not data or len(data) > MAX_AVATAR:
        raise ValueError("Размер файла должен быть не более 14 МБ.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as image:
                if image.format not in ("JPEG", "PNG") or getattr(image, "is_animated", False):
                    raise ValueError("Допустимы только статичные PNG и JPEG.")
                if image.width * image.height > 16_000_000:
                    raise ValueError("Слишком большое разрешение изображения.")
                image = ImageOps.fit(ImageOps.exif_transpose(image).convert("RGB"), (256, 256),
                                     method=Image.Resampling.LANCZOS)
                output = io.BytesIO()
                image.save(output, "JPEG", quality=85, optimize=True)
                return output.getvalue()
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ValueError("Не удалось прочитать изображение.") from exc


def go(org):
    return redirect(url_for("organization_section", organization_id=org, section="settings"), code=303)


def init_settings(app):
    @app.get("/workspace/<int:organization_id>/settings")
    @organization_required
    def settings_page(organization_id):
        return render_template("settings.html", organization=g.organization, role=g.membership.role,
                               section="settings")

    @app.get("/workspace/<int:organization_id>/profile")
    @organization_required
    def profile_page(organization_id):
        return render_template("settings.html", organization=g.organization, role=g.membership.role,
                               section="profile")

    @app.post("/workspace/<int:organization_id>/settings/profile")
    @organization_required
    def save_profile(organization_id):
        first, last = (request.form.get(k, "").strip() for k in ("first_name", "last_name"))
        if any(len(v) > 80 or any(ord(c) < 32 for c in v) for v in (first, last)):
            abort(400)
        current_user.first_name, current_user.last_name = first, last
        db.session.commit()
        flash("Профиль сохранён.", "success")
        return go(organization_id)

    @app.post("/workspace/<int:organization_id>/settings/avatar")
    @organization_required
    def upload_avatar(organization_id):
        upload = request.files.get("avatar")
        try:
            if not upload:
                raise ValueError("Выберите изображение.")
            data = clean_avatar(upload)
        except ValueError as exc:
            flash(str(exc), "error")
            return go(organization_id)
        user = db.session.scalar(select(User).where(User.id == current_user.id).with_for_update())
        avatar = db.session.get(UserAvatar, user.id)
        if avatar is None:
            db.session.add(UserAvatar(user_id=user.id, data=data))
        else:
            avatar.data = data
        db.session.commit()
        flash("Фото обновлено.", "success")
        return go(organization_id)

    @app.post("/workspace/<int:organization_id>/settings/avatar/remove")
    @organization_required
    def remove_avatar(organization_id):
        db.session.execute(select(User.id).where(User.id == current_user.id).with_for_update()).scalar_one()
        avatar = db.session.get(UserAvatar, current_user.id)
        if avatar:
            db.session.delete(avatar)
            db.session.commit()
        flash("Фото удалено.", "success")
        return go(organization_id)

    @app.get("/workspace/<int:organization_id>/avatars/<int:user_id>")
    @organization_required
    def avatar_image(organization_id, user_id):
        if db.session.get(Membership, (user_id, organization_id)) is None:
            abort(404)
        avatar = db.session.get(UserAvatar, user_id)
        if avatar is None:
            abort(404)
        response = send_file(io.BytesIO(avatar.data), mimetype="image/jpeg", max_age=0)
        response.headers["Cache-Control"] = "private, no-store"
        return response

    @app.post("/workspace/<int:organization_id>/settings/organization")
    @organization_required
    def save_organization(organization_id):
        if lock_manager(organization_id) != "owner":
            abort(403)
        name = request.form.get("name", "").strip()
        if not 1 <= len(name) <= 200 or any(ord(c) < 32 for c in name):
            abort(400)
        g.organization.name = name
        from audit import record
        record(organization_id, "organization.rename", organization_id)
        db.session.commit()
        flash("Название школы сохранено.", "success")
        return go(organization_id)

    @app.post("/workspace/<int:organization_id>/settings/sessions")
    @organization_required
    def revoke_sessions(organization_id):
        user = db.session.scalar(select(User).where(User.id == current_user.id).with_for_update().execution_options(populate_existing=True))
        user.session_version += 1
        db.session.commit()
        session["session_version"] = user.session_version
        flash("Другие сессии завершены.", "success")
        return go(organization_id)

    @app.post("/workspace/<int:organization_id>/settings/password")
    @organization_required
    def change_password(organization_id):
        if not allow_attempt("password-change", str(current_user.id), 5):
            abort(429)
        user = db.session.scalar(select(User).where(User.id == current_user.id).with_for_update().execution_options(populate_existing=True))
        old = request.form.get("old_password", "")
        new = request.form.get("new_password", "")
        confirm = request.form.get("confirm_password", "")
        if len(old) > 128 or not check_password_hash(user.password_hash, old):
            flash("Неверный текущий пароль.", "error")
        elif not 12 <= len(new) <= 128 or new != confirm:
            flash("Новый пароль: 12–128 символов; подтверждение должно совпадать.", "error")
        else:
            user.password_hash = generate_password_hash(new)
            user.session_version += 1
            db.session.commit()
            session["session_version"] = user.session_version
            flash("Пароль изменён.", "success")
        return go(organization_id)

    @app.errorhandler(RequestEntityTooLarge)
    def oversized(error):
        return "Файл или запрос слишком большой.", 413
