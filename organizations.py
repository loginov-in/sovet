import re
from functools import wraps

import click
from flask import abort, g, redirect, render_template, session, url_for, request, current_app
from flask_login import current_user, login_required
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from account import normalize_identifier
from app import db
from models import Membership, Organization, User, ORGANIZATION_TYPES


def organization_required(view):
    @wraps(view)
    @login_required
    def wrapped(organization_id, *args, **kwargs):
        membership = db.session.get(Membership, (current_user.id, organization_id))
        if membership is None:
            abort(404)
        organization = db.session.get(Organization, organization_id)
        if organization is None:
            abort(404)
        g.organization = organization
        g.membership = membership
        return view(organization_id, *args, **kwargs)
    return wrapped


def init_organizations(app):
    @app.get("/workspace")
    @login_required
    def workspace():
        spaces = db.session.execute(
            select(Organization, Membership.role)
            .join(Membership, Membership.organization_id == Organization.id)
            .where(Membership.user_id == current_user.id)
            .order_by(Organization.name, Organization.id)
        ).all()
        active = session.get("organization_id")
        if active not in {org.id for org, _ in spaces}:
            session.pop("organization_id", None)
        return render_template("workspace.html", spaces=spaces)

    @app.route("/workspace/new", methods=["GET", "POST"])
    @login_required
    def new_workspace():
        # Self-service creation is explicitly enabled by the platform operator.
        if not current_app.config.get("ALLOW_WORKSPACE_CREATION"):
            abort(403)
        from council import TEMPLATES, seed_structure
        from account import allow_attempt
        error = None
        if request.method == "POST":
            if not allow_attempt("workspace-create", str(current_user.id), 5):
                abort(429)
            name = request.form.get("name", "").strip()
            slug = request.form.get("slug", "").strip()
            kind = request.form.get("kind", "school")
            template = request.form.get("template", "custom")
            if not 1 <= len(name) <= 200 or any(ord(c) < 32 for c in name) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug) or len(slug) > 100 or kind not in ORGANIZATION_TYPES or template not in TEMPLATES:
                abort(400)
            org = Organization(name=name, slug=slug, kind=kind)
            try:
                db.session.add(org)
                db.session.flush()
                db.session.add(Membership(user_id=current_user.id, organization_id=org.id, role="owner"))
                seed_structure(org.id, template)
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                error = "Не удалось создать пространство. Попробуйте другой идентификатор."
            else:
                session["organization_id"] = org.id
                return redirect(url_for("organization_settings", organization_id=org.id), code=303)
        return render_template("workspace_new.html", types=ORGANIZATION_TYPES, templates=TEMPLATES, error=error)

    @app.post("/workspace/<int:organization_id>/select")
    @organization_required
    def select_workspace(organization_id):
        session["organization_id"] = organization_id
        return redirect(url_for("organization_home", organization_id=organization_id))

    @app.get("/workspace/<int:organization_id>")
    @organization_required
    def organization_home(organization_id):
        from tasks import my_tasks, board_list
        return render_template("organization.html", organization=g.organization,
                               role=g.membership.role, my_tasks=my_tasks(organization_id),
                               boards=board_list(organization_id))

    @app.get("/workspace/<int:organization_id>/newyear")
    @organization_required
    def newyear_page(organization_id):
        from sqlalchemy import func
        from models import Task, Board
        # The named seasonal board is the explicit source of holiday tasks.
        query = select(Task).join(Board, (Board.id == Task.board_id) &
            (Board.organization_id == Task.organization_id)).where(
            Task.organization_id == organization_id, Board.name == "Новый год 2027")
        counts = dict(db.session.execute(select(Task.status, func.count()).join(
            Board, (Board.id == Task.board_id) & (Board.organization_id == Task.organization_id)
        ).where(Task.organization_id == organization_id, Board.name == "Новый год 2027").group_by(Task.status)).all())
        tasks = db.session.scalars(query.order_by(Task.due_date.asc().nulls_last(), Task.id.desc()).limit(30)).all()
        board = db.session.scalar(select(Board).where(Board.organization_id == organization_id, Board.name == "Новый год 2027").order_by(Board.id))
        from datetime import datetime, timezone, timedelta
        from models import TaskAssignee
        msk = timezone(timedelta(hours=3))
        start, end = datetime(2026, 1, 1, tzinfo=msk), datetime(2027, 1, 1, tzinfo=msk)
        scope = (Task.organization_id == organization_id, Task.created_at >= start, Task.created_at < end)
        year_total = db.session.scalar(select(func.count(Task.id)).where(*scope))
        year_done = db.session.scalar(select(func.count(Task.id)).where(*scope, Task.status == "done"))
        my_year_done = db.session.scalar(select(func.count(Task.id)).where(*scope, Task.status == "done",
            select(TaskAssignee.task_id).where(TaskAssignee.task_id == Task.id, TaskAssignee.user_id == current_user.id).exists()))
        from pathlib import Path
        from flask import current_app
        art_dir = Path(current_app.static_folder) / "winter-2027"
        winter_art = all((art_dir / name).is_file() for name in ("hero.webp", "first.webp", "tasks.webp", "future.webp", "secrets.webp"))
        template = "newyear_fragment.html" if request.args.get("fragment") == "1" else "newyear.html"
        return render_template(template, organization=g.organization, role=g.membership.role,
                               section="newyear", tasks=tasks, counts=counts, board=board,
                               year_total=year_total, year_done=year_done, my_year_done=my_year_done, winter_art=winter_art)

    @app.post("/workspace/<int:organization_id>/newyear/board")
    @organization_required
    def newyear_board(organization_id):
        from permissions import lock_manager
        from models import Board
        from audit import record
        lock_manager(organization_id)
        board = db.session.scalar(select(Board).where(Board.organization_id == organization_id, Board.name == "Новый год 2027").order_by(Board.id))
        if not board:
            board = Board(organization_id=organization_id, name="Новый год 2027")
            db.session.add(board)
            db.session.flush()
            record(organization_id, "newyear.board.create", board.id)
            db.session.commit()
        return redirect(url_for("board_detail", organization_id=organization_id, board_id=board.id), code=303)

    @app.get("/workspace/<int:organization_id>/<section>")
    @organization_required
    def organization_section(organization_id, section):
        if section == "tasks":
            return redirect(url_for("task_list", organization_id=organization_id))
        if section == "boards":
            return redirect(url_for("boards", organization_id=organization_id))
        sections = {"inbox": "Входящие",
                    "more": "Ещё", "settings": "Настройки", "profile": "Профиль"}
        if section not in sections:
            abort(404)
        return render_template("section.html", organization=g.organization,
                               role=g.membership.role, section=section,
                               heading=sections[section])

    @app.cli.command("create-organization")
    @click.option("--name", required=True)
    @click.option("--slug", required=True)
    @click.option("--owner-login", "--owner-email", "owner_email", required=True)
    def create_organization(name, slug, owner_email):
        name = name.strip()
        if not 1 <= len(name) <= 200:
            raise click.ClickException("Name must contain 1–200 characters.")
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug) or len(slug) > 100:
            raise click.ClickException("Use a lowercase slug with letters, digits and hyphens.")
        email = normalize_identifier(owner_email)
        owner = db.session.scalar(select(User).where(User.email == email)) if email else None
        if owner is None:
            raise click.ClickException("Owner account not found. Register it first.")
        org = Organization(name=name, slug=slug)
        try:
            db.session.add(org)
            db.session.flush()
            db.session.add(Membership(user_id=owner.id, organization_id=org.id, role="owner"))
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            raise click.ClickException("Organization could not be created; slug may already exist.")
        click.echo(f"Created organization {org.slug} (id={org.id}).")
