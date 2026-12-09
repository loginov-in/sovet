import os
from datetime import datetime, timedelta, timezone
from hashlib import sha256

import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
from flask_migrate import upgrade, downgrade

from app import create_app, db
from models import User, Organization, Membership, Invitation


@pytest.fixture
def app():
    app = create_app({
        "TESTING": True,
        "SECRET_KEY": "test-only",
        "SQLALCHEMY_DATABASE_URI": os.getenv("TEST_DATABASE_URL", "sqlite:///:memory:"),
    })
    with app.app_context():
        upgrade()
        try:
            yield app
        finally:
            db.session.rollback()
            db.session.remove()
            downgrade(revision="base")


def entities():
    user = User(email="test@example.invalid", password_hash="test-placeholder")
    first = Organization(name="First", slug="first")
    second = Organization(name="Second", slug="second")
    db.session.add_all([user, first, second])
    db.session.flush()
    return user, first, second


def test_migration(app):
    assert {"users", "organizations", "memberships", "invitations"} <= set(inspect(db.engine).get_table_names())


def test_roles_are_per_organization(app):
    user, first, second = entities()
    db.session.add_all([
        Membership(user_id=user.id, organization_id=first.id, role="admin"),
        Membership(user_id=user.id, organization_id=second.id, role="member"),
    ])
    db.session.commit()
    assert db.session.get(Membership, (user.id, first.id)).role == "admin"
    assert db.session.get(Membership, (user.id, second.id)).role == "member"


def test_duplicate_membership_rejected(app):
    user, first, _ = entities()
    db.session.add_all([Membership(user_id=user.id, organization_id=first.id) for _ in range(2)])
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


@pytest.mark.parametrize("role", ["invalid", "owner"])
def test_invalid_invitation_roles(app, role):
    _, first, _ = entities()
    db.session.add(Invitation(organization_id=first.id, role=role,
                             code_hash=sha256(b"test-only").hexdigest(),
                             expires_at=datetime.now(timezone.utc) + timedelta(hours=1)))
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_invitation_use_constraint(app):
    _, first, _ = entities()
    db.session.add(Invitation(organization_id=first.id, code_hash=sha256(b"test-only").hexdigest(),
                             expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
                             max_uses=1, use_count=2))
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()
