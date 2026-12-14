import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from flask import abort, current_app, g, redirect, render_template, request, session, url_for
from flask_login import current_user
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app import db
from models import CouncilEvent, CouncilEventRegistration, Membership, User, utcnow
from organizations import organization_required
from permissions import lock_manager

MOSCOW = ZoneInfo("Europe/Moscow")
MANAGERS = ("owner", "admin")


def event_start(event):
    # SQLite returns naive values for timezone-aware columns.
    return event.starts_at.replace(tzinfo=timezone.utc) if event.starts_at.tzinfo is None else event.starts_at


def scoped_event(organization_id, event_id, *, lock=False):
    query = select(CouncilEvent).where(
        CouncilEvent.id == event_id, CouncilEvent.organization_id == organization_id,
    )
    event = db.session.scalar(query.with_for_update() if lock else query)
    if event is None:
        abort(404)
    return event


def event_page(template, **context):
    return render_template(
        template, organization=g.organization, role=g.membership.role,
        section="events", can_manage=g.membership.role in MANAGERS, **context,
    )


def event_redirect(organization_id, event_id):
    return redirect(url_for("event_detail", organization_id=organization_id, event_id=event_id), code=303)


def init_events(app):
    base = "/workspace/<int:organization_id>/events"

    @app.before_request
    def remember_invited_event():
        if request.endpoint == "event_detail" and not current_user.is_authenticated:
            session["event_after_login"] = url_for("event_detail", **request.view_args)

    @app.get(base)
    @organization_required
    def event_list(organization_id):
        events = db.session.scalars(
            select(CouncilEvent).where(CouncilEvent.organization_id == organization_id)
            .order_by(CouncilEvent.starts_at, CouncilEvent.id)
        ).all()
        registered = set(db.session.scalars(select(CouncilEventRegistration.event_id).where(
            CouncilEventRegistration.organization_id == organization_id,
            CouncilEventRegistration.user_id == current_user.id,
        )))
        now = utcnow()
        return event_page(
            "events.html", upcoming=[e for e in events if event_start(e) > now],
            past=[e for e in reversed(events) if event_start(e) <= now],
            registered=registered, event_start=event_start, moscow=MOSCOW,
        )

    @app.route(base + "/new", methods=["GET", "POST"])
    @app.route(base + "/<int:event_id>/edit", methods=["GET", "POST"], endpoint="event_edit")
    @organization_required
    def event_create(organization_id, event_id=None):
        if g.membership.role not in MANAGERS:
            abort(403)
        saving = request.method == "POST"
        if saving:
            lock_manager(organization_id)
        event = None
        values = {}
        if event_id is not None:
            event = scoped_event(organization_id, event_id, lock=saving)
            if event_start(event) <= utcnow():
                return render_template(
                    "error.html", status=409, message="Мероприятие уже началось.",
                ), 409
            values = {
                "title": event.title,
                "description": event.description,
                "starts_at": event_start(event).astimezone(MOSCOW).strftime("%Y-%m-%dT%H:%M"),
            }
        if not saving:
            return event_page("event_form.html", event=event, values=values)

        title = request.form.get("title", "").strip()
        description = request.form.get("description", "").strip()
        raw_start = request.form.get("starts_at", "")
        starts_at = None
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}", raw_start):
            try:
                starts_at = datetime.fromisoformat(raw_start).replace(tzinfo=MOSCOW)
            except ValueError:
                pass
        if not 1 <= len(title) <= 200 or len(description) > 5000 or "\x00" in title + description:
            error = "Укажите название до 200 символов и описание до 5000 символов."
        elif starts_at is None or starts_at <= utcnow():
            error = "Укажите будущую дату и время по Москве."
        else:
            if event is None:
                event = CouncilEvent(organization_id=organization_id)
                db.session.add(event)
            event.title = title
            event.description = description
            event.starts_at = starts_at.astimezone(timezone.utc)
            db.session.flush()
            event_id = event.id
            db.session.commit()
            return event_redirect(organization_id, event_id)
        return event_page("event_form.html", event=event, values=request.form, error=error), 400

    @app.get(base + "/<int:event_id>")
    @organization_required
    def event_detail(organization_id, event_id):
        event = scoped_event(organization_id, event_id)
        registered = db.session.get(CouncilEventRegistration, (event_id, current_user.id)) is not None
        participants = []
        if g.membership.role in MANAGERS:
            participants = db.session.scalars(
                select(User).join(CouncilEventRegistration, CouncilEventRegistration.user_id == User.id)
                .where(CouncilEventRegistration.event_id == event_id)
                .order_by(User.last_name, User.first_name, User.id)
            ).all()
        local_start = event_start(event).astimezone(MOSCOW)
        started = event_start(event) <= utcnow()
        invitation = None
        if g.membership.role in MANAGERS and event.registration_open and not started:
            link = url_for(
                "event_detail", organization_id=organization_id, event_id=event_id,
                _external=True, _scheme="https" if current_app.config["PRODUCTION"] else None,
            )
            invitation = (
                "Приглашение на мероприятие ШУС\n\n"
                "Приглашаем вас принять участие.\n\n"
                f"Мероприятие: {event.title}\n"
                f"Дата: {local_start:%d.%m.%Y}\n"
                f"Время: {local_start:%H:%M} МСК\n\n"
                "Как подтвердить участие\n\n"
                "Откройте ссылку ниже и нажмите «Записаться». "
                "При необходимости войдите в SOVET.\n\n"
                f"{link}"
            )
        return event_page(
            "event_detail.html", event=event, registered=registered, participants=participants,
            local_start=local_start, started=started, invitation=invitation,
        )

    @app.post(base + "/<int:event_id>/registration")
    @organization_required
    def event_registration(organization_id, event_id):
        action = request.form.get("action")
        if action not in ("join", "leave"):
            abort(400)
        event = scoped_event(organization_id, event_id, lock=True)
        existing = db.session.get(CouncilEventRegistration, (event_id, current_user.id))
        if (action == "join") == (existing is not None):
            return event_redirect(organization_id, event_id)
        if event_start(event) <= utcnow() or (action == "join" and not event.registration_open):
            return render_template(
                "error.html", status=409, message="Запись на это мероприятие сейчас недоступна.",
            ), 409
        if existing:
            db.session.delete(existing)
        else:
            db.session.add(CouncilEventRegistration(
                event_id=event_id, user_id=current_user.id, organization_id=organization_id,
            ))
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            if db.session.get(Membership, (current_user.id, organization_id)) is None:
                abort(404)
            if action != "join" or db.session.get(CouncilEventRegistration, (event_id, current_user.id)) is None:
                raise
        return event_redirect(organization_id, event_id)

    @app.post(base + "/<int:event_id>/status")
    @organization_required
    def event_registration_status(organization_id, event_id):
        lock_manager(organization_id)
        event = scoped_event(organization_id, event_id, lock=True)
        status = request.form.get("status")
        if status not in ("open", "closed"):
            abort(400)
        if event_start(event) <= utcnow():
            return render_template(
                "error.html", status=409, message="Мероприятие уже началось.",
            ), 409
        event.registration_open = status == "open"
        db.session.commit()
        return event_redirect(organization_id, event_id)
