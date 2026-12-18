from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from .registry import ExtensionManifest, ExtensionRegistry

logger = logging.getLogger(__name__)


@dataclass
class ExtensionRunResult:
    extension_id: str
    event_name: str
    status: str  # "success" | "error"
    rule_matches: list[dict[str, Any]] = field(default_factory=list)
    result: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    duration_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "extension_id": self.extension_id,
            "event_name": self.event_name,
            "status": self.status,
            "rule_matches": self.rule_matches,
            "result": self.result,
            "error": self.error,
            "duration_ms": round(self.duration_ms, 3),
        }


@dataclass
class DispatchReport:
    tenant_id: int
    event_name: str
    payload: dict[str, Any]
    runs: list[ExtensionRunResult] = field(default_factory=list)

    @property
    def has_errors(self) -> bool:
        return any(run.status == "error" for run in self.runs)

    @property
    def matched_rules(self) -> list[dict[str, Any]]:
        matches: list[dict[str, Any]] = []
        for run in self.runs:
            for match in run.rule_matches:
                matches.append({"extension_id": run.extension_id, **match})
        return matches

    def to_dict(self) -> dict[str, Any]:
        return {
            "tenant_id": self.tenant_id,
            "event_name": self.event_name,
            "payload": self.payload,
            "has_errors": self.has_errors,
            "runs": [run.to_dict() for run in self.runs],
            "matched_rules": self.matched_rules,
        }


def _resolve_dotted(data: dict[str, Any], path: str) -> Any:
    current: Any = data
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return None
    return current


def _compare(left: Any, op: str, right: Any) -> bool:
    if op == "truthy":
        return bool(left)
    if op == "eq":
        return left == right
    if op == "neq":
        return left != right
    if op == "in":
        return left in (right or [])
    if op == "contains":
        if left is None:
            return False
        return right in left
    if left is None or right is None:
        return False
    try:
        if op == "gt":
            return left > right
        if op == "gte":
            return left >= right
        if op == "lt":
            return left < right
        if op == "lte":
            return left <= right
    except TypeError:
        return False
    return False


def _format_action_message(
    template: str, payload: dict[str, Any], config: dict[str, Any]
) -> str:
    if not template:
        return ""
    safe_ctx: dict[str, Any] = {**payload}
    for k, v in config.items():
        safe_ctx[f"config_{k}"] = v
    try:
        return template.format(**safe_ctx)
    except Exception:
        return template


def evaluate_rules(
    manifest: ExtensionManifest,
    event_name: str,
    payload: dict[str, Any],
    config: dict[str, Any],
) -> list[dict[str, Any]]:
    """Evaluate declarative rules defined in manifest.config_schema.rules."""
    rules = manifest.config_schema.get("rules", []) or []
    matches: list[dict[str, Any]] = []

    for rule in rules:
        if not isinstance(rule, dict):
            continue
        rule_event = rule.get("event")
        if rule_event and rule_event != "*" and rule_event != event_name:
            continue

        # Check config preconditions (e.g. {"auto_alert": true})
        when_config = rule.get("when_config", {}) or {}
        if any(config.get(k) != expected for k, expected in when_config.items()):
            continue

        conditions = rule.get("conditions")
        if conditions is None and "condition" in rule:
            conditions = [rule["condition"]]
        conditions = conditions or []

        all_passed = True
        for cond in conditions:
            field_path = cond.get("field", "")
            op = cond.get("op", "eq")
            left = _resolve_dotted(payload, field_path) if field_path else None
            if "config_key" in cond:
                right = config.get(cond["config_key"])
            else:
                right = cond.get("value")
            if not _compare(left, op, right):
                all_passed = False
                break

        if all_passed:
            action = rule.get("action", {}) or {}
            message = _format_action_message(
                str(action.get("message", "")), payload, config
            )
            matches.append(
                {
                    "rule_id": rule.get("id", "unnamed_rule"),
                    "rule_name": rule.get("name", rule.get("id", "Rule")),
                    "action_type": action.get("type", "log"),
                    "message": message,
                }
            )

    return matches


class EventBus:
    """Tenant-scoped, fault-isolated event & declarative rule bus."""

    def __init__(self) -> None:
        self._registry: ExtensionRegistry | None = None
        self._get_enabled_extensions: (
            Callable[[int], dict[str, dict[str, Any]]] | None
        ) = None
        self._log_execution: Callable[[int, ExtensionRunResult], None] | None = None

    def configure(
        self,
        *,
        registry: ExtensionRegistry,
        get_enabled_extensions: Callable[[int], dict[str, dict[str, Any]]],
        log_execution: Callable[[int, ExtensionRunResult], None] | None = None,
    ) -> None:
        self._registry = registry
        self._get_enabled_extensions = get_enabled_extensions
        self._log_execution = log_execution

    def dispatch(
        self,
        tenant_id: int,
        event_name: str,
        payload: dict[str, Any] | None = None,
    ) -> DispatchReport:
        event_payload = dict(payload or {})
        report = DispatchReport(
            tenant_id=tenant_id, event_name=event_name, payload=event_payload
        )

        if self._registry is None or self._get_enabled_extensions is None:
            logger.warning(
                "EventBus.dispatch('%s') called before bus was configured.", event_name
            )
            return report

        enabled_map = self._get_enabled_extensions(tenant_id)
        if not enabled_map:
            return report

        candidates = self._registry.for_event(event_name)
        for manifest in candidates:
            if manifest.id not in enabled_map:
                continue

            saved_cfg = enabled_map[manifest.id] or {}
            effective_cfg = {**manifest.default_config(), **saved_cfg}
            start = time.perf_counter()

            try:
                rule_matches = evaluate_rules(
                    manifest, event_name, event_payload, effective_cfg
                )
                handler_result: dict[str, Any] = {}
                module = self._registry.get_module(manifest.id)
                if module is not None and hasattr(module, "on_event"):
                    res = module.on_event(
                        event_name=event_name,
                        payload=event_payload,
                        config=effective_cfg,
                        context={
                            "tenant_id": tenant_id,
                            "rule_matches": rule_matches,
                        },
                    )
                    if isinstance(res, dict):
                        handler_result = res
                    elif res is not None:
                        handler_result = {"output": res}

                elapsed_ms = (time.perf_counter() - start) * 1000.0
                run = ExtensionRunResult(
                    extension_id=manifest.id,
                    event_name=event_name,
                    status="success",
                    rule_matches=rule_matches,
                    result=handler_result,
                    duration_ms=elapsed_ms,
                )
            except Exception as exc:
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                logger.exception(
                    "Isolated extension error in '%s' for tenant %s on '%s': %s",
                    manifest.id,
                    tenant_id,
                    event_name,
                    exc,
                )
                run = ExtensionRunResult(
                    extension_id=manifest.id,
                    event_name=event_name,
                    status="error",
                    error=str(exc),
                    duration_ms=elapsed_ms,
                )

            report.runs.append(run)
            if self._log_execution is not None:
                try:
                    self._log_execution(tenant_id, run)
                except Exception:
                    logger.exception("Failed to persist EventExecutionLog.")

        return report
