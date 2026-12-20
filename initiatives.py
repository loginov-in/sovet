from datetime import timezone
from zoneinfo import ZoneInfo

from flask import abort, current_app, g, jsonify, redirect, render_template, request, session, url_for
from flask_login import current_user
from sqlalchemy import func, select, update

from account import allow_attempt
from app import db
from audit import record
from models import Organization, PublicIdea, PublicIdeaComment, Task, User
from organizations import organization_required
from permissions import lock_manager

MOSCOW = ZoneInfo("Europe/Moscow")
IDEA_STATUSES = {"pending": "На рассмотрении", "accepted": "Принята", "rejected": "Отклонена"}


def idea_date(idea):
    created_at = idea.created_at
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    return created_at.astimezone(MOSCOW)


def find_idea(organization_id, idea_id):
    idea = db.session.scalar(select(PublicIdea).where(
        PublicIdea.id == idea_id, PublicIdea.organization_id == organization_id,
    ))
    if idea is None:
        abort(404)
    return idea


def idea_page(template, **context):
    return render_template(template, organization=g.organization, role=g.membership.role,
                           section="initiatives", idea_statuses=IDEA_STATUSES, **context)


def valid_text(value, limit):
    return 0 < len(value) <= limit and "\x00" not in value


def init_initiatives(app):
    base = "/workspace/<int:organization_id>/initiatives"

    @app.route("/ideas/<slug>", methods=["GET", "POST"])
    def public_idea_form(slug):
        org = db.session.scalar(select(Organization).where(
            Organization.slug == slug, Organization.public_ideas_enabled.is_(True),
        ))
        if org is None:
            abort(404)
        if request.method == "GET":
            return render_template("public_idea.html", organization=org, values={}, sent=request.args.get("sent") == "1")

        wants_json = request.accept_mimetypes.best == "application/json"

        def invalid(error, status):
            if wants_json:
                return jsonify(error=error), status
            return render_template("public_idea.html", organization=org, values=request.form, error=error), status

        title = request.form.get("title", "").strip()
        description = request.form.get("description", "").strip()
        if not valid_text(title, 200) or not valid_text(description, 3000):
            return invalid("Укажите название до 200 символов и описание до 3000 символов.", 400)
        org_id = org.id
        client_key = session.get("csrf_token") or request.remote_addr or "unknown"
        if (
            not allow_attempt(f"idea-session-{org_id}", client_key, 8)
            or not allow_attempt(f"idea-ip-{org_id}", request.remote_addr or "unknown", 60)
            or not allow_attempt("idea-org", str(org_id), 180)
        ):
            return invalid("Слишком много предложений. Попробуйте чуть позже.", 429)
        enabled = db.session.scalar(select(Organization.public_ideas_enabled).where(
            Organization.id == org_id,
        ).with_for_update())
        if not enabled:
            abort(404)
        db.session.add(PublicIdea(organization_id=org_id, title=title, description=description))
        db.session.commit()
        if wants_json:
            return jsonify(ok=True)
        return redirect(url_for("public_idea_form", slug=slug, sent=1), code=303)

    @app.get(base)
    @organization_required
    def initiative_dashboard(organization_id):
        idea_counts = dict(db.session.execute(select(PublicIdea.status, func.count()).where(
            PublicIdea.organization_id == organization_id,
        ).group_by(PublicIdea.status)).all())
        task_counts = dict(db.session.execute(select(Task.status, func.count()).where(
            Task.organization_id == organization_id,
        ).group_by(Task.status)).all())
        status = request.args.get("status", "all")
        if status != "all" and status not in IDEA_STATUSES:
            abort(404)
        query = select(PublicIdea).where(PublicIdea.organization_id == organization_id)
        if status != "all":
            query = query.where(PublicIdea.status == status)
        ideas = db.paginate(query.order_by(PublicIdea.id.desc()), per_page=30, max_per_page=30)
        comment_counts = {}
        if ideas.items:
            comment_counts = dict(db.session.execute(select(PublicIdeaComment.idea_id, func.count()).where(
                PublicIdeaComment.organization_id == organization_id,
                PublicIdeaComment.idea_id.in_([idea.id for idea in ideas.items]),
            ).group_by(PublicIdeaComment.idea_id)).all())
        dates = {idea.id: idea_date(idea) for idea in ideas.items}
        public_link = url_for(
            "public_idea_form", slug=g.organization.slug, _external=True,
            _scheme="https" if current_app.config["PRODUCTION"] else None,
        )
        return idea_page("initiatives.html", ideas=ideas, idea_counts=idea_counts,
                         task_counts=task_counts, public_link=public_link, status=status,
                         comment_counts=comment_counts, dates=dates)

    @app.post(base + "/intake")
    @organization_required
    def initiative_intake(organization_id):
        lock_manager(organization_id)
        state = request.form.get("state")
        if state not in ("open", "closed"):
            abort(400)
        g.organization.public_ideas_enabled = state == "open"
        record(organization_id, f"ideas.intake.{state}", organization_id)
        db.session.commit()
        return redirect(url_for("initiative_dashboard", organization_id=organization_id), code=303)

    @app.get(base + "/<int:idea_id>")
    @organization_required
    def initiative_detail(organization_id, idea_id):
        idea = find_idea(organization_id, idea_id)
        comments = db.session.execute(
            select(PublicIdeaComment, User).outerjoin(User, User.id == PublicIdeaComment.author_id)
            .where(PublicIdeaComment.idea_id == idea_id, PublicIdeaComment.organization_id == organization_id)
            .order_by(PublicIdeaComment.id)
        ).all()
        return idea_page("initiative_detail.html", idea=idea, comments=comments, date=idea_date(idea))

    @app.post(base + "/<int:idea_id>/comment")
    @organization_required
    def initiative_comment(organization_id, idea_id):
        find_idea(organization_id, idea_id)
        body = request.form.get("body", "").strip()
        if not valid_text(body, 2000):
            abort(400)
        db.session.add(PublicIdeaComment(
            idea_id=idea_id, organization_id=organization_id, author_id=current_user.id, body=body,
        ))
        db.session.commit()
        return redirect(url_for("initiative_detail", organization_id=organization_id, idea_id=idea_id), code=303)

    @app.post(base + "/<int:idea_id>/decision")
    @organization_required
    def initiative_decision(organization_id, idea_id):
        lock_manager(organization_id)
        idea = find_idea(organization_id, idea_id)
        status = request.form.get("status")
        reason = request.form.get("decision", "").strip()
        if status not in ("accepted", "rejected") or not valid_text(reason, 2000):
            abort(400)
        destination = url_for("initiative_detail", organization_id=organization_id, idea_id=idea_id)
        claimed = db.session.execute(update(PublicIdea).where(
            PublicIdea.id == idea_id, PublicIdea.organization_id == organization_id,
            PublicIdea.status == "pending",
        ).values(status=status, decision=reason).returning(PublicIdea.id)).scalar_one_or_none()
        if claimed is None:
            if idea.status == status:
                return redirect(destination, code=303)
            abort(409)
        if status == "accepted":
            task = Task(organization_id=organization_id, title=idea.title, description=idea.description)
            db.session.add(task)
            db.session.flush()
            idea.task_id = task.id
        record(organization_id, f"idea.{status}", idea_id)
        db.session.commit()
        return redirect(destination, code=303)
