"""JSON endpoints for an authenticated member's own Android data."""
import re

from flask import Blueprint, abort, g, jsonify, request
from sqlalchemy import select
from werkzeug.exceptions import HTTPException

from account import csrf
from app import db
from events import (
    RegistrationClosed, change_event_registration, registration_available, scoped_event, utc_datetime,
)
from mobile_auth import load_mobile_token, mobile_ready
from models import CouncilEvent, CouncilEventRegistration, Membership, Organization, Task, TaskAssignee, utcnow
from tasks import STATUSES, assigned_ids, lookup_task

mobile = Blueprint("mobile_api", __name__, url_prefix="/api/v1/mobile")


@mobile.before_request
def authenticate():
    if not mobile_ready() or not request.is_secure:
        abort(404)
    invalid_id = any(not 1 <= value <= 2147483647 for value in (request.view_args or {}).values())
    if invalid_id:
        abort(404)
    return load_mobile_token()


@mobile.errorhandler(HTTPException)
def http_error(error):
    errors = {
        400: "invalid_request", 404: "not_found", 405: "method_not_allowed",
        413: "request_too_large", 415: "unsupported_media_type",
    }
    return jsonify(error=errors.get(error.code, "request_failed")), error.code


def member(organization_id):
    return db.session.get(Membership, (g.mobile_user.id, organization_id), populate_existing=True) or abort(404)


def page_args():
    values = []
    for key, default, cap in (("page", "1", 10000), ("limit", "20", 50)):
        raw = request.args.get(key, default)
        if not re.fullmatch(r"[0-9]{1,5}", raw) or not 1 <= int(raw) <= cap:
            abort(400)
        values.append(int(raw))
    return values


def page_of(query):
    page, limit = page_args()
    return db.session.execute(query.offset((page - 1) * limit).limit(limit + 1)).all(), page, limit


def payload(key, allowed):
    if not request.is_json:
        abort(415)
    body = request.get_json()
    if not isinstance(body, dict) or set(body) != {key} or body[key] not in allowed:
        abort(400)
    return body[key]


def event_json(event, registered, now):
    return dict(id=event.id, title=event.title, description=event.description,
                starts_at=utc_datetime(event.starts_at).isoformat(),
                registration_until=utc_datetime(event.registration_until).isoformat() if event.registration_until else None,
                registration_open=registration_available(event, now), registered=bool(registered),
                can_cancel=bool(registered) and now < utc_datetime(event.starts_at))


def task_json(task):
    return dict(id=task.id, title=task.title, description=task.description,
                status=task.status, priority=task.priority, due_date=task.due_date.isoformat() if task.due_date else None)


@mobile.get("/me")
def profile():
    user = g.mobile_user
    items, page, limit = page_of(
        select(Organization, Membership.role).join(Membership, Membership.organization_id == Organization.id)
        .where(Membership.user_id == user.id).order_by(Organization.name, Organization.id)
    )
    return jsonify(user=dict(id=user.id, name=" ".join(filter(None, (user.first_name, user.last_name))) or "Участник"),
                   organizations=[dict(id=o.id, name=o.name, role=role) for o, role in items[:limit]],
                   next_page=page + 1 if len(items) > limit else None)


@mobile.delete("/session")
def logout():
    db.session.delete(g.mobile_token)
    db.session.commit()
    return "", 204


@mobile.get("/organizations/<int:organization_id>/events")
def events(organization_id):
    member(organization_id)
    now = utcnow()
    mode = request.args.get("filter", "upcoming")
    registered = select(CouncilEventRegistration.event_id).where(
        CouncilEventRegistration.event_id == CouncilEvent.id,
        CouncilEventRegistration.organization_id == organization_id,
        CouncilEventRegistration.user_id == g.mobile_user.id,
    ).exists()
    query = select(CouncilEvent, registered).where(CouncilEvent.organization_id == organization_id)
    if mode == "upcoming":
        query = query.where(CouncilEvent.starts_at > now).order_by(CouncilEvent.starts_at, CouncilEvent.id)
    elif mode == "mine":
        query = query.where(registered).order_by(CouncilEvent.starts_at.desc(), CouncilEvent.id.desc())
    else:
        abort(400)
    rows, page, limit = page_of(query)
    return jsonify(items=[event_json(event, own, now) for event, own in rows[:limit]],
                   next_page=page + 1 if len(rows) > limit else None)


@mobile.get("/organizations/<int:organization_id>/events/<int:event_id>")
def event_detail(organization_id, event_id):
    member(organization_id)
    event = scoped_event(organization_id, event_id)
    registration = db.session.get(CouncilEventRegistration, (event.id, g.mobile_user.id))
    return jsonify(event_json(event, registration is not None, utcnow()))


@mobile.put("/organizations/<int:organization_id>/events/<int:event_id>/registration")
def event_registration(organization_id, event_id):
    member(organization_id)
    value = payload("registered", (True, False))
    if type(value) is not bool:
        abort(400)
    try:
        event = change_event_registration(organization_id, event_id, g.mobile_user.id, value)
    except RegistrationClosed:
        return jsonify(error="registration_closed"), 409
    return jsonify(event_json(event, value, utcnow()))


@mobile.get("/organizations/<int:organization_id>/tasks")
def tasks(organization_id):
    member(organization_id)
    mode = request.args.get("filter", "open")
    query = select(Task).where(Task.organization_id == organization_id,
                              Task.id.in_(assigned_ids(organization_id, g.mobile_user.id)))
    if mode == "open":
        query = query.where(Task.status != "done")
    elif mode == "done":
        query = query.where(Task.status == "done")
    else:
        abort(400)
    rows, page, limit = page_of(query.order_by(Task.due_date.asc().nulls_last(), Task.id))
    return jsonify(items=[task_json(row[0]) for row in rows[:limit]],
                   next_page=page + 1 if len(rows) > limit else None)


def own_task(organization_id, task_id, *, lock=False):
    task = lookup_task(organization_id, task_id, lock)
    if db.session.scalar(assigned_ids(organization_id, g.mobile_user.id).where(TaskAssignee.task_id == task_id)) is None:
        # Membership alone does not grant access to another person's task in the app.
        abort(404)
    return task


@mobile.get("/organizations/<int:organization_id>/tasks/<int:task_id>")
def task_detail(organization_id, task_id):
    member(organization_id)
    return jsonify(task_json(own_task(organization_id, task_id)))


@mobile.put("/organizations/<int:organization_id>/tasks/<int:task_id>/status")
def task_status(organization_id, task_id):
    member(organization_id)
    status = payload("status", tuple(STATUSES))
    if db.session.scalar(select(Organization.id).where(
        Organization.id == organization_id,
    ).with_for_update()) is None:
        abort(404)
    member(organization_id)
    task = own_task(organization_id, task_id, lock=True)
    task.status = status
    db.session.commit()
    return jsonify(task_json(task))


def init_mobile_api(app):
    # The API ignores browser cookies and requires Authorization: Bearer on every route.
    csrf.exempt(mobile)
    app.register_blueprint(mobile)
