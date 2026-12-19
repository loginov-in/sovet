import re
import secrets
from io import BytesIO
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from flask import abort, current_app, g, make_response, redirect, render_template, request, send_file, session, url_for
from flask_login import current_user
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from account import allow_attempt
from app import db
from models import CouncilEvent, CouncilEventGuest, CouncilEventRegistration, Membership, User, utcnow
from xlsxwriter import Workbook
from organizations import organization_required
from permissions import lock_manager

MOSCOW = ZoneInfo("Europe/Moscow")
MANAGERS = ("owner", "admin")
MONTHS = (
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
)


def utc_datetime(value):
    # SQLite returns naive values for timezone-aware columns.
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def event_start(event):
    return utc_datetime(event.starts_at)


def registration_available(event, now):
    return (
        event.registration_open and now < event_start(event)
        and (event.registration_until is None or now < utc_datetime(event.registration_until))
    )


def parse_local(raw):
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}", raw):
        try:
            return datetime.fromisoformat(raw).replace(tzinfo=MOSCOW).astimezone(timezone.utc)
        except (ValueError, OverflowError):
            pass
    return None


def members_registered(event):
    return db.session.scalars(
        select(User).join(CouncilEventRegistration, CouncilEventRegistration.user_id == User.id)
        .where(CouncilEventRegistration.event_id == event.id,
               CouncilEventRegistration.organization_id == event.organization_id)
        .order_by(User.last_name, User.first_name, User.id)
    ).all()


def guest_rows(event):
    return select(CouncilEventGuest).where(
        CouncilEventGuest.event_id == event.id, CouncilEventGuest.organization_id == event.organization_id,
    )


def local_deadline(event):
    return utc_datetime(event.registration_until).astimezone(MOSCOW) if event.registration_until else None


def invitation_copy(event, start, deadline, link, accepting):
    date = f"{start.day} {MONTHS[start.month - 1]} {start.year}"
    opening = f"Привет! {date} в {start:%H:%M} МСК состоится «{event.title}»."
    if not accepting:
        next_step = "Запись закрыта. Подробности встречи по ссылке."
    else:
        if deadline is None:
            cutoff = "Запись открыта до начала мероприятия."
        elif deadline.date() == start.date():
            cutoff = f"Запись до {deadline:%H:%M} МСК в день мероприятия."
        else:
            cutoff = f"Запись до {deadline.day} {MONTHS[deadline.month - 1]} {deadline.year}, {deadline:%H:%M} МСК."
        if event.guest_link:
            how = ("Откройте ссылку и запишитесь. Если нет аккаунта SOVET, оставьте заявку. "
                   "Ответ организатора появится на той же странице в этом браузере.")
        else:
            how = "Откройте ссылку, войдите в SOVET и нажмите «Записаться»."
        next_step = f"{cutoff} {how}"
    return f"{opening}\n\n{next_step}\n\n{link}"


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


class RegistrationClosed(Exception):
    pass


def change_event_registration(organization_id, event_id, user_id, join):
    event = scoped_event(organization_id, event_id, lock=True)
    if db.session.get(Membership, (user_id, organization_id), populate_existing=True) is None:
        abort(404)
    existing = db.session.get(CouncilEventRegistration, (event_id, user_id))
    if join == (existing is not None):
        return event
    now = utcnow()
    if event_start(event) <= now or (join and not registration_available(event, now)):
        raise RegistrationClosed()
    if existing is not None:
        db.session.delete(existing)
    else:
        db.session.add(CouncilEventRegistration(
            event_id=event_id, user_id=user_id, organization_id=organization_id,
        ))
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        if db.session.get(Membership, (user_id, organization_id)) is None:
            abort(404)
        if not join or db.session.get(CouncilEventRegistration, (event_id, user_id)) is None:
            raise
    return event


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
                "registration_until": local_deadline(event).strftime("%Y-%m-%dT%H:%M") if event.registration_until else "",
                "guest_enabled": "1" if event.guest_link else "",
            }
        if not saving:
            return event_page("event_form.html", event=event, values=values)

        title = request.form.get("title", "").strip()
        description = request.form.get("description", "").strip()
        starts_at = parse_local(request.form.get("starts_at", ""))
        raw_until = request.form.get("registration_until", "")
        registration_until = parse_local(raw_until)
        guest_enabled = request.form.get("guest_enabled") == "1"
        if not 1 <= len(title) <= 200 or len(description) > 5000 or "\x00" in title + description:
            error = "Укажите название до 200 символов и описание до 5000 символов."
        elif starts_at is None or starts_at <= utcnow():
            error = "Укажите будущую дату и время по Москве."
        elif raw_until and (registration_until is None or registration_until > starts_at):
            error = "Укажите срок записи не позже начала мероприятия."
        else:
            if event is None:
                event = CouncilEvent(organization_id=organization_id)
                db.session.add(event)
            event.title = title
            event.description = description
            event.starts_at = starts_at
            event.registration_until = registration_until
            if guest_enabled and not event.guest_link:
                event.guest_link = secrets.token_urlsafe(24)
            elif not guest_enabled:
                event.guest_link = None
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
        can_manage = g.membership.role in MANAGERS
        participants = members_registered(event) if can_manage else []
        guests = db.session.scalars(guest_rows(event).order_by(CouncilEventGuest.id)).all() if can_manage else []
        confirmed_guests = [guest for guest in guests if guest.status == "confirmed"]
        local_start = event_start(event).astimezone(MOSCOW)
        now = utcnow()
        started = event_start(event) <= now
        accepting = registration_available(event, now)
        invitation = None
        if can_manage and (accepting or event.guest_link):
            if event.guest_link:
                destination, parameters = "event_guest_detail", {"link": event.guest_link}
            else:
                destination, parameters = "event_detail", {"organization_id": organization_id, "event_id": event_id}
            link = url_for(
                destination, **parameters, _external=True, _scheme="https" if current_app.config["PRODUCTION"] else None,
            )
            invitation = invitation_copy(event, local_start, local_deadline(event), link, accepting)
        return event_page(
            "event_detail.html", event=event, registered=registered, participants=participants,
            local_start=local_start, started=started, invitation=invitation, accepting=accepting,
            deadline=local_deadline(event), guests=guests, confirmed_count=len(participants) + len(confirmed_guests),
        )

    @app.post(base + "/<int:event_id>/registration")
    @organization_required
    def event_registration(organization_id, event_id):
        action = request.form.get("action")
        if action not in ("join", "leave"):
            abort(400)
        try:
            change_event_registration(organization_id, event_id, current_user.id, action == "join")
        except RegistrationClosed:
            return render_template(
                "error.html", status=409, message="Запись на это мероприятие сейчас недоступна.",
            ), 409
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

    @app.route("/events/guest/<link>", methods=["GET", "POST"])
    def event_guest_detail(link):
        if not re.fullmatch(r"[A-Za-z0-9_-]{32}", link):
            abort(404)
        lookup = select(CouncilEvent).where(CouncilEvent.guest_link == link)
        event = db.session.scalar(lookup)
        if event is None:
            abort(404)
        if current_user.is_authenticated and db.session.get(Membership, (current_user.id, event.organization_id)):
            return event_redirect(event.organization_id, event.id)
        browser_key = session.get("event_guest_browser")
        if not browser_key and request.method == "GET":
            browser_key = session["event_guest_browser"] = secrets.token_urlsafe(24)
        action_url = url_for("event_guest_detail", link=link)

        def page(*, status=None, error=None, code=200):
            response = make_response(render_template(
                "event_guest.html", event=event, local_start=event_start(event).astimezone(MOSCOW),
                deadline=local_deadline(event), accepting=registration_available(event, utcnow()),
                status=status, error=error,
            ), code)
            response.headers["Cache-Control"] = "no-store"
            response.headers["Referrer-Policy"] = "same-origin"
            response.headers["X-Robots-Tag"] = "noindex, nofollow"
            return response

        def guest_for_browser():
            return db.session.scalar(guest_rows(event).where(CouncilEventGuest.browser_key == browser_key))

        if request.method == "GET":
            guest = guest_for_browser()
            return page(status=guest.status if guest else None)
        if not browser_key:
            return redirect(action_url, code=303)
        if not registration_available(event, utcnow()):
            return page(error="Запись уже закрыта.", code=409)
        name = " ".join(request.form.get("name", "").split())
        if not (3 <= len(name) <= 100 and " " in name
                and all(part[0].isalpha() and all(char.isalpha() or char in "-’'‑" for char in part)
                        for part in name.split())):
            return page(error="Укажите имя и фамилию без контактов и комментариев.", code=400)
        if not allow_attempt("event_guest", request.remote_addr or "unknown", 120):
            return page(error="Слишком много попыток. Попробуйте позже.", code=429)
        # Re-read after the rate limiter commits; serialize checking the deadline and creating a row.
        event = db.session.scalar(lookup.with_for_update().execution_options(populate_existing=True))
        if event is None:
            abort(404)
        if guest_for_browser() is not None:
            return redirect(action_url, code=303)
        if not registration_available(event, utcnow()):
            return page(error="Запись уже закрыта.", code=409)
        queued = db.session.scalar(select(func.count()).select_from(CouncilEventGuest).where(
            CouncilEventGuest.event_id == event.id, CouncilEventGuest.status != "declined",
        ))
        if queued >= 300:
            return page(error="Набор заполнен. Обратитесь к организатору.", code=409)
        db.session.add(CouncilEventGuest(
            event_id=event.id, organization_id=event.organization_id, browser_key=browser_key, name=name,
        ))
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            if guest_for_browser() is None:
                raise
        return redirect(action_url, code=303)

    @app.post(base + "/<int:event_id>/guests/<int:guest_id>")
    @organization_required
    def event_guest_decision(organization_id, event_id, guest_id):
        lock_manager(organization_id)
        event = scoped_event(organization_id, event_id, lock=True)
        status = request.form.get("status")
        if status not in ("confirmed", "declined"):
            abort(400)
        guest = db.session.scalar(guest_rows(event).where(CouncilEventGuest.id == guest_id))
        if guest is None:
            abort(404)
        guest.status = status
        db.session.commit()
        return event_redirect(organization_id, event_id)

    @app.get(base + "/<int:event_id>/participants.xlsx")
    @organization_required
    def event_export(organization_id, event_id):
        if g.membership.role not in MANAGERS:
            abort(403)
        event = scoped_event(organization_id, event_id)
        names = [" ".join(filter(None, (person.first_name, person.last_name))) or "Имя не указано"
                 for person in members_registered(event)]
        names.extend(db.session.scalars(
            guest_rows(event).with_only_columns(CouncilEventGuest.name)
            .where(CouncilEventGuest.status == "confirmed").order_by(CouncilEventGuest.name),
        ))
        output = BytesIO()
        with Workbook(output, {"in_memory": True}) as workbook:
            sheet = workbook.add_worksheet("Записались")
            sheet.set_column("A:A", 32)
            sheet.set_column("B:B", 48)
            sheet.freeze_panes(1, 0)
            header = workbook.add_format({"bold": True})
            sheet.write_string(0, 0, "Имя и фамилия", header)
            sheet.write_string(0, 1, "Мероприятие", header)
            for row, name in enumerate(names, 1):
                sheet.write_string(row, 0, name)
                sheet.write_string(row, 1, event.title)
        output.seek(0)
        response = send_file(
            output, as_attachment=True, download_name=f"event-{event.id}-participants.xlsx",
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response.headers["Cache-Control"] = "no-store"
        return response
