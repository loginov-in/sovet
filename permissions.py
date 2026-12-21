import hashlib
import secrets
from datetime import timedelta

from flask import abort, current_app, g, make_response, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased

from account import allow_attempt
from app import db
from models import (CouncilEventRegistration, Invitation, Membership, Organization,
                    PASSWORD_RESET_REQUEST_TTL, PasswordResetRequest, User, utcnow)
from organizations import organization_required


def digest(code):
    return hashlib.sha256(code.encode()).hexdigest()


def lock_manager(organization_id):
    # Serialize administrative mutations in one organization.
    db.session.execute(select(Organization.id).where(
        Organization.id == organization_id).with_for_update()).scalar_one()
    actor = db.session.scalar(select(Membership).where(
        Membership.organization_id == organization_id,
        Membership.user_id == current_user.id).execution_options(populate_existing=True))
    if actor is None or actor.role not in ("owner", "admin"):
        abort(403)
    return actor.role


def manage_page(organization_id, code=None, link_url=None):
    if g.membership.role not in ("owner", "admin"):
        abort(403)
    members = db.session.execute(select(User, Membership).join(
        Membership, Membership.user_id == User.id).where(
        Membership.organization_id == organization_id).order_by(User.email)).all()
    invites = db.session.scalars(select(Invitation).where(
        Invitation.organization_id == organization_id).order_by(Invitation.id.desc())).all()
    enrollment_enabled = current_app.config["ENROLLMENT_LINKS_ENABLED"]
    tab = "invites" if code or link_url else request.args.get("tab", "members")
    if tab not in ("members", "invites", "recovery") and (tab != "enrollment" or not enrollment_enabled):
        abort(404)
    now = utcnow()
    recovery_requests = []
    if tab == "recovery":
        roles = ("member", "admin", "owner") if g.membership.role == "owner" else ("member",)
        other_membership = aliased(Membership)
        in_another_organization = select(other_membership.user_id).where(
            other_membership.user_id == User.id, other_membership.organization_id != organization_id
        ).exists()
        recovery_requests = db.session.execute(
            select(User, PasswordResetRequest)
            .join(PasswordResetRequest, PasswordResetRequest.user_id == User.id)
            .join(Membership, Membership.user_id == User.id)
            .where(Membership.organization_id == organization_id, Membership.role.in_(roles),
                   ~in_another_organization,
                   PasswordResetRequest.version == User.session_version,
                   PasswordResetRequest.created_at > now - PASSWORD_RESET_REQUEST_TTL)
            .order_by(PasswordResetRequest.created_at.desc(), User.id)
        ).all()
    statuses = {}
    for invite in invites:
        expires = invite.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=now.tzinfo)
        statuses[invite.id] = ("revoked" if invite.revoked_at else
                               "used" if invite.use_count >= invite.max_uses else
                               "expired" if expires <= now else "active")
    enrollment_items, enrollment_links = [], []
    if enrollment_enabled and tab in ("invites", "enrollment"):
        from enrollment import link_open
        from models import CouncilPosition, CouncilUnit, EnrollmentLink, EnrollmentRequest
        if tab == "invites":
            links = db.session.scalars(select(EnrollmentLink).where(
                EnrollmentLink.organization_id == organization_id).order_by(EnrollmentLink.id.desc())).all()
            enrollment_links = [(link, link_open(link, now)) for link in links]
        else:
            enrollment_items = db.session.execute(
                select(EnrollmentRequest, CouncilPosition, CouncilUnit)
                .join(CouncilPosition, (CouncilPosition.id == EnrollmentRequest.position_id)
                      & (CouncilPosition.organization_id == EnrollmentRequest.organization_id))
                .join(CouncilUnit, (CouncilUnit.id == CouncilPosition.unit_id)
                      & (CouncilUnit.organization_id == CouncilPosition.organization_id))
                .where(EnrollmentRequest.organization_id == organization_id, EnrollmentRequest.status == "pending")
                .order_by(EnrollmentRequest.created_at, EnrollmentRequest.id).limit(100)).all()
    response = make_response(render_template("members.html", organization=g.organization,
                             role=g.membership.role, members=members, invites=invites, code=code,
                             team_tab=tab, invite_statuses=statuses, recovery_requests=recovery_requests,
                             enrollment_enabled=enrollment_enabled, enrollment_links=enrollment_links,
                             enrollment_items=enrollment_items, link_url=link_url))
    if tab == "recovery":
        response.headers["Cache-Control"] = "no-store"
    return response


def init_permissions(app):
    @app.route("/join", methods=["GET", "POST"])
    @login_required
    def join_organization():
        error = None
        if request.method == "POST":
            if not allow_attempt("join-user", str(current_user.id), 12) or not allow_attempt(
                    "join-ip", request.remote_addr or "unknown", 60):
                return render_template("join.html", error="Слишком много попыток."), 429
            code = request.form.get("code", "").strip()
            if 1 <= len(code) <= 128:
                # Atomic conditional update prevents oversubscription under concurrent requests.
                invite = db.session.execute(update(Invitation).where(
                    Invitation.code_hash == digest(code),
                    Invitation.revoked_at.is_(None),
                    Invitation.expires_at > utcnow(),
                    Invitation.use_count < Invitation.max_uses,
                ).values(use_count=Invitation.use_count + 1).returning(
                    Invitation.organization_id, Invitation.role)).first()
                if invite:
                    org_id, role = invite
                    if db.session.get(Membership, (current_user.id, org_id)) is not None:
                        db.session.rollback()
                        return redirect(url_for("organization_home", organization_id=org_id))
                    db.session.add(Membership(user_id=current_user.id, organization_id=org_id, role=role))
                    try:
                        db.session.commit()
                    except IntegrityError:
                        db.session.rollback()
                    else:
                        session["organization_id"] = org_id
                        return redirect(url_for("organization_home", organization_id=org_id))
                else:
                    db.session.rollback()
            error = "Код недействителен или больше не доступен."
        return render_template("join.html", error=error)

    @app.get("/workspace/<int:organization_id>/members")
    @organization_required
    def members(organization_id):
        return manage_page(organization_id)

    @app.post("/workspace/<int:organization_id>/invitations")
    @organization_required
    def create_invitation(organization_id):
        actor = lock_manager(organization_id)
        role = request.form.get("role", "member")
        if role not in ("admin", "member") or (role == "admin" and actor != "owner"):
            abort(403)
        hours = request.form.get("hours", type=int)
        uses = request.form.get("uses", type=int)
        if hours is None or uses is None or not 1 <= hours <= 168 or not 1 <= uses <= 100:
            abort(400)
        code = secrets.token_urlsafe(18)
        invite = Invitation(organization_id=organization_id, code_hash=digest(code),
                                  role=role, expires_at=utcnow() + timedelta(hours=hours), max_uses=uses)
        db.session.add(invite)
        db.session.flush()
        from audit import record
        record(organization_id, "invitation.create", invite.id)
        db.session.commit()
        return manage_page(organization_id, code=code)

    @app.post("/workspace/<int:organization_id>/invitations/<int:invite_id>/revoke")
    @organization_required
    def revoke_invitation(organization_id, invite_id):
        actor = lock_manager(organization_id)
        invite = db.session.scalar(select(Invitation).where(
            Invitation.id == invite_id, Invitation.organization_id == organization_id).with_for_update())
        if invite is None:
            abort(404)
        if actor != "owner" and invite.role == "admin":
            abort(403)
        invite.revoked_at = utcnow()
        from audit import record
        record(organization_id, "invitation.revoke", invite.id)
        db.session.commit()
        return redirect(url_for("members", organization_id=organization_id, tab="invites"))

    @app.post("/workspace/<int:organization_id>/members/<int:user_id>/role")
    @organization_required
    def change_role(organization_id, user_id):
        if lock_manager(organization_id) != "owner":
            abort(403)
        target = db.session.get(Membership, (user_id, organization_id))
        if target is None:
            abort(404)
        role = request.form.get("role")
        if target.role == "owner" or role not in ("admin", "member"):
            abort(403)
        target.role = role
        from audit import record
        record(organization_id, "member.role." + role, user_id)
        db.session.commit()
        return redirect(url_for("members", organization_id=organization_id))

    @app.post("/workspace/<int:organization_id>/members/<int:user_id>/remove")
    @organization_required
    def remove_member(organization_id, user_id):
        actor = lock_manager(organization_id)
        target = db.session.get(Membership, (user_id, organization_id))
        if target is None:
            abort(404)
        if target.role == "owner" or (actor == "admin" and target.role != "member"):
            abort(403)
        from audit import record
        record(organization_id, "member.remove", user_id)
        db.session.execute(delete(CouncilEventRegistration).where(
            CouncilEventRegistration.organization_id == organization_id,
            CouncilEventRegistration.user_id == user_id,
        ))
        db.session.delete(target)
        db.session.commit()
        return redirect(url_for("members", organization_id=organization_id))
