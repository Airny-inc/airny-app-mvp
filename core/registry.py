from __future__ import annotations

import importlib.util
import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

logger = logging.getLogger(__name__)

VALID_SLOTS = frozenset(
    {
        "nav.sidebar",
        "dashboard.kpi",
        "dashboard.widgets",
        "order.detail.panel",
        "extension.settings",
    }
)

_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
_VERSION_PATTERN = re.compile(r"^\d+\.\d+\.\d+(?:[-+][A-Za-z0-9_.-]+)?$")


class ManifestValidationError(ValueError):
    """Raised when an extension manifest fails schema or field validation."""


@dataclass(frozen=True)
class ExtensionManifest:
    id: str
    name: str
    version: str
    description: str
    slots: dict[str, dict[str, Any]]
    subscribed_events: list[str]
    config_schema: dict[str, Any]
    path: Path
    entrypoint: str | None = None
    category: str = "general"
    starter: bool = False
    raw: dict[str, Any] = field(default_factory=dict)

    def default_config(self) -> dict[str, Any]:
        """Extract default configuration values from config_schema.properties."""
        props = self.config_schema.get("properties", {})
        defaults: dict[str, Any] = {}
        for key, spec in props.items():
            if "default" in spec:
                defaults[key] = spec["default"]
            elif spec.get("type") == "boolean":
                defaults[key] = False
            elif spec.get("type") == "integer":
                defaults[key] = 0
            elif spec.get("type") == "number":
                defaults[key] = 0.0
            else:
                defaults[key] = ""
        return defaults

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "version": self.version,
            "description": self.description,
            "slots": self.slots,
            "subscribed_events": list(self.subscribed_events),
            "config_schema": self.config_schema,
            "category": self.category,
            "starter": self.starter,
        }


def _normalize_slots(raw_slots: Any) -> dict[str, dict[str, Any]]:
    if isinstance(raw_slots, list):
        normalized: dict[str, dict[str, Any]] = {}
        for slot_name in raw_slots:
            if not isinstance(slot_name, str) or slot_name not in VALID_SLOTS:
                raise ManifestValidationError(
                    f"Invalid slot '{slot_name}'. Allowed slots: {sorted(VALID_SLOTS)}"
                )
            normalized[slot_name] = {}
        return normalized

    if isinstance(raw_slots, dict):
        normalized = {}
        for slot_name, meta in raw_slots.items():
            if not isinstance(slot_name, str) or slot_name not in VALID_SLOTS:
                raise ManifestValidationError(
                    f"Invalid slot '{slot_name}'. Allowed slots: {sorted(VALID_SLOTS)}"
                )
            if meta is None:
                normalized[slot_name] = {}
            elif isinstance(meta, dict):
                normalized[slot_name] = dict(meta)
            else:
                raise ManifestValidationError(
                    f"Slot '{slot_name}' metadata must be an object or null."
                )
        return normalized

    raise ManifestValidationError("'slots' must be a list or object of valid slot names.")


def _validate_config_schema(schema: Any) -> dict[str, Any]:
    if not isinstance(schema, dict):
        raise ManifestValidationError("'config_schema' must be an object.")

    props = schema.get("properties", {})
    if not isinstance(props, dict):
        raise ManifestValidationError("'config_schema.properties' must be an object.")

    allowed_types = {"string", "integer", "number", "boolean"}
    for prop_name, spec in props.items():
        if not isinstance(prop_name, str) or not prop_name:
            raise ManifestValidationError("Config property name must be a non-empty string.")
        if not isinstance(spec, dict):
            raise ManifestValidationError(
                f"Config property '{prop_name}' must be an object."
            )
        prop_type = spec.get("type")
        if prop_type not in allowed_types:
            raise ManifestValidationError(
                f"Config property '{prop_name}' has invalid type '{prop_type}'. "
                f"Allowed: {sorted(allowed_types)}"
            )
        if "enum" in spec and not isinstance(spec["enum"], list):
            raise ManifestValidationError(
                f"Config property '{prop_name}' enum must be a list."
            )

    rules = schema.get("rules", [])
    if rules is not None and not isinstance(rules, list):
        raise ManifestValidationError("'config_schema.rules' must be a list.")

    return dict(schema)


def validate_manifest(
    data: dict[str, Any], *, expected_id: str | None = None, path: Path | None = None
) -> ExtensionManifest:
    if not isinstance(data, dict):
        raise ManifestValidationError("Manifest JSON root must be an object.")

    required_fields = (
        "id",
        "name",
        "version",
        "description",
        "slots",
        "subscribed_events",
        "config_schema",
    )
    missing = [field for field in required_fields if field not in data]
    if missing:
        raise ManifestValidationError(
            f"Manifest missing required fields: {', '.join(missing)}"
        )

    ext_id = data["id"]
    if not isinstance(ext_id, str) or not _ID_PATTERN.match(ext_id):
        raise ManifestValidationError(
            f"Invalid extension id '{ext_id}'. Must match {_ID_PATTERN.pattern}"
        )
    if expected_id and ext_id != expected_id:
        raise ManifestValidationError(
            f"Manifest id '{ext_id}' does not match directory name '{expected_id}'."
        )

    name = data["name"]
    if not isinstance(name, str) or not name.strip():
        raise ManifestValidationError("'name' must be a non-empty string.")

    version = data["version"]
    if not isinstance(version, str) or not _VERSION_PATTERN.match(version):
        raise ManifestValidationError(
            f"Invalid version '{version}'. Expected semantic version like '1.0.0'."
        )

    description = data["description"]
    if not isinstance(description, str) or not description.strip():
        raise ManifestValidationError("'description' must be a non-empty string.")

    slots = _normalize_slots(data["slots"])

    subscribed_events = data["subscribed_events"]
    if not isinstance(subscribed_events, list) or not all(
        isinstance(ev, str) and ev.strip() for ev in subscribed_events
    ):
        raise ManifestValidationError(
            "'subscribed_events' must be a list of non-empty event names."
        )

    config_schema = _validate_config_schema(data["config_schema"])

    return ExtensionManifest(
        id=ext_id,
        name=name.strip(),
        version=version.strip(),
        description=description.strip(),
        slots=slots,
        subscribed_events=[ev.strip() for ev in subscribed_events],
        config_schema=config_schema,
        path=path or Path("."),
        entrypoint=data.get("entrypoint"),
        category=str(data.get("category", "general")),
        starter=bool(data.get("starter", False)),
        raw=dict(data),
    )


def validate_config_values(
    manifest: ExtensionManifest, incoming: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, str]]:
    """Validate and coerce extension config values against manifest.config_schema.

    Returns (validated_config, errors_by_field).
    """
    if not isinstance(incoming, dict):
        return {}, {"_schema": "Configuration payload must be a JSON object."}

    schema = manifest.config_schema
    props: dict[str, dict[str, Any]] = schema.get("properties", {})
    required_keys = set(schema.get("required", []))
    validated: dict[str, Any] = {}
    errors: dict[str, str] = {}

    for key, spec in props.items():
        if key not in incoming or incoming[key] is None or incoming[key] == "":
            if key in required_keys and "default" not in spec:
                errors[key] = f"{spec.get('title', key)} is required."
                continue
            if "default" in spec:
                validated[key] = spec["default"]
            elif spec.get("type") == "boolean":
                validated[key] = bool(incoming.get(key, False))
            else:
                validated[key] = "" if spec.get("type") == "string" else 0
            continue

        raw_val = incoming[key]
        prop_type = spec.get("type")

        if prop_type == "boolean":
            if isinstance(raw_val, bool):
                val: Any = raw_val
            elif isinstance(raw_val, str) and raw_val.lower() in {"true", "1", "yes", "on"}:
                val = True
            elif isinstance(raw_val, str) and raw_val.lower() in {"false", "0", "no", "off"}:
                val = False
            else:
                errors[key] = f"{spec.get('title', key)} must be a boolean."
                continue
        elif prop_type == "integer":
            try:
                if isinstance(raw_val, bool):
                    raise ValueError("bool is not int")
                val = int(raw_val)
            except (TypeError, ValueError):
                errors[key] = f"{spec.get('title', key)} must be an integer."
                continue
        elif prop_type == "number":
            try:
                if isinstance(raw_val, bool):
                    raise ValueError("bool is not number")
                val = float(raw_val)
            except (TypeError, ValueError):
                errors[key] = f"{spec.get('title', key)} must be a number."
                continue
        else:
            val = str(raw_val).strip()

        if prop_type in {"integer", "number"}:
            if "minimum" in spec and val < spec["minimum"]:
                errors[key] = (
                    f"{spec.get('title', key)} must be at least {spec['minimum']}."
                )
                continue
            if "maximum" in spec and val > spec["maximum"]:
                errors[key] = (
                    f"{spec.get('title', key)} must be at most {spec['maximum']}."
                )
                continue

        if "enum" in spec and val not in spec["enum"]:
            errors[key] = (
                f"{spec.get('title', key)} must be one of: {', '.join(map(str, spec['enum']))}."
            )
            continue

        if prop_type == "string" and "maxLength" in spec and len(val) > spec["maxLength"]:
            errors[key] = (
                f"{spec.get('title', key)} must be at most {spec['maxLength']} characters."
            )
            continue

        validated[key] = val

    return validated, errors


class ExtensionRegistry:
    """Discovers, validates, and caches manifest-driven Airny extensions."""

    def __init__(self) -> None:
        self._manifests: dict[str, ExtensionManifest] = {}
        self._modules: dict[str, ModuleType | None] = {}
        self._errors: dict[str, str] = {}
        self._root_dir: Path | None = None

    @property
    def errors(self) -> dict[str, str]:
        return dict(self._errors)

    def clear(self) -> None:
        self._manifests.clear()
        self._modules.clear()
        self._errors.clear()

    def discover(self, root_dir: str | Path, *, strict: bool = False) -> list[ExtensionManifest]:
        """Scan root_dir/<ext_id>/manifest.json and validate all manifests."""
        self.clear()
        base = Path(root_dir)
        self._root_dir = base

        if not base.exists() or not base.is_dir():
            logger.info("Extensions directory %s does not exist; skipping discovery.", base)
            return []

        for entry in sorted(base.iterdir(), key=lambda p: p.name):
            if not entry.is_dir() or entry.name.startswith((".", "__")):
                continue

            manifest_file = entry / "manifest.json"
            if not manifest_file.exists():
                continue

            try:
                raw_data = json.loads(manifest_file.read_text(encoding="utf-8"))
                manifest = validate_manifest(
                    raw_data, expected_id=entry.name, path=entry
                )
                self._manifests[manifest.id] = manifest
                self._modules[manifest.id] = self._load_module(manifest)
            except Exception as exc:
                self._errors[entry.name] = str(exc)
                logger.warning(
                    "Failed to load extension '%s': %s", entry.name, exc
                )
                if strict:
                    raise

        return self.list_all()

    def _load_module(self, manifest: ExtensionManifest) -> ModuleType | None:
        module_rel = manifest.entrypoint or "extension.py"
        module_path = manifest.path / module_rel
        if not module_path.exists():
            return None

        spec = importlib.util.spec_from_file_location(
            f"airny_ext_{manifest.id}", module_path
        )
        if spec is None or spec.loader is None:
            return None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def register_manifest(
        self, manifest: ExtensionManifest, module: ModuleType | None = None
    ) -> None:
        """Programmatically register an extension (useful for unit tests)."""
        self._manifests[manifest.id] = manifest
        self._modules[manifest.id] = module

    def get(self, extension_id: str) -> ExtensionManifest | None:
        return self._manifests.get(extension_id)

    def get_module(self, extension_id: str) -> ModuleType | None:
        return self._modules.get(extension_id)

    def list_all(self) -> list[ExtensionManifest]:
        return list(self._manifests.values())

    def for_event(self, event_name: str) -> list[ExtensionManifest]:
        return [
            m
            for m in self._manifests.values()
            if event_name in m.subscribed_events or "*" in m.subscribed_events
        ]

    def for_slot(self, slot_name: str) -> list[ExtensionManifest]:
        if slot_name not in VALID_SLOTS:
            return []
        return [m for m in self._manifests.values() if slot_name in m.slots]

    def resolve_slot_items(
        self,
        slot_name: str,
        tenant: Any,
        enabled_extensions: dict[str, dict[str, Any]],
        context: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Build fault-isolated UI slot items for a tenant's enabled extensions."""
        if slot_name not in VALID_SLOTS:
            return []

        items: list[dict[str, Any]] = []
        extra_context = context or {}

        for manifest in self.for_slot(slot_name):
            if manifest.id not in enabled_extensions:
                continue

            saved_config = enabled_extensions[manifest.id] or {}
            effective_config = {**manifest.default_config(), **saved_config}
            slot_meta = manifest.slots.get(slot_name, {})

            try:
                module = self.get_module(manifest.id)
                resolved: dict[str, Any] = {}
                if module is not None and hasattr(module, "render_slot"):
                    custom = module.render_slot(
                        slot_name=slot_name,
                        tenant=tenant,
                        config=effective_config,
                        context=extra_context,
                    )
                    if isinstance(custom, dict):
                        resolved = custom
                    elif custom is not None:
                        resolved = {"body": str(custom)}

                items.append(
                    {
                        "extension_id": manifest.id,
                        "extension_name": manifest.name,
                        "version": manifest.version,
                        "slot": slot_name,
                        "order": resolved.get("order", slot_meta.get("order", 100)),
                        "title": resolved.get(
                            "title", slot_meta.get("title", manifest.name)
                        ),
                        "subtitle": resolved.get(
                            "subtitle", slot_meta.get("subtitle", "")
                        ),
                        "value": resolved.get("value"),
                        "badge": resolved.get("badge", slot_meta.get("badge")),
                        "href": resolved.get("href", slot_meta.get("href")),
                        "body": resolved.get("body", slot_meta.get("description", "")),
                        "items": resolved.get("items", []),
                        "template": resolved.get(
                            "template", slot_meta.get("template")
                        ),
                        "config": effective_config,
                        "error": None,
                    }
                )
            except Exception as exc:
                logger.exception(
                    "Slot '%s' failed for extension '%s': %s",
                    slot_name,
                    manifest.id,
                    exc,
                )
                items.append(
                    {
                        "extension_id": manifest.id,
                        "extension_name": manifest.name,
                        "version": manifest.version,
                        "slot": slot_name,
                        "order": slot_meta.get("order", 999),
                        "title": slot_meta.get("title", manifest.name),
                        "subtitle": "Extension rendering isolated",
                        "value": None,
                        "badge": "Error",
                        "href": None,
                        "body": "",
                        "items": [],
                        "template": None,
                        "config": effective_config,
                        "error": str(exc),
                    }
                )

        items.sort(key=lambda item: item.get("order", 100))
        return items
