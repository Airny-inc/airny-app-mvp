from __future__ import annotations

import re
import secrets
from functools import wraps
from typing import Any

from flask import (
    Blueprint,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required

from core.registry import VALID_SLOTS, validate_config_values
from extensions import db, event_bus, extension_registry, mail
from models import (
    EventExecutionLog,
    Membership,
    Tenant,
    TenantExtension,
)

from .forms import OnboardingForm

api_bp = Blueprint("api", __name__)


def _slugify(value: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-") or "workspace"
    candidate = base[:120]
    if not Tenant.query.filter_by(slug=candidate).first():
        return candidate
    return f"{candidate[:110]}-{secrets.token_hex(3)}"


def _require_tenant_for_user() -> Tenant | None:
    if not current_user.is_authenticated:
        return None
    return current_user.current_tenant


def onboarding_required(view):
    """Gate dashboard & tenant routes behind onboarding_completed=True."""

    @wraps(view)
    def wrapped(*args, **kwargs):
        if not current_user.is_authenticated:
            return redirect(url_for("auth.login"))
        if not current_user.onboarding_completed or not current_user.current_tenant:
            return redirect(url_for("api.onboarding"))
        return view(*args, **kwargs)

    return wrapped


def get_enabled_extensions_map(tenant_id: int) -> dict[str, dict[str, Any]]:
    rows = TenantExtension.query.filter_by(tenant_id=tenant_id, enabled=True).all()
    return {row.extension_id: dict(row.config_json or {}) for row in rows}


def _build_dashboard_context(tenant: Tenant) -> dict[str, Any]:
    enabled_map = get_enabled_extensions_map(tenant.id)
    sample_order = {
        "order_id": "1042",
        "sku": "SKU-209",
        "amount": 145.0,
        "remaining_stock": 8,
    }
    slot_context = {"sample_order": sample_order}
    slots = {
        slot_name: extension_registry.resolve_slot_items(
            slot_name, tenant, enabled_map, context=slot_context
        )
        for slot_name in sorted(VALID_SLOTS)
    }

    tenant_rows = {
        row.extension_id: row
        for row in TenantExtension.query.filter_by(tenant_id=tenant.id).all()
    }
    extension_cards = []
    for manifest in extension_registry.list_all():
        te = tenant_rows.get(manifest.id)
        effective_cfg = {
            **manifest.default_config(),
            **(dict(te.config_json) if te and te.config_json else {}),
        }
        extension_cards.append(
            {
                "id": manifest.id,
                "name": manifest.name,
                "version": manifest.version,
                "description": manifest.description,
                "category": manifest.category,
                "starter": manifest.starter,
                "slots": list(manifest.slots.keys()),
                "subscribed_events": list(manifest.subscribed_events),
                "config_schema": manifest.config_schema,
                "enabled": bool(te.enabled) if te else False,
                "config": effective_cfg,
            }
        )

    recent_logs = (
        EventExecutionLog.query.filter_by(tenant_id=tenant.id)
        .order_by(EventExecutionLog.created_at.desc())
        .limit(15)
        .all()
    )

    return {
        "tenant": tenant,
        "slots": slots,
        "extensions_list": extension_cards,
        "recent_logs": [log.to_dict() for log in recent_logs],
        "sample_order": sample_order,
        "discovery_errors": extension_registry.errors,
    }


@api_bp.get("/")
def read_root():
    if current_user.is_authenticated:
        if not current_user.onboarding_completed or not current_user.current_tenant:
            return redirect(url_for("api.onboarding"))
        ctx = _build_dashboard_context(current_user.current_tenant)
        return render_template("dashboard.html", **ctx)

    return redirect(url_for("auth.login"))


@api_bp.get("/dashboard")
@login_required
@onboarding_required
def dashboard():
    tenant = _require_tenant_for_user()
    ctx = _build_dashboard_context(tenant)
    return render_template("dashboard.html", **ctx)


@api_bp.route("/onboarding", methods=["GET", "POST"])
@login_required
def onboarding():
    if current_user.onboarding_completed and current_user.current_tenant:
        if request.is_json:
            return jsonify(
                {
                    "ok": True,
                    "redirect_url": url_for("api.dashboard"),
                    "tenant": current_user.current_tenant.to_dict(),
                }
            )
        return redirect(url_for("api.dashboard"))

    form = OnboardingForm()
    available_extensions = [m.to_dict() for m in extension_registry.list_all()]

    if request.method == "POST":
        if request.is_json:
            raw_payload = request.get_json(silent=True)
            if not isinstance(raw_payload, dict):
                return jsonify({"ok": False, "error": "Expected a JSON object."}), 400
            payload = raw_payload
            business_name = str(payload.get("business_name", "")).strip()
            currency = str(payload.get("currency", "USD")).strip().upper() or "USD"
            country = str(payload.get("country", "US")).strip().upper() or "US"
            timezone_val = str(payload.get("timezone", "UTC")).strip() or "UTC"
            category = str(payload.get("category", "retail")).strip() or "retail"
            starter_extensions = payload.get("starter_extensions") or []
            if not isinstance(starter_extensions, list):
                starter_extensions = []
        else:
            if not form.validate_on_submit():
                return render_template(
                    "onboarding.html",
                    form=form,
                    available_extensions=available_extensions,
                )
            business_name = form.business_name.data.strip()
            currency = form.currency.data
            country = form.country.data
            timezone_val = form.timezone.data
            category = form.category.data
            starter_extensions = request.form.getlist("starter_extensions")

        if len(business_name) < 2:
            err_msg = "Business name must be at least 2 characters long."
            if request.is_json:
                return jsonify({"ok": False, "error": err_msg}), 400
            flash(err_msg, "danger")
            return render_template(
                "onboarding.html",
                form=form,
                available_extensions=available_extensions,
            )

        selected_ids = {
            str(ext_id)
            for ext_id in starter_extensions
            if extension_registry.get(str(ext_id)) is not None
        }

        tenant = Tenant(
            name=business_name,
            slug=_slugify(business_name),
            currency=currency[:10],
            country=country[:64],
            timezone=timezone_val[:64],
            category=category[:64],
        )
        db.session.add(tenant)
        db.session.flush()

        membership = Membership(
            user_id=current_user.id,
            tenant_id=tenant.id,
            role="owner",
        )
        db.session.add(membership)

        for manifest in extension_registry.list_all():
            te = TenantExtension(
                tenant_id=tenant.id,
                extension_id=manifest.id,
                enabled=(manifest.id in selected_ids),
                config_json=manifest.default_config(),
            )
            db.session.add(te)

        mail.send_welcome_email(current_user.email, tenant.name)

        current_user.active_tenant_id = tenant.id
        current_user.onboarding_completed = True
        db.session.commit()

        

        event_bus.dispatch(
            tenant.id,
            "tenant.onboarded",
            {
                "tenant_id": tenant.id,
                "tenant_name": tenant.name,
                "currency": tenant.currency,
                "category": tenant.category,
                "starter_extensions": sorted(selected_ids),
            },
        )

        if request.is_json:
            return jsonify(
                {
                    "ok": True,
                    "redirect_url": url_for("api.dashboard"),
                    "tenant": tenant.to_dict(),
                }
            )

        flash(f"Workspace '{tenant.name}' is ready!", "success")
        return redirect(url_for("api.dashboard"))

    return render_template(
        "onboarding.html",
        form=form,
        available_extensions=available_extensions,
    )



