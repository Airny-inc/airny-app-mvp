from __future__ import annotations

from datetime import datetime, timezone

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from extensions import db, login_manager


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    name = db.Column(db.String(255), nullable=True)
    password_hash = db.Column(db.String(255), nullable=True)
    avatar_url = db.Column(db.String(512), nullable=True)
    google_id = db.Column(db.String(255), unique=True, nullable=True, index=True)
    email_verified = db.Column(db.Boolean, default=False, nullable=False)
    onboarding_completed = db.Column(db.Boolean, default=False, nullable=False)
    active_tenant_id = db.Column(
        db.Integer,
        db.ForeignKey("tenants.id", use_alter=True, name="fk_users_active_tenant_id"),
        nullable=True,
    )
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    memberships = db.relationship(
        "Membership", back_populates="user", cascade="all, delete-orphan"
    )
    verification_tokens = db.relationship(
        "EmailVerificationToken",
        back_populates="user",
        cascade="all, delete-orphan",
        order_by="EmailVerificationToken.created_at.desc()",
    )

    def set_password(self, password: str) -> None:
        """Hash and set the user's password."""
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        """Check the user's password against the stored hash."""
        if not self.password_hash:
            return False
        return check_password_hash(self.password_hash, password)

    @property
    def display_name(self) -> str:
        """Return user display name, falling back to email prefix."""
        if self.name and self.name.strip():
            return self.name.strip()
        return self.email.split("@")[0]

    @property
    def auth_provider(self) -> str:
        """Return a string indicating how this user can sign in."""
        has_pwd = bool(self.password_hash)
        has_google = bool(self.google_id)
        if has_pwd and has_google:
            return "Email & Google"
        elif has_google:
            return "Google"
        elif has_pwd:
            return "Email & Password"
        return "None"

    @property
    def current_tenant(self) -> "Tenant | None":
        """Return the user's active tenant verified through Membership."""
        if not self.memberships:
            return None
        if self.active_tenant_id:
            for membership in self.memberships:
                if membership.tenant_id == self.active_tenant_id:
                    return membership.tenant
        return self.memberships[0].tenant

    def __repr__(self) -> str:
        return f"<User {self.email}>"


class EmailVerificationToken(db.Model):
    __tablename__ = "email_verification_tokens"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
    )
    otp_hash = db.Column(db.String(255), nullable=False)
    link_nonce = db.Column(db.String(64), unique=True, nullable=False, index=True)
    expires_at = db.Column(db.DateTime, nullable=False)
    link_expires_at = db.Column(db.DateTime, nullable=True)
    used_at = db.Column(db.DateTime, nullable=True)
    attempts = db.Column(db.Integer, default=0, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    user = db.relationship("User", back_populates="verification_tokens")

    def set_otp(self, otp_code: str) -> None:
        self.otp_hash = generate_password_hash(otp_code)

    def check_otp(self, otp_code: str) -> bool:
        return check_password_hash(self.otp_hash, otp_code.strip())

    def is_used(self) -> bool:
        return self.used_at is not None

    def is_expired(self, now: datetime | None = None) -> bool:
        ref = ensure_utc(now or utcnow())
        exp = ensure_utc(self.expires_at)
        return exp is None or ref >= exp

    def is_link_expired(self, now: datetime | None = None) -> bool:
        ref = ensure_utc(now or utcnow())
        exp = ensure_utc(self.link_expires_at or self.expires_at)
        return exp is None or ref >= exp

    def is_active(self, now: datetime | None = None) -> bool:
        return not self.is_used() and not self.is_expired(now)


class Tenant(db.Model):
    __tablename__ = "tenants"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(160), nullable=False)
    slug = db.Column(db.String(160), unique=True, nullable=False, index=True)
    currency = db.Column(db.String(10), default="USD", nullable=False)
    country = db.Column(db.String(64), default="US", nullable=False)
    timezone = db.Column(db.String(64), default="UTC", nullable=False)
    category = db.Column(db.String(64), default="retail", nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    updated_at = db.Column(
        db.DateTime, default=utcnow, onupdate=utcnow, nullable=False
    )

    memberships = db.relationship(
        "Membership", back_populates="tenant", cascade="all, delete-orphan"
    )
    tenant_extensions = db.relationship(
        "TenantExtension", back_populates="tenant", cascade="all, delete-orphan"
    )
    event_logs = db.relationship(
        "EventExecutionLog",
        back_populates="tenant",
        cascade="all, delete-orphan",
        order_by="EventExecutionLog.created_at.desc()",
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "slug": self.slug,
            "currency": self.currency,
            "country": self.country,
            "timezone": self.timezone,
            "category": self.category,
        }


class Membership(db.Model):
    __tablename__ = "memberships"
    __table_args__ = (
        db.UniqueConstraint("user_id", "tenant_id", name="uq_membership_user_tenant"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
    )
    tenant_id = db.Column(
        db.Integer, db.ForeignKey("tenants.id"), nullable=False, index=True
    )
    role = db.Column(db.String(32), default="owner", nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    user = db.relationship("User", back_populates="memberships")
    tenant = db.relationship("Tenant", back_populates="memberships")


class TenantExtension(db.Model):
    __tablename__ = "tenant_extensions"
    __table_args__ = (
        db.UniqueConstraint(
            "tenant_id", "extension_id", name="uq_tenant_extension_pair"
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    tenant_id = db.Column(
        db.Integer, db.ForeignKey("tenants.id"), nullable=False, index=True
    )
    extension_id = db.Column(db.String(64), nullable=False, index=True)
    enabled = db.Column(db.Boolean, default=False, nullable=False)
    config_json = db.Column(db.JSON, default=dict, nullable=False)
    updated_at = db.Column(
        db.DateTime, default=utcnow, onupdate=utcnow, nullable=False
    )

    tenant = db.relationship("Tenant", back_populates="tenant_extensions")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "tenant_id": self.tenant_id,
            "extension_id": self.extension_id,
            "enabled": self.enabled,
            "config": dict(self.config_json or {}),
        }


class EventExecutionLog(db.Model):
    __tablename__ = "event_execution_logs"

    id = db.Column(db.Integer, primary_key=True)
    tenant_id = db.Column(
        db.Integer, db.ForeignKey("tenants.id"), nullable=False, index=True
    )
    extension_id = db.Column(db.String(64), nullable=False, index=True)
    event_name = db.Column(db.String(128), nullable=False, index=True)
    status = db.Column(db.String(32), nullable=False)
    rule_matches_json = db.Column(db.JSON, default=list, nullable=False)
    result_json = db.Column(db.JSON, default=dict, nullable=False)
    error_message = db.Column(db.Text, nullable=True)
    duration_ms = db.Column(db.Float, default=0.0, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    tenant = db.relationship("Tenant", back_populates="event_logs")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "tenant_id": self.tenant_id,
            "extension_id": self.extension_id,
            "event_name": self.event_name,
            "status": self.status,
            "rule_matches": list(self.rule_matches_json or []),
            "result": dict(self.result_json or {}),
            "error_message": self.error_message,
            "duration_ms": round(self.duration_ms, 3),
            "created_at": ensure_utc(self.created_at).isoformat()
            if self.created_at
            else None,
        }


@login_manager.user_loader
def load_user(user_id: str):
    return db.session.get(User, int(user_id))
