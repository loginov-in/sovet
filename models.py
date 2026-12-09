from datetime import datetime, timezone

from app import db
from flask_login import UserMixin


def utcnow():
    return datetime.now(timezone.utc)


ROLES = ("owner", "admin", "member")
ROLE_CHECK = "role IN ('owner', 'admin', 'member')"


class User(UserMixin, db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(254), nullable=False, unique=True)
    password_hash = db.Column(db.String(512), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)


class Organization(db.Model):
    __tablename__ = "organizations"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    slug = db.Column(db.String(100), nullable=False, unique=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)


class Membership(db.Model):
    __tablename__ = "memberships"
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True)
    role = db.Column(db.String(20), nullable=False, default="member")
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)
    __table_args__ = (
        db.CheckConstraint(ROLE_CHECK, name="ck_memberships_role"),
        db.Index("ix_memberships_organization_id", "organization_id"),
    )


class Invitation(db.Model):
    __tablename__ = "invitations"
    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    code_hash = db.Column(db.String(64), nullable=False, unique=True)
    role = db.Column(db.String(20), nullable=False, default="member")
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False)
    max_uses = db.Column(db.Integer, nullable=False, default=1)
    use_count = db.Column(db.Integer, nullable=False, default=0)
    revoked_at = db.Column(db.DateTime(timezone=True))
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)
    __table_args__ = (
        db.CheckConstraint("role IN ('admin', 'member')", name="ck_invitations_role"),
        db.CheckConstraint("max_uses > 0 AND use_count >= 0 AND use_count <= max_uses", name="ck_invitations_uses"),
    )


class LoginAttempt(db.Model):
    __tablename__ = "login_attempts"
    key = db.Column(db.String(64), primary_key=True)
    window = db.Column(db.BigInteger, primary_key=True)
    count = db.Column(db.Integer, nullable=False)
