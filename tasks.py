from datetime import date

from flask import abort, g, jsonify, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app import db
from models import Board, PublicIdea, Task, TaskAssignee, Membership, User, Organization
from organizations import organization_required
from permissions import lock_manager

STATUSES = {"todo": "К выполнению", "doing": "В работе", "done": "Готово"}
PRIORITIES = {"low": "Низкий", "normal": "Обычный", "high": "Высокий"}


def task_query(org):
    return select(Task).where(Task.organization_id == org)


def assigned_ids(org, user):
    return select(TaskAssignee.task_id).where(TaskAssignee.organization_id == org, TaskAssignee.user_id == user)


def my_tasks(org):
    return db.session.scalars(task_query(org).where(Task.id.in_(assigned_ids(org, current_user.id)),
                                                    Task.status != "done").order_by(Task.due_date.asc().nulls_last(), Task.id.desc()).limit(8)).all()


def lookup_task(org, task_id, lock=False):
    query = task_query(org).where(Task.id == task_id)
    task = db.session.scalar(query.with_for_update() if lock else query)
    if task is None:
        abort(404)
    return task


def lookup_board(org, board_id):
    board = db.session.scalar(select(Board).where(Board.organization_id == org, Board.id == board_id))
    if board is None:
        abort(404)
    return board


def board_list(org):
    return db.session.scalars(select(Board).where(Board.organization_id == org).order_by(Board.name)).all()


def form_context(org, task=None, error=None, values=None):
    members = db.session.execute(select(User.id, User.email).join(
        Membership, Membership.user_id == User.id).where(Membership.organization_id == org).order_by(User.email)).all()
    assigned = db.session.scalars(select(TaskAssignee.user_id).where(
        TaskAssignee.organization_id == org, TaskAssignee.task_id == task.id)).all() if task else []
    return render_template("task_form.html", organization=g.organization, role=g.membership.role,
                           section="tasks", task=task, members=members, boards=board_list(org),
                           statuses=STATUSES, priorities=PRIORITIES, assigned=assigned,
                           error=error, values=values or {})


def parse_task(org):
    title = request.form.get("title", "").strip()
    description = request.form.get("description", "").strip()
    status = request.form.get("status", "todo")
    priority = request.form.get("priority", "normal")
    if not 1 <= len(title) <= 200 or len(description) > 5000 or status not in STATUSES or priority not in PRIORITIES:
        raise ValueError("Проверьте название, описание, статус и приоритет.")
    due = date.fromisoformat(request.form["due_date"]) if request.form.get("due_date") else None
    board = int(request.form["board_id"]) if request.form.get("board_id") else None
    if board is not None and not db.session.scalar(select(Board.id).where(Board.id == board, Board.organization_id == org)):
        raise ValueError("Доска недоступна.")
    ids = {int(x) for x in request.form.getlist("assignees")}
    if len(ids) > 100:
        raise ValueError("Слишком много ответственных.")
    valid = set(db.session.scalars(select(Membership.user_id).where(Membership.organization_id == org,
                                                                   Membership.user_id.in_(ids))).all())
    if valid != ids:
        raise ValueError("Ответственный не входит в организацию.")
    return dict(title=title, description=description, status=status, priority=priority,
                due_date=due, board_id=board), ids


def save_task(org, task=None):
    try:
        fields, ids = parse_task(org)
    except (ValueError, OverflowError):
        return form_context(org, task, "Проверьте введённые данные и ответственных.", request.form), 400
    previous = set(db.session.scalars(select(TaskAssignee.user_id).where(
        TaskAssignee.task_id == task.id, TaskAssignee.organization_id == org)).all()) if task else set()
    if task is None:
        task = Task(organization_id=org, **fields)
        db.session.add(task)
        db.session.flush()
    else:
        for k, v in fields.items():
            setattr(task, k, v)
        db.session.execute(delete(TaskAssignee).where(TaskAssignee.task_id == task.id, TaskAssignee.organization_id == org))
    db.session.add_all([TaskAssignee(task_id=task.id, organization_id=org, user_id=uid) for uid in ids])
    from inbox import notify
    notify(org, ids - previous, "Новое поручение: " + task.title, "task", task.id)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return "Данные изменились. Обновите страницу.", 409
    return redirect(url_for("task_detail", organization_id=org, task_id=task.id))


def init_tasks(app):
    @app.get("/workspace/<int:organization_id>/tasks")
    @organization_required
    def task_list(organization_id):
        query = task_query(organization_id)
        if request.args.get("mine") == "1":
            query = query.where(Task.id.in_(assigned_ids(organization_id, current_user.id)))
        status = request.args.get("status")
        if status in STATUSES:
            query = query.where(Task.status == status)
        tasks = db.session.scalars(query.order_by(Task.created_at.desc())).all()
        return render_template("tasks.html", organization=g.organization, role=g.membership.role,
                               section="tasks", tasks=tasks, statuses=STATUSES, priorities=PRIORITIES)

    @app.route("/workspace/<int:organization_id>/tasks/new", methods=["GET", "POST"])
    @organization_required
    def task_new(organization_id):
        if g.membership.role not in ("owner", "admin"):
            abort(403)
        if request.method == "POST":
            lock_manager(organization_id)
            return save_task(organization_id)
        return form_context(organization_id)

    @app.get("/workspace/<int:organization_id>/tasks/<int:task_id>")
    @organization_required
    def task_detail(organization_id, task_id):
        task = lookup_task(organization_id, task_id)
        people = db.session.scalars(select(User.email).join(TaskAssignee, TaskAssignee.user_id == User.id).join(
            Membership, (Membership.user_id == TaskAssignee.user_id) & (Membership.organization_id == TaskAssignee.organization_id)).where(
            TaskAssignee.task_id == task.id, TaskAssignee.organization_id == organization_id)).all()
        can_move = g.membership.role in ("owner", "admin") or db.session.get(TaskAssignee, (task.id, current_user.id)) is not None
        source_idea = db.session.scalar(select(PublicIdea.id).where(
            PublicIdea.task_id == task.id, PublicIdea.organization_id == organization_id,
        ))
        return render_template("task_detail.html", organization=g.organization, role=g.membership.role,
                               section="tasks", task=task, people=people, can_move=can_move, source_idea=source_idea,
                               statuses=STATUSES, priorities=PRIORITIES)

    @app.route("/workspace/<int:organization_id>/tasks/<int:task_id>/edit", methods=["GET", "POST"])
    @organization_required
    def task_edit(organization_id, task_id):
        if g.membership.role not in ("owner", "admin"):
            abort(403)
        if request.method == "POST":
            lock_manager(organization_id)
            return save_task(organization_id, lookup_task(organization_id, task_id, True))
        return form_context(organization_id, lookup_task(organization_id, task_id))

    @app.post("/workspace/<int:organization_id>/tasks/<int:task_id>/status")
    @organization_required
    def task_status(organization_id, task_id):
        db.session.execute(select(Organization.id).where(Organization.id == organization_id).with_for_update()).scalar_one()
        task = lookup_task(organization_id, task_id, True)
        # Recheck membership and assignment under the task lock.
        membership = db.session.scalar(select(Membership).where(Membership.organization_id == organization_id,
            Membership.user_id == current_user.id).execution_options(populate_existing=True))
        if membership is None or (membership.role not in ("owner", "admin") and
                db.session.get(TaskAssignee, (task.id, current_user.id)) is None):
            abort(403)
        status = request.form.get("status")
        if status not in STATUSES:
            abort(400)
        task.status = status
        db.session.commit()
        if request.headers.get("Accept") == "application/json":
            return jsonify(status=status)
        if request.form.get("return_to") == "board" and task.board_id:
            return redirect(url_for("board_detail", organization_id=organization_id, board_id=task.board_id))
        return redirect(url_for("task_detail", organization_id=organization_id, task_id=task.id))

    @app.get("/workspace/<int:organization_id>/boards")
    @organization_required
    def boards(organization_id):
        return render_template("boards.html", organization=g.organization, role=g.membership.role,
                               section="boards", boards=board_list(organization_id))

    @app.post("/workspace/<int:organization_id>/boards")
    @organization_required
    def board_new(organization_id):
        lock_manager(organization_id)
        name = request.form.get("name", "").strip()
        if not 1 <= len(name) <= 120:
            abort(400)
        board = Board(organization_id=organization_id, name=name)
        db.session.add(board)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            return "Доска с таким названием уже существует.", 409
        return redirect(url_for("board_detail", organization_id=organization_id, board_id=board.id))

    @app.get("/workspace/<int:organization_id>/boards/<int:board_id>")
    @organization_required
    def board_detail(organization_id, board_id):
        board = lookup_board(organization_id, board_id)
        tasks = db.session.scalars(task_query(organization_id).where(Task.board_id == board.id).order_by(Task.id)).all()
        mine = set(db.session.scalars(assigned_ids(organization_id, current_user.id)).all())
        return render_template("board.html", organization=g.organization, role=g.membership.role,
                               section="boards", board=board, tasks=tasks, mine=mine,
                               statuses=STATUSES, priorities=PRIORITIES)
