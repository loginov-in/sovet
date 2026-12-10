from flask import abort, g, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import func, select, update

from app import db
from models import Approval, ApprovalHistory, Membership, Notification, Organization, User, utcnow
from organizations import organization_required
from permissions import lock_manager

STATUSES = {"pending": "На рассмотрении", "approved": "Согласовано",
            "revision": "На доработке", "rejected": "Отклонено"}
KINDS = {"event": "Мероприятие", "initiative": "Инициатива"}


def notify(org, users, title, kind, object_id):
    # Caller commits notification and source change together.
    recipients = db.session.scalars(select(Membership.user_id).where(
        Membership.organization_id == org, Membership.user_id.in_(set(users)))).all()
    db.session.add_all([Notification(organization_id=org, user_id=uid, title=title[:200],
                                    kind=kind, object_id=object_id) for uid in recipients])


def notify_managers(approval):
    ids = db.session.scalars(select(Membership.user_id).where(
        Membership.organization_id == approval.organization_id,
        Membership.role.in_(("owner", "admin")),
        Membership.user_id != approval.author_id)).all()
    notify(approval.organization_id, ids, "На согласование: " + approval.title, "approval", approval.id)


def personal_notifications(org):
    return select(Notification).where(Notification.organization_id == org,
                                      Notification.user_id == current_user.id)


def unread_count(org):
    return db.session.scalar(select(func.count()).select_from(Notification).where(
        Notification.organization_id == org, Notification.user_id == current_user.id,
        Notification.read_at.is_(None)))


def visible_approvals(org):
    query = select(Approval).where(Approval.organization_id == org)
    if g.membership.role not in ("owner", "admin"):
        query = query.where(Approval.author_id == current_user.id)
    return query


def approval_or_404(org, ident, lock=False):
    query = visible_approvals(org).where(Approval.id == ident)
    obj = db.session.scalar(query.with_for_update() if lock else query)
    if obj is None:
        abort(404)
    return obj


def fields():
    title = request.form.get("title", "").strip()
    description = request.form.get("description", "").strip()
    kind = request.form.get("kind", "")
    if not 1 <= len(title) <= 200 or not 1 <= len(description) <= 5000 or kind not in KINDS:
        abort(400)
    return title, description, kind


def render_page(template, **kwargs):
    return render_template(template, organization=g.organization, role=g.membership.role,
                           section="inbox", statuses=STATUSES, kinds=KINDS, **kwargs)


def lock_member(org):
    db.session.execute(select(Organization.id).where(Organization.id == org).with_for_update()).scalar_one()
    member = db.session.scalar(select(Membership).where(Membership.organization_id == org,
        Membership.user_id == current_user.id).execution_options(populate_existing=True))
    if member is None:
        abort(404)


def history(approval, comment):
    db.session.add(ApprovalHistory(approval_id=approval.id, organization_id=approval.organization_id,
        actor_id=current_user.id, status=approval.status, comment=comment))


def init_inbox(app):
    @app.context_processor
    def inbox_context():
        return {"inbox_unread": unread_count(g.organization.id) if getattr(g, "organization", None) is not None and current_user.is_authenticated else 0}

    @app.get("/workspace/<int:organization_id>/inbox")
    @organization_required
    def inbox(organization_id):
        tab = request.args.get("tab", "all")
        page = max(1, min(request.args.get("page", 1, type=int), 10000))
        query = personal_notifications(organization_id)
        if tab == "unread":
            query = query.where(Notification.read_at.is_(None))
        notifications = db.session.scalars(query.order_by(Notification.id.desc()).offset((page-1)*50).limit(51)).all()
        approvals = db.session.scalars(visible_approvals(organization_id).order_by(Approval.id.desc()).offset((page-1)*50).limit(51)).all()
        return render_page("inbox.html", notifications=notifications[:50], approvals=approvals[:50],
                           tab=tab, page=page, has_next=len(notifications)>50 or len(approvals)>50)

    @app.post("/workspace/<int:organization_id>/inbox/read")
    @organization_required
    def read_all(organization_id):
        db.session.execute(update(Notification).where(Notification.organization_id == organization_id,
            Notification.user_id == current_user.id, Notification.read_at.is_(None)).values(read_at=utcnow()))
        db.session.commit()
        return redirect(url_for("inbox", organization_id=organization_id), code=303)

    @app.post("/workspace/<int:organization_id>/inbox/<int:notification_id>/open")
    @organization_required
    def open_notification(organization_id, notification_id):
        item = db.session.scalar(personal_notifications(organization_id).where(Notification.id == notification_id))
        if item is None:
            abort(404)
        item.read_at = item.read_at or utcnow()
        db.session.commit()
        if item.kind == "task":
            return redirect(url_for("task_detail", organization_id=organization_id, task_id=item.object_id), code=303)
        return redirect(url_for("approval_detail", organization_id=organization_id, approval_id=item.object_id), code=303)

    @app.route("/workspace/<int:organization_id>/approvals/new", methods=["GET", "POST"])
    @organization_required
    def approval_new(organization_id):
        if request.method == "GET":
            return render_page("approval_form.html", approval=None)
        lock_member(organization_id)
        title, description, kind = fields()
        obj = Approval(organization_id=organization_id, author_id=current_user.id,
                       title=title, description=description, kind=kind, status="pending")
        db.session.add(obj)
        db.session.flush()
        history(obj, "Заявка отправлена на рассмотрение.")
        notify_managers(obj)
        db.session.commit()
        return redirect(url_for("approval_detail", organization_id=organization_id, approval_id=obj.id), code=303)

    @app.get("/workspace/<int:organization_id>/approvals/<int:approval_id>")
    @organization_required
    def approval_detail(organization_id, approval_id):
        obj = approval_or_404(organization_id, approval_id)
        entries = db.session.execute(select(ApprovalHistory, User).join(
            User, User.id == ApprovalHistory.actor_id).where(
            ApprovalHistory.approval_id == obj.id, ApprovalHistory.organization_id == organization_id)
            .order_by(ApprovalHistory.id.desc())).all()
        return render_page("approval_detail.html", approval=obj, entries=entries)

    @app.post("/workspace/<int:organization_id>/approvals/<int:approval_id>/decision")
    @organization_required
    def approval_decision(organization_id, approval_id):
        lock_manager(organization_id)
        obj = approval_or_404(organization_id, approval_id, True)
        if obj.author_id == current_user.id:
            abort(403)
        if obj.status != "pending":
            abort(409)
        status = request.form.get("status", "")
        comment = request.form.get("comment", "").strip()
        if status not in ("approved", "revision", "rejected") or len(comment)>2000 or (status != "approved" and not comment):
            abort(400)
        obj.status = status
        history(obj, comment)
        notify(organization_id, [obj.author_id], STATUSES[status] + ": " + obj.title, "approval", obj.id)
        db.session.commit()
        return redirect(url_for("approval_detail", organization_id=organization_id, approval_id=obj.id), code=303)

    @app.route("/workspace/<int:organization_id>/approvals/<int:approval_id>/revise", methods=["GET", "POST"])
    @organization_required
    def approval_revise(organization_id, approval_id):
        if request.method == "POST":
            lock_member(organization_id)
        obj = approval_or_404(organization_id, approval_id, request.method == "POST")
        if obj.author_id != current_user.id:
            abort(403)
        if obj.status != "revision":
            abort(409)
        if request.method == "GET":
            return render_page("approval_form.html", approval=obj)
        obj.title, obj.description, obj.kind = fields()
        obj.status = "pending"
        history(obj, "Заявка обновлена и отправлена повторно.")
        notify_managers(obj)
        db.session.commit()
        return redirect(url_for("approval_detail", organization_id=organization_id, approval_id=obj.id), code=303)
