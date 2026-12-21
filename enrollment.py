"""Moderated, browser-bound enrollment into the school's council."""
import secrets
from datetime import timedelta, timezone

from flask import abort, current_app, flash, g, make_response, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from werkzeug.security import generate_password_hash

from account import allow_attempt, valid_password_length, MIN_PASSWORD_LENGTH, MAX_PASSWORD_LENGTH
from app import db
from audit import record
from models import (CouncilAssignment, CouncilConfig, CouncilPosition, CouncilUnit,
                    EnrollmentLink, EnrollmentRequest, Membership, Organization, User, utcnow)
from organizations import organization_required
from permissions import digest, lock_manager, manage_page


def available():
    if not current_app.config["ENROLLMENT_LINKS_ENABLED"]:
        abort(404)


def enabled(org_id):
    config = db.session.get(CouncilConfig, org_id)
    return bool(config and config.enabled)


def position_query(org_id):
    return (select(CouncilPosition, CouncilUnit)
            .join(CouncilUnit, (CouncilPosition.unit_id == CouncilUnit.id)
                  & (CouncilPosition.organization_id == CouncilUnit.organization_id))
            .where(CouncilPosition.organization_id == org_id))


def active_link(now):
    return (EnrollmentLink.revoked.is_(False), EnrollmentLink.expires_at > now,
            EnrollmentLink.use_count < EnrollmentLink.max_uses)


def claim_cookie(link_id):
    return f"sovet_enrollment_{link_id}"


def utc(value):
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def link_open(link, now):
    return not link.revoked and utc(link.expires_at) > now and link.use_count < link.max_uses


def private(response):
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


def init_enrollment(app):
    @app.post("/workspace/<int:organization_id>/invitations/link")
    @organization_required
    def create_enrollment_link(organization_id):
        available()
        lock_manager(organization_id)
        if not enabled(organization_id) or not db.session.execute(position_query(organization_id).limit(1)).first():
            flash("Сначала настройте министерства и должности ШУС.", "error")
            return redirect(url_for("members", organization_id=organization_id, tab="invites"), code=303)
        hours, uses = (request.form.get(key, type=int) for key in ("hours", "uses"))
        if hours is None or uses is None or not 1 <= hours <= 168 or not 1 <= uses <= 100:
            abort(400)
        token = secrets.token_urlsafe(24)
        link = EnrollmentLink(organization_id=organization_id, token_hash=digest(token),
                              expires_at=utcnow() + timedelta(hours=hours), max_uses=uses)
        db.session.add(link)
        db.session.flush()
        record(organization_id, "enrollment.link.create", link.id)
        db.session.commit()
        return private(manage_page(organization_id, link_url=url_for("enroll", token=token, _external=True)))

    @app.post("/workspace/<int:organization_id>/invitations/link/<int:link_id>/revoke")
    @organization_required
    def revoke_enrollment_link(organization_id, link_id):
        available()
        lock_manager(organization_id)
        link = db.session.scalar(select(EnrollmentLink).where(
            EnrollmentLink.id == link_id, EnrollmentLink.organization_id == organization_id).with_for_update())
        if link is None:
            abort(404)
        link.revoked = True
        record(organization_id, "enrollment.link.revoke", link.id)
        db.session.commit()
        return redirect(url_for("members", organization_id=organization_id, tab="invites"), code=303)

    @app.post("/workspace/<int:organization_id>/enrollment/review")
    @organization_required
    def review_enrollments(organization_id):
        available()
        lock_manager(organization_id)
        action = request.form.get("action")
        if action not in {"approve", "reject"} or not enabled(organization_id):
            abort(400)
        raw_ids = request.form.getlist("request_ids")
        if not 1 <= len(raw_ids) <= 100 or any(not v.isascii() or not v.isdecimal() or len(v) > 10 or int(v) > 2147483647 for v in raw_ids):
            abort(400)
        ids = {int(v) for v in raw_ids}
        rows = db.session.scalars(select(EnrollmentRequest).where(
            EnrollmentRequest.organization_id == organization_id, EnrollmentRequest.id.in_(ids)
        ).order_by(EnrollmentRequest.id).with_for_update()).all()
        if len(rows) != len(ids):
            abort(404)
        count = 0
        for row in rows:
            if row.status != "pending":
                continue
            row.status = "approved" if action == "approve" else "rejected"
            if action == "approve":
                row.login = "shus-" + secrets.token_hex(10)
                row.activation_deadline = utcnow() + timedelta(days=7)
            else:
                row.first_name = row.last_name = ""
            record(organization_id, "enrollment." + action, row.id)
            count += 1
        db.session.commit()
        flash(f"Обработано заявок: {count}.", "success")
        return redirect(url_for("members", organization_id=organization_id, tab="enrollment"), code=303)

    @app.route("/enroll/<token>", methods=["GET", "POST"])
    def enroll(token):
        available()
        if len(token) != 32:
            abort(404)
        link = db.session.scalar(select(EnrollmentLink).where(EnrollmentLink.token_hash == digest(token)))
        if link is None:
            abort(404)
        cookie = claim_cookie(link.id)
        proof = request.cookies.get(cookie, "")
        digest_proof = digest(proof) if 24 <= len(proof) <= 64 else None
        row = db.session.scalar(select(EnrollmentRequest).where(
            EnrollmentRequest.link_id == link.id, EnrollmentRequest.browser_hash == digest_proof)) if digest_proof else None
        org = db.session.get(Organization, link.organization_id)
        now = utcnow()
        accepting = link_open(link, now) and enabled(org.id)
        error = None
        code = 200
        if request.method == "POST":
            action = request.form.get("action")
            if current_user.is_authenticated:
                abort(403)
            if action == "submit" and row is None:
                if not accepting or not digest_proof:
                    abort(409)
                if not allow_attempt("enrollment-browser", digest_proof, 8) or not allow_attempt(
                        "enrollment-ip", request.remote_addr or "unknown", 120):
                    abort(429)
                first, last = (request.form.get(key, "").strip() for key in ("first_name", "last_name"))
                pos_id = request.form.get("position_id", type=int)
                pos = db.session.execute(position_query(org.id).where(CouncilPosition.id == pos_id)).first()
                if not all(1 <= len(v) <= 80 and all(c.isprintable() for c in v) for v in (first, last)) or not pos:
                    error, code = "Введите имя, фамилию и выберите должность из списка.", 400
                else:
                    incremented = db.session.execute(update(EnrollmentLink).execution_options(synchronize_session=False).where(
                        EnrollmentLink.id == link.id, *active_link(utcnow())).values(
                        use_count=EnrollmentLink.use_count + 1)).rowcount
                    if not incremented:
                        abort(409)
                    db.session.add(EnrollmentRequest(organization_id=org.id, link_id=link.id, position_id=pos_id,
                                                     browser_hash=digest_proof, first_name=first, last_name=last))
                    try:
                        db.session.commit()
                    except IntegrityError:
                        db.session.rollback()
                        abort(409)
                    return redirect(url_for("enroll", token=token), code=303)
            elif action == "activate" and row and row.status == "approved":
                if not allow_attempt("enrollment-activate", digest_proof, 8):
                    abort(429)
                if not enabled(org.id) or utc(row.activation_deadline) <= utcnow():
                    abort(409)
                password = request.form.get("password", "")
                if not valid_password_length(password) or password != request.form.get("confirm"):
                    error, code = f"Пароль должен содержать {MIN_PASSWORD_LENGTH}–{MAX_PASSWORD_LENGTH} символов. Оба поля должны совпадать.", 400
                else:
                    first_name, last_name = row.first_name, row.last_name
                    # Claim the approval exactly once, in the same transaction as account creation.
                    claimed = db.session.execute(update(EnrollmentRequest).execution_options(synchronize_session=False).where(
                        EnrollmentRequest.id == row.id, EnrollmentRequest.status == "approved",
                        EnrollmentRequest.activation_deadline > utcnow()).values(
                        status="activated", first_name="", last_name="")).rowcount
                    if not claimed:
                        abort(409)
                    user = User(email=row.login, first_name=first_name, last_name=last_name,
                                password_hash=generate_password_hash(password))
                    try:
                        db.session.add(user)
                        db.session.flush()
                        db.session.add(Membership(user_id=user.id, organization_id=org.id, role="member"))
                        db.session.flush()
                        db.session.add(CouncilAssignment(position_id=row.position_id, user_id=user.id, organization_id=org.id))
                        db.session.commit()
                    except IntegrityError:
                        db.session.rollback()
                        abort(409)
                    return redirect(url_for("enroll", token=token), code=303)
            else:
                abort(409)
        positions = {}
        if accepting and not row:
            for position, unit in db.session.execute(position_query(org.id).order_by(CouncilUnit.name, CouncilPosition.name)):
                positions.setdefault(unit.name, []).append(position)
        response = private(make_response(render_template("enrollment.html", organization=org, accepting=accepting,
            positions=positions, entry=row, error=error,
            can_activate=bool(row and row.status == "approved" and utc(row.activation_deadline) > now and enabled(org.id))), code))
        if not digest_proof and accepting and not current_user.is_authenticated:
            response.set_cookie(cookie, secrets.token_urlsafe(24), max_age=21 * 86400, httponly=True,
                secure=app.config["SESSION_COOKIE_SECURE"], samesite="Lax", path=url_for("enroll", token=token))
        return response
