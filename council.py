"""Configurable school council; council titles never grant platform privileges."""
from flask import abort, flash, g, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import select, delete
from sqlalchemy.exc import IntegrityError
from app import db
from models import CouncilConfig, CouncilUnit, CouncilPosition, CouncilAssignment, Membership, User
from organizations import organization_required
from permissions import lock_manager
from audit import record

TEMPLATES = {
    "classic": ("Классический", {"Руководство": ["Президент", "Заместитель"], "Министерство образования": ["Министр", "Заместитель"], "Министерство культуры": ["Министр", "Участник"]}),
    "extended": ("Расширенный", {"Руководство": ["Президент", "Заместитель", "Советник"], "Министерство цифрового развития": ["Министр", "Заместитель", "Советник"], "Министерство образования": ["Министр", "Заместитель", "Советник"], "Министерство культуры": ["Министр", "Заместитель", "Советник"], "Министерство мероприятий": ["Министр", "Заместитель", "Советник"]}),
    "simple": ("Простой", {"Совет": ["Председатель", "Заместитель", "Участник"]}),
    "custom": ("Свой", {}),
}


def config_for(org_id):
    return db.session.get(CouncilConfig, org_id)


def valid_name():
    name = request.form.get("name", "").strip()
    if not 1 <= len(name) <= 120 or any(ord(c) < 32 for c in name):
        abort(400)
    return name


def owned(model, org_id, ident):
    row = db.session.scalar(select(model).where(model.id == ident, model.organization_id == org_id))
    if row is None:
        abort(404)
    return row


def manager(org_id, owner=False):
    role = lock_manager(org_id)
    if owner and role != "owner":
        abort(403)
    return role


def require_enabled(org_id):
    cfg = config_for(org_id)
    if not cfg or not cfg.enabled:
        abort(404)


def seed_structure(org_id, template):
    if template not in TEMPLATES:
        abort(400)
    cfg = config_for(org_id)
    if cfg:
        abort(409)
    db.session.add(CouncilConfig(organization_id=org_id, template=template, enabled=True))
    for name, positions in TEMPLATES[template][1].items():
        unit = CouncilUnit(organization_id=org_id, name=name)
        db.session.add(unit)
        db.session.flush()
        db.session.add_all([CouncilPosition(organization_id=org_id, unit_id=unit.id, name=title) for title in positions])


def finish(org_id, action, target=None):
    record(org_id, action, target)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        flash("Такое название или назначение уже существует.", "error")
    return redirect(url_for("council_page", organization_id=org_id), code=303)


def init_council(app):
    @app.context_processor
    def council_navigation():
        org = getattr(g, "organization", None)
        cfg = config_for(org.id) if org else None
        return {"council_enabled": bool(cfg and cfg.enabled)}

    @app.get("/workspace/<int:organization_id>/council-settings")
    @organization_required
    def council_settings(organization_id):
        if g.membership.role not in ("owner", "admin"):
            abort(403)
        return render_template("council_settings.html", organization=g.organization, role=g.membership.role,
                               tab="council-settings", config=config_for(organization_id), templates=TEMPLATES)

    @app.post("/workspace/<int:organization_id>/council-settings")
    @organization_required
    def council_configure(organization_id):
        manager(organization_id, owner=True)
        cfg = config_for(organization_id)
        if cfg is None:
            seed_structure(organization_id, request.form.get("template", "custom"))
        else:
            enabled = request.form.get("enabled")
            if enabled not in ("0", "1"):
                abort(400)
            cfg.enabled = enabled == "1"
        record(organization_id, "council.configure", organization_id)
        db.session.commit()
        return redirect(url_for("council_settings", organization_id=organization_id), code=303)

    @app.get("/workspace/<int:organization_id>/council")
    @organization_required
    def council_page(organization_id):
        require_enabled(organization_id)
        units = db.session.scalars(select(CouncilUnit).where(CouncilUnit.organization_id == organization_id).order_by(CouncilUnit.id)).all()
        positions = db.session.scalars(select(CouncilPosition).where(CouncilPosition.organization_id == organization_id).order_by(CouncilPosition.id)).all()
        people = db.session.scalars(select(User).join(Membership, Membership.user_id == User.id).where(Membership.organization_id == organization_id).order_by(User.email)).all()
        assignments = db.session.scalars(select(CouncilAssignment).where(CouncilAssignment.organization_id == organization_id)).all()
        by_unit = {u.id: [] for u in units}
        by_position = {p.id: [] for p in positions}
        users = {u.id: u for u in people}
        for pos in positions:
            by_unit[pos.unit_id].append(pos)
        for ass in assignments:
            if ass.user_id in users:
                by_position[ass.position_id].append(users[ass.user_id])
        return render_template("council.html", organization=g.organization, role=g.membership.role, section="council",
                               units=units, by_unit=by_unit, by_position=by_position, people=people)

    @app.post("/workspace/<int:organization_id>/council/units")
    @organization_required
    def council_unit_create(organization_id):
        manager(organization_id)
        require_enabled(organization_id)
        db.session.add(CouncilUnit(organization_id=organization_id, name=valid_name()))
        return finish(organization_id, "council.unit.create")

    @app.post("/workspace/<int:organization_id>/council/units/<int:unit_id>")
    @organization_required
    def council_unit_edit(organization_id, unit_id):
        manager(organization_id)
        require_enabled(organization_id)
        unit = owned(CouncilUnit, organization_id, unit_id)
        unit.name = valid_name()
        return finish(organization_id, "council.unit.rename", unit_id)

    @app.post("/workspace/<int:organization_id>/council/units/<int:unit_id>/delete")
    @organization_required
    def council_unit_delete(organization_id, unit_id):
        manager(organization_id)
        require_enabled(organization_id)
        unit = owned(CouncilUnit, organization_id, unit_id)
        ids = select(CouncilPosition.id).where(CouncilPosition.organization_id == organization_id, CouncilPosition.unit_id == unit_id)
        db.session.execute(delete(CouncilAssignment).where(CouncilAssignment.organization_id == organization_id, CouncilAssignment.position_id.in_(ids)))
        db.session.execute(delete(CouncilPosition).where(CouncilPosition.organization_id == organization_id, CouncilPosition.unit_id == unit_id))
        db.session.delete(unit)
        return finish(organization_id, "council.unit.delete", unit_id)

    @app.post("/workspace/<int:organization_id>/council/units/<int:unit_id>/positions")
    @organization_required
    def council_position_create(organization_id, unit_id):
        manager(organization_id)
        require_enabled(organization_id)
        owned(CouncilUnit, organization_id, unit_id)
        db.session.add(CouncilPosition(organization_id=organization_id, unit_id=unit_id, name=valid_name()))
        return finish(organization_id, "council.position.create")

    @app.post("/workspace/<int:organization_id>/council/positions/<int:position_id>")
    @organization_required
    def council_position_edit(organization_id, position_id):
        manager(organization_id)
        require_enabled(organization_id)
        pos = owned(CouncilPosition, organization_id, position_id)
        name = valid_name()
        raw_ids = request.form.getlist("user_ids")
        if len(raw_ids) > 500:
            abort(400)
        try:
            selected = {int(value) for value in raw_ids}
        except ValueError:
            abort(400)
        if selected:
            allowed = set(db.session.scalars(select(Membership.user_id).where(
                Membership.organization_id == organization_id,
                Membership.user_id.in_(selected))).all())
            if allowed != selected:
                abort(404)
        existing = set(db.session.scalars(select(CouncilAssignment.user_id).where(
            CouncilAssignment.organization_id == organization_id,
            CouncilAssignment.position_id == position_id)).all())
        pos.name = name
        removed = existing - selected
        if removed:
            db.session.execute(delete(CouncilAssignment).where(
                CouncilAssignment.organization_id == organization_id,
                CouncilAssignment.position_id == position_id,
                CouncilAssignment.user_id.in_(removed)))
        db.session.add_all([CouncilAssignment(position_id=position_id, user_id=uid,
            organization_id=organization_id) for uid in selected - existing])
        return finish(organization_id, "council.position.update", position_id)

    @app.post("/workspace/<int:organization_id>/council/positions/<int:position_id>/delete")
    @organization_required
    def council_position_delete(organization_id, position_id):
        manager(organization_id)
        require_enabled(organization_id)
        pos = owned(CouncilPosition, organization_id, position_id)
        db.session.execute(delete(CouncilAssignment).where(CouncilAssignment.organization_id == organization_id, CouncilAssignment.position_id == position_id))
        db.session.delete(pos)
        return finish(organization_id, "council.position.delete", position_id)

    @app.post("/workspace/<int:organization_id>/council/positions/<int:position_id>/assign")
    @organization_required
    def council_assign(organization_id, position_id):
        manager(organization_id)
        require_enabled(organization_id)
        owned(CouncilPosition, organization_id, position_id)
        uid = request.form.get("user_id", type=int)
        if uid is None or db.session.get(Membership, (uid, organization_id)) is None:
            abort(404)
        if db.session.get(CouncilAssignment, (position_id, uid)) is None:
            db.session.add(CouncilAssignment(position_id=position_id, user_id=uid, organization_id=organization_id))
        return finish(organization_id, "council.assign", position_id)

    @app.post("/workspace/<int:organization_id>/council/positions/<int:position_id>/unassign/<int:user_id>")
    @organization_required
    def council_unassign(organization_id, position_id, user_id):
        manager(organization_id)
        require_enabled(organization_id)
        owned(CouncilPosition, organization_id, position_id)
        db.session.execute(delete(CouncilAssignment).where(CouncilAssignment.organization_id == organization_id, CouncilAssignment.position_id == position_id, CouncilAssignment.user_id == user_id))
        return finish(organization_id, "council.unassign", position_id)
