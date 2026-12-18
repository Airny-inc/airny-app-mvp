from pathlib import Path

from flask import Flask, render_template
from flask_login import current_user, login_required
from sqlalchemy import inspect, text

import models  # pyright: ignore[reportUnusedImport]  # noqa: F401
from config import Config
from core.events import ExtensionRunResult
from endpoints import api_bp, auth_bp
from extensions import (
    db,
    login_manager,
    migrate,
    oauth,
)
from models import EventExecutionLog


def _persist_event_log(tenant_id: int, run: ExtensionRunResult) -> None:
    log_row = EventExecutionLog(
        tenant_id=tenant_id,
        extension_id=run.extension_id,
        event_name=run.event_name,
        status=run.status,
        rule_matches_json=run.rule_matches,
        result_json=run.result,
        error_message=run.error,
        duration_ms=run.duration_ms,
    )
    db.session.add(log_row)
    db.session.commit()


def _ensure_legacy_user_columns() -> None:
    """Safely add new columns to existing SQLite tables if missing."""
    inspector = inspect(db.engine)
    table_names = set(inspector.get_table_names())
    alter_statements = []

    if "users" in table_names:
        existing = {col["name"] for col in inspector.get_columns("users")}
        if "email_verified" not in existing:
            alter_statements.append(
                "ALTER TABLE users ADD COLUMN email_verified BOOLEAN NOT NULL DEFAULT 0"
            )
        if "onboarding_completed" not in existing:
            alter_statements.append(
                "ALTER TABLE users ADD COLUMN onboarding_completed BOOLEAN NOT NULL DEFAULT 0"
            )
        if "active_tenant_id" not in existing:
            alter_statements.append(
                "ALTER TABLE users ADD COLUMN active_tenant_id INTEGER"
            )

    if "email_verification_tokens" in table_names:
        existing_tok = {
            col["name"] for col in inspector.get_columns("email_verification_tokens")
        }
        if "link_expires_at" not in existing_tok:
            alter_statements.append(
                "ALTER TABLE email_verification_tokens ADD COLUMN link_expires_at DATETIME"
            )

    if alter_statements:
        with db.engine.begin() as conn:
            for stmt in alter_statements:
                conn.execute(text(stmt))


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)

    # Ensure instance directory exists for SQLite
    instance_path = Path(app.instance_path)
    instance_path.mkdir(parents=True, exist_ok=True)

    # Initialize extensions
    db.init_app(app)
    migrate.init_app(app, db)
    

    login_manager.init_app(app)
    login_manager.login_view = "auth.login"  # pyright: ignore[reportAttributeAccessIssue]
    login_manager.login_message = "Please sign in to access this page."
    login_manager.login_message_category = "warning"

    oauth.init_app(app)
    oauth.register(
        name="google",
        client_id=app.config.get("GOOGLE_CLIENT_ID"),
        client_secret=app.config.get("GOOGLE_CLIENT_SECRET"),
        server_metadata_url=app.config.get("GOOGLE_DISCOVERY_URL"),
        client_kwargs={"scope": "openid email profile"},
    )

    # Discover manifest-driven extensions and wire the event bus

    # Register blueprints
    app.register_blueprint(api_bp)
    app.register_blueprint(auth_bp)

    # Create tables if they do not exist and sync legacy columns
    with app.app_context():
        db.create_all()
        _ensure_legacy_user_columns()

    @app.get("/profile")
    @login_required
    def profile():
        return render_template("auth/profile.html", user=current_user)


    return app


app = create_app()
