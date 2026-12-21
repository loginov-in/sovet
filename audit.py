from datetime import timedelta
import click
from flask import abort, g, render_template, request
from flask_login import current_user
from sqlalchemy import delete, or_, select
from app import db
from models import AccountToken, AuditEvent, LoginAttempt, Notification, PasswordResetRequest, PASSWORD_RESET_REQUEST_TTL, EnrollmentLink, utcnow
from organizations import organization_required

def record(org, action, target=None):
    db.session.add(AuditEvent(organization_id=org, actor_id=current_user.id, action=action, target_id=target))

def init_audit(app):
    @app.get("/workspace/<int:organization_id>/audit")
    @organization_required
    def audit_page(organization_id):
        if g.membership.role != "owner":
            abort(403)
        page = max(1, min(10000, request.args.get("page", 1, type=int)))
        events = db.session.scalars(select(AuditEvent).where(AuditEvent.organization_id == organization_id)
            .order_by(AuditEvent.id.desc()).offset((page-1)*50).limit(51)).all()
        return render_template("audit.html", organization=g.organization, role=g.membership.role,
                               section="members", events=events[:50], page=page, has_next=len(events)>50)

    @app.cli.command("purge-expired")
    @click.option("--apply", is_flag=True)
    def purge_expired(apply):
        now = utcnow()
        filters = [(AccountToken, AccountToken.expires_at < now),
                   (EnrollmentLink, EnrollmentLink.expires_at < now-timedelta(days=21)),
                   (PasswordResetRequest, PasswordResetRequest.created_at <= now - PASSWORD_RESET_REQUEST_TTL),
                   (AuditEvent, AuditEvent.created_at < now-timedelta(days=365)),
                   (Notification, Notification.read_at < now-timedelta(days=90)),
                   (LoginAttempt, LoginAttempt.window < int(now.timestamp())//900-1)]
        for model, condition in filters:
            count = db.session.query(model).filter(condition).count()
            click.echo(f"{model.__tablename__}: {count}")
            if apply:
                db.session.execute(delete(model).where(condition))
        if apply:
            db.session.commit()
