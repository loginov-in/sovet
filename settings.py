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
from account import allow_attempt, valid_password_length, MIN_PASSWORD_LENGTH, MAX_PASSWORD_LENGTH
from models import Membership, User, UserAvatar, OrganizationLogo, ORGANIZATION_TYPES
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


def go(org, tab="account"):
    return redirect(url_for("settings_page", organization_id=org, tab=tab), code=303)


def go_org(org):
    return redirect(url_for("organization_settings", organization_id=org), code=303)


def init_settings(app):
    @app.get("/workspace/<int:organization_id>/settings")
    @organization_required
    def settings_page(organization_id):
        tab = request.args.get("tab", "account")
        if tab not in ("account", "security", "appearance", "totp"):
            abort(404)
        from mfa import cipher, factor, recent_pending
        row = factor(current_user.id) if tab == "totp" else None
        return render_template("settings.html", organization=g.organization, role=g.membership.role,
                               mfa_configured=bool(cipher()), mfa_enabled=bool(row and row.enabled),
                               mfa_pending=recent_pending(row) and session.get("mfa_enroll") == current_user.session_version,
                               section="settings", tab=tab,
                               passkey_list=__import__("passkeys").keys(current_user.id) if tab == "security" else [])

    @app.get("/workspace/<int:organization_id>/profile")
    @organization_required
    def profile_page(organization_id):
        return render_template("settings.html", organization=g.organization, role=g.membership.role,
                               section="profile", tab="account")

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

    @app.get("/workspace/<int:organization_id>/organization")
    @organization_required
    def organization_settings(organization_id):
        if g.membership.role not in ("owner", "admin"):
            abort(403)
        return render_template("organization_settings.html", organization=g.organization,
                               role=g.membership.role, section="organization", types=ORGANIZATION_TYPES)

    @app.get("/workspace/<int:organization_id>/logo")
    @organization_required
    def organization_logo(organization_id):
        logo = db.session.get(OrganizationLogo, organization_id)
        if logo is None:
            abort(404)
        response = send_file(io.BytesIO(logo.data), mimetype="image/jpeg", max_age=0)
        response.headers["Cache-Control"] = "private, no-store"
        return response

    @app.post("/workspace/<int:organization_id>/organization/logo")
    @organization_required
    def upload_organization_logo(organization_id):
        if lock_manager(organization_id) != "owner":
            abort(403)
        try:
            upload = request.files.get("logo")
            if not upload:
                raise ValueError("Выберите изображение.")
            data = clean_avatar(upload)
        except ValueError as exc:
            flash(str(exc), "error")
            return go_org(organization_id)
        logo = db.session.get(OrganizationLogo, organization_id)
        if logo is None:
            db.session.add(OrganizationLogo(organization_id=organization_id, data=data))
        else:
            logo.data = data
        from audit import record
        record(organization_id, "organization.logo.update", organization_id)
        db.session.commit()
        flash("Фото организации обновлено.", "success")
        return go_org(organization_id)

    @app.post("/workspace/<int:organization_id>/organization/logo/remove")
    @organization_required
    def remove_organization_logo(organization_id):
        if lock_manager(organization_id) != "owner":
            abort(403)
        logo = db.session.get(OrganizationLogo, organization_id)
        if logo:
            db.session.delete(logo)
            from audit import record
            record(organization_id, "organization.logo.remove", organization_id)
            db.session.commit()
        flash("Фото организации удалено.", "success")
        return go_org(organization_id)

    @app.post("/workspace/<int:organization_id>/settings/organization")
    @organization_required
    def save_organization(organization_id):
        if lock_manager(organization_id) != "owner":
            abort(403)
        name = request.form.get("name", g.organization.name).strip()
        if not 1 <= len(name) <= 200 or any(ord(c) < 32 for c in name):
            abort(400)
        kind = request.form.get("kind", g.organization.kind)
        if kind not in ORGANIZATION_TYPES:
            abort(400)
        g.organization.name = name
        g.organization.kind = kind
        from audit import record
        record(organization_id, "organization.rename", organization_id)
        db.session.commit()
        flash("Сведения организации сохранены.", "success")
        return go_org(organization_id)

    @app.post("/workspace/<int:organization_id>/settings/sessions")
    @organization_required
    def revoke_sessions(organization_id):
        user = db.session.scalar(select(User).where(User.id == current_user.id).with_for_update().execution_options(populate_existing=True))
        user.session_version += 1
        db.session.commit()
        session["session_version"] = user.session_version
        flash("Другие сессии завершены.", "success")
        return go(organization_id, "security")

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
        elif not valid_password_length(new) or new != confirm:
            flash(f"Новый пароль: {MIN_PASSWORD_LENGTH}–{MAX_PASSWORD_LENGTH} символов; подтверждение должно совпадать.", "error")
        else:
            user.password_hash = generate_password_hash(new)
            user.session_version += 1
            db.session.commit()
            session["session_version"] = user.session_version
            flash("Пароль изменён.", "success")
        return go(organization_id, "security")

    @app.errorhandler(RequestEntityTooLarge)
    def oversized(error):
        return "Файл или запрос слишком большой.", 413
