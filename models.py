from datetime import datetime, timedelta, timezone

from app import db
from flask_login import UserMixin
from sqlalchemy.orm import deferred


def utcnow():
    return datetime.now(timezone.utc)


ROLES = ("owner", "admin", "member")
ROLE_CHECK = "role IN ('owner', 'admin', 'member')"


class User(UserMixin, db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(254), nullable=False, unique=True)
    password_hash = db.Column(db.String(512), nullable=False)
    first_name = db.Column(db.String(80), nullable=False, default="")
    last_name = db.Column(db.String(80), nullable=False, default="")
    email_verified = db.Column(db.Boolean, nullable=False, default=False)
    session_version = db.Column(db.Integer, nullable=False, default=0)
    avatar = db.relationship("UserAvatar", uselist=False, lazy="select")

    @property
    def display_name(self):
        return " ".join(filter(None, (self.first_name, self.last_name))) or self.email

    @property
    def initials(self):
        return ((self.first_name[:1] + self.last_name[:1]) or self.email[:1]).upper()
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)


ORGANIZATION_TYPES = {"school": "Школа", "lyceum": "Лицей", "gymnasium": "Гимназия", "college": "Колледж", "other": "Другое"}


class Organization(db.Model):
    __tablename__ = "organizations"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    slug = db.Column(db.String(100), nullable=False, unique=True)
    kind = db.Column(db.String(20), nullable=False, default="school", server_default="school")
    public_ideas_enabled = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    logo = db.relationship("OrganizationLogo", uselist=False, lazy="select")
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)


class OrganizationLogo(db.Model):
    __tablename__ = "organization_logos"
    organization_id = db.Column(db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True)
    data = db.Column(db.LargeBinary, nullable=False)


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


class Board(db.Model):
    __tablename__ = "boards"
    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    __table_args__ = (db.UniqueConstraint("id", "organization_id", name="uq_board_tenant"),
                      db.UniqueConstraint("organization_id", "name", name="uq_board_name"))


class Task(db.Model):
    __tablename__ = "tasks"
    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    board_id = db.Column(db.Integer)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=False, default="")
    status = db.Column(db.String(20), nullable=False, default="todo")
    priority = db.Column(db.String(20), nullable=False, default="normal")
    due_date = db.Column(db.Date)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    __table_args__ = (
        db.UniqueConstraint("id", "organization_id", name="uq_task_tenant"),
        db.ForeignKeyConstraint(["board_id", "organization_id"], ["boards.id", "boards.organization_id"], name="fk_task_board_tenant"),
        db.CheckConstraint("status IN ('todo','doing','done')", name="ck_task_status"),
        db.CheckConstraint("priority IN ('low','normal','high')", name="ck_task_priority"),
    )


class TaskAssignee(db.Model):
    __tablename__ = "task_assignees"
    task_id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.Integer, nullable=False)
    __table_args__ = (
        db.ForeignKeyConstraint(["task_id", "organization_id"], ["tasks.id", "tasks.organization_id"], ondelete="CASCADE", name="fk_assignee_task_tenant"),
        db.ForeignKeyConstraint(["user_id", "organization_id"], ["memberships.user_id", "memberships.organization_id"], ondelete="CASCADE", name="fk_assignee_member_tenant"),
    )


class UserAvatar(db.Model):
    __tablename__ = "user_avatars"
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    data = db.Column(db.LargeBinary, nullable=False)


class Approval(db.Model):
    __tablename__ = "approvals"
    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    author_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=False)
    kind = db.Column(db.String(20), nullable=False)
    status = db.Column(db.String(20), nullable=False, default="pending")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    __table_args__ = (
        db.UniqueConstraint("id", "organization_id", name="uq_approval_tenant"),
        db.CheckConstraint("kind IN ('event','initiative')", name="ck_approval_kind"),
        db.CheckConstraint("status IN ('pending','approved','revision','rejected')", name="ck_approval_status"),
    )


class ApprovalHistory(db.Model):
    __tablename__ = "approval_history"
    id = db.Column(db.Integer, primary_key=True)
    approval_id = db.Column(db.Integer, nullable=False, index=True)
    organization_id = db.Column(db.Integer, nullable=False)
    actor_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    status = db.Column(db.String(20), nullable=False)
    comment = db.Column(db.Text, nullable=False, default="")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    __table_args__ = (
        db.ForeignKeyConstraint(["approval_id", "organization_id"], ["approvals.id", "approvals.organization_id"], ondelete="CASCADE", name="fk_history_approval_tenant"),
        db.CheckConstraint("status IN ('pending','approved','revision','rejected')", name="ck_history_status"),
    )


class Notification(db.Model):
    __tablename__ = "notifications"
    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.Integer, nullable=False)
    user_id = db.Column(db.Integer, nullable=False)
    title = db.Column(db.String(200), nullable=False)
    kind = db.Column(db.String(20), nullable=False)
    object_id = db.Column(db.Integer, nullable=False)
    read_at = db.Column(db.DateTime(timezone=True))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    __table_args__ = (
        db.ForeignKeyConstraint(["user_id", "organization_id"], ["memberships.user_id", "memberships.organization_id"], ondelete="CASCADE", name="fk_notification_member"),
        db.Index("ix_notification_inbox", "organization_id", "user_id", "read_at"),
        db.CheckConstraint("kind IN ('task','approval')", name="ck_notification_kind"),
    )


class AccountToken(db.Model):
    __tablename__ = "account_tokens"
    digest = db.Column(db.String(64), primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    purpose = db.Column(db.String(10), nullable=False)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False)
    version = db.Column(db.Integer, nullable=False)


PASSWORD_RESET_REQUEST_TTL = timedelta(hours=24)


class PasswordResetRequest(db.Model):
    __tablename__ = "password_reset_requests"
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, index=True)
    version = db.Column(db.Integer, nullable=False)


class AuditEvent(db.Model):
    __tablename__ = "audit_events"
    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    actor_id = db.Column(db.Integer, nullable=False)
    action = db.Column(db.String(40), nullable=False)
    target_id = db.Column(db.Integer)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)


class Passkey(db.Model):
    __tablename__ = "passkeys"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    credential_id = db.Column(db.LargeBinary, nullable=False, unique=True)
    public_key = db.Column(db.LargeBinary, nullable=False)
    sign_count = db.Column(db.BigInteger, nullable=False, default=0)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)


class PasskeyChallenge(db.Model):
    __tablename__ = "passkey_challenges"
    digest = db.Column(db.String(64), primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    purpose = db.Column(db.String(12), nullable=False)
    version = db.Column(db.Integer, nullable=False)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False)


class TotpFactor(db.Model):
    __tablename__ = "totp_factors"
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    encrypted_secret = db.Column(db.LargeBinary, nullable=False)
    enabled = db.Column(db.Boolean, nullable=False, default=False)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False)
    last_step = db.Column(db.BigInteger, nullable=False, default=-1)


class RecoveryCode(db.Model):
    __tablename__ = "recovery_codes"
    digest = db.Column(db.String(64), primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)


class CouncilConfig(db.Model):
    __tablename__ = "council_configs"
    organization_id = db.Column(db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True)
    enabled = db.Column(db.Boolean, nullable=False, default=True)
    template = db.Column(db.String(20), nullable=False, default="custom")


class CouncilUnit(db.Model):
    __tablename__ = "council_units"
    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    name = db.Column(db.String(120), nullable=False)
    __table_args__ = (db.UniqueConstraint("organization_id", "name", name="uq_council_unit_name"),
                      db.UniqueConstraint("id", "organization_id", name="uq_council_unit_tenant"))


class CouncilPosition(db.Model):
    __tablename__ = "council_positions"
    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    unit_id = db.Column(db.Integer, nullable=False)
    name = db.Column(db.String(120), nullable=False)
    __table_args__ = (
        db.ForeignKeyConstraint(["unit_id", "organization_id"], ["council_units.id", "council_units.organization_id"], ondelete="CASCADE", name="fk_position_unit_tenant"),
        db.UniqueConstraint("unit_id", "name", name="uq_council_position_name"),
        db.UniqueConstraint("id", "organization_id", name="uq_council_position_tenant"),
    )


class CouncilAssignment(db.Model):
    __tablename__ = "council_assignments"
    position_id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.Integer, nullable=False)
    __table_args__ = (
        db.ForeignKeyConstraint(["position_id", "organization_id"], ["council_positions.id", "council_positions.organization_id"], ondelete="CASCADE", name="fk_council_assignment_position"),
        db.ForeignKeyConstraint(["user_id", "organization_id"], ["memberships.user_id", "memberships.organization_id"], ondelete="CASCADE", name="fk_council_assignment_member"),
    )


class CouncilEvent(db.Model):
    __tablename__ = "council_events"
    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=False)
    starts_at = db.Column(db.DateTime(timezone=True), nullable=False)
    registration_open = db.Column(db.Boolean, nullable=False, default=True)
    registration_until = db.Column(db.DateTime(timezone=True))
    guest_link = db.Column(db.String(48), unique=True, index=True)

    __table_args__ = (
        db.UniqueConstraint("id", "organization_id", name="uq_council_event_tenant"),
        db.Index("ix_council_events_org_start", "organization_id", "starts_at"),
    )


class CouncilEventRegistration(db.Model):
    __tablename__ = "council_event_registrations"
    event_id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.Integer, nullable=False)

    __table_args__ = (
        db.ForeignKeyConstraint(
            ["event_id", "organization_id"], ["council_events.id", "council_events.organization_id"],
            name="fk_event_registration_event", ondelete="CASCADE",
        ),
        db.ForeignKeyConstraint(
            ["user_id", "organization_id"], ["memberships.user_id", "memberships.organization_id"],
            name="fk_event_registration_member", ondelete="CASCADE",
        ),
        db.Index("ix_event_registration_member", "user_id", "organization_id"),
    )


class CouncilEventGuest(db.Model):
    __tablename__ = "council_event_guests"
    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.Integer, nullable=False)
    organization_id = db.Column(db.Integer, nullable=False)
    browser_key = db.Column(db.String(48), nullable=False)
    name = db.Column(db.String(100), nullable=False)
    status = db.Column(db.String(12), nullable=False, default="pending")
    __table_args__ = (
        db.ForeignKeyConstraint(
            ["event_id", "organization_id"], ["council_events.id", "council_events.organization_id"],
            name="fk_event_guest_tenant", ondelete="CASCADE",
        ),
        db.UniqueConstraint("event_id", "browser_key", name="uq_event_guest_browser"),
        db.CheckConstraint("status IN ('pending', 'confirmed', 'declined')", name="ck_event_guest_status"),
    )


class PublicIdea(db.Model):
    __tablename__ = "public_ideas"
    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(20), nullable=False, default="pending")
    decision = db.Column(db.Text, nullable=False, default="")
    task_id = db.Column(db.Integer, unique=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (
        db.UniqueConstraint("id", "organization_id", name="uq_public_idea_tenant"),
        db.ForeignKeyConstraint(
            ["task_id", "organization_id"], ["tasks.id", "tasks.organization_id"], name="fk_public_idea_task_tenant",
        ),
        db.CheckConstraint("status IN ('pending', 'accepted', 'rejected')", name="ck_public_idea_status"),
        db.Index("ix_public_ideas_org_status", "organization_id", "status"),
    )


class PublicIdeaComment(db.Model):
    __tablename__ = "public_idea_comments"
    id = db.Column(db.Integer, primary_key=True)
    idea_id = db.Column(db.Integer, nullable=False, index=True)
    organization_id = db.Column(db.Integer, nullable=False)
    author_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))
    body = db.Column(db.Text, nullable=False)

    __table_args__ = (
        db.ForeignKeyConstraint(
            ["idea_id", "organization_id"], ["public_ideas.id", "public_ideas.organization_id"],
            name="fk_public_idea_comment_tenant", ondelete="CASCADE",
        ),
    )


class MobileAuthorizationCode(db.Model):
    __tablename__ = "mobile_authorization_codes"
    digest = db.Column(db.String(64), primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    session_version = db.Column(db.Integer, nullable=False)
    redirect_uri = db.Column(db.String(500), nullable=False)
    code_challenge = db.Column(db.String(43), nullable=False)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False, index=True)

    def get_redirect_uri(self):
        return self.redirect_uri

    def get_scope(self):
        return "mobile"

    @property
    def code_challenge_method(self):
        return "S256"


class MobileAccessToken(db.Model):
    __tablename__ = "mobile_access_tokens"
    digest = db.Column(db.String(64), primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    session_version = db.Column(db.Integer, nullable=False)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False, index=True)


class SchoolWebsite(db.Model):
    __tablename__ = "school_websites"
    organization_id = db.Column(db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True)
    draft = db.Column(db.JSON, nullable=False)
    published = db.Column(db.JSON, nullable=True)
    revision = db.Column(db.String(32), nullable=False)


class SchoolWebsiteAsset(db.Model):
    __tablename__ = "school_website_assets"
    id = db.Column(db.String(32), primary_key=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = db.Column(db.String(5), nullable=False)
    mime = db.Column(db.String(24), nullable=False)
    size = db.Column(db.Integer, nullable=False)
    data = deferred(db.Column(db.LargeBinary, nullable=False))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)


class SchoolJoinRequest(db.Model):
    __tablename__ = "school_join_requests"
    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    first_name = db.Column(db.String(60), nullable=False)
    last_name = db.Column(db.String(60), nullable=False)
    school_class = db.Column(db.String(16), nullable=False)
    username = db.Column(db.String(33), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    __table_args__ = (db.Index("ix_school_join_requests_org_id", "organization_id", "id"),)


class EnrollmentLink(db.Model):
    __tablename__ = "enrollment_links"
    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash = db.Column(db.String(64), nullable=False, unique=True)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False)
    revoked = db.Column(db.Boolean, nullable=False, default=False)
    max_uses = db.Column(db.Integer, nullable=False)
    use_count = db.Column(db.Integer, nullable=False, default=0)
    __table_args__ = (
        db.UniqueConstraint("id", "organization_id", name="uq_enrollment_link_tenant"),
        db.CheckConstraint("max_uses > 0 AND use_count BETWEEN 0 AND max_uses", name="ck_enrollment_link_uses"),
    )


class EnrollmentRequest(db.Model):
    __tablename__ = "enrollment_requests"
    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.Integer, nullable=False, index=True)
    link_id = db.Column(db.Integer, nullable=False)
    position_id = db.Column(db.Integer, nullable=False)
    browser_hash = db.Column(db.String(64), nullable=False)
    first_name = db.Column(db.String(80), nullable=False)
    last_name = db.Column(db.String(80), nullable=False)
    status = db.Column(db.String(16), nullable=False, default="pending")
    login = db.Column(db.String(64), nullable=True, unique=True)
    activation_deadline = db.Column(db.DateTime(timezone=True))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    __table_args__ = (
        db.ForeignKeyConstraint(["link_id", "organization_id"], ["enrollment_links.id", "enrollment_links.organization_id"], ondelete="CASCADE", name="fk_enrollment_request_link"),
        db.ForeignKeyConstraint(["position_id", "organization_id"], ["council_positions.id", "council_positions.organization_id"], ondelete="CASCADE", name="fk_enrollment_request_position"),
        db.UniqueConstraint("link_id", "browser_hash", name="uq_enrollment_request_browser"),
        db.CheckConstraint("status IN ('pending','approved','rejected','activated')", name="ck_enrollment_request_status"),
    )
