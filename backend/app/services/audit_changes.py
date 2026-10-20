"""Which item a staff change touched, and what about it changed.

The backstop middleware names an action from its path alone ("Updated a
service category"), which is safe -- it never reads a request body, where
passwords and residents' details travel -- but leaves a records custodian
unable to say which category, or what about it. This fills that in without
reading the body either: it snapshots the item from the database before the
request and again after, and describes the difference.

What a difference may say is decided per field:

    VALUE    the old and new values ("Name: Potholes -> Pothole"), for fields
             that are labels and switches, never personal or secret
    CHANGED  only that it changed ("Description changed"), for free text,
             addresses, contact details and large structures

Personal fields (a staff member's email, name, phone) are CHANGED, so this
table, which is exported and handed over on request, never carries them.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

VALUE = "value"
CHANGED = "changed"
MAX_VALUE = 80


@dataclass(frozen=True)
class Field:
    attr: str
    label: str
    mode: str = VALUE
    # Turns a stored value into what a person reads, e.g. a department id
    # into its name. Given the session so it can look things up.
    resolve: Optional[str] = None


@dataclass(frozen=True)
class Entity:
    kind: str                 # stable id for the target, e.g. "service_category"
    noun: str                 # "service category"
    model: str                # app.models class name
    name_attr: str
    collection: str           # "/api/services"
    fields: Tuple[Field, ...]
    singleton: bool = False   # one row, no id in the path (system settings)
    creates: Tuple[str, ...] = ("",)   # suffixes under collection that create one


SERVICE = Entity(
    "service_category", "service category", "ServiceDefinition", "service_name", "/api/services",
    (
        Field("service_name", "Name"),
        Field("service_code", "Code"),
        Field("description", "Description", CHANGED),
        Field("is_active", "Active"),
        Field("hidden_from_public", "Hidden from the public map"),
        Field("assigned_department_id", "Department", resolve="department"),
        Field("routing_mode", "Routing"),
        Field("routing_config", "Routing rules", CHANGED),
        Field("location_mode", "Location"),
        Field("sla_hours", "Target response time (hours)"),
        Field("icon", "Icon", CHANGED),
        Field("translations", "Translations", CHANGED),
    ),
)

DEPARTMENT = Entity(
    "department", "department", "Department", "name", "/api/departments",
    (
        Field("name", "Name"),
        Field("description", "Description", CHANGED),
        Field("routing_email", "Routing email", CHANGED),
        Field("is_active", "Active"),
        Field("translations", "Translations", CHANGED),
    ),
)

MAP_LAYER = Entity(
    "map_layer", "map layer", "MapLayer", "name", "/api/map-layers",
    (
        Field("name", "Name"),
        Field("description", "Description", CHANGED),
        Field("is_active", "Active"),
        Field("visible_on_map", "Shown on the staff map"),
        Field("show_on_resident_portal", "Shown to residents"),
        Field("service_codes", "Staff categories", CHANGED),
        Field("resident_service_codes", "Resident categories", CHANGED),
        Field("routing_mode", "Routing"),
        Field("routing_config", "Routing rules", CHANGED),
        Field("fill_color", "Fill colour"),
        Field("stroke_color", "Outline colour"),
        Field("fill_opacity", "Fill opacity"),
        Field("stroke_width", "Outline width"),
        Field("label_property", "Label field"),
        Field("feature_id_property", "ID field"),
        Field("staff_properties", "Fields shown to staff", CHANGED),
        Field("source_sync", "ArcGIS auto-sync", CHANGED),
        Field("geojson", "Shapes", CHANGED),
    ),
    creates=("", "/polygon", "/points"),
)

STAFF_ACCOUNT = Entity(
    "staff_account", "staff account", "User", "username", "/api/users",
    (
        Field("username", "Username"),
        Field("full_name", "Name", CHANGED),
        Field("email", "Email", CHANGED),
        Field("phone", "Phone", CHANGED),
        Field("role", "Role"),
        Field("is_active", "Active"),
        Field("departments", "Departments", resolve="user_departments"),
        Field("notification_preferences", "Notification settings", CHANGED),
    ),
    # Creating and deleting an account are recorded by their own handlers,
    # with the names; only edits come through here.
    creates=(),
)

SYSTEM_SETTINGS = Entity(
    "system_settings", "system settings", "SystemSettings", "township_name", "/api/system/settings",
    (
        Field("township_name", "Municipality name"),
        Field("hero_text", "Welcome line", CHANGED),
        Field("primary_color", "Primary colour"),
        Field("logo_url", "Logo", CHANGED),
        Field("favicon_url", "Favicon", CHANGED),
        Field("custom_domain", "Custom domain"),
        Field("modules", "Feature modules", resolve="switches"),
        Field("capability_switches", "Optional services", resolve="switches"),
        Field("research_packs", "Research field packs", CHANGED),
        Field("platform_feedback_email", "Feedback email", CHANGED),
        Field("township_boundary", "Town boundary", CHANGED),
        Field("social_links", "Social links", CHANGED),
        Field("privacy_policy", "Privacy policy", CHANGED),
        Field("terms_of_service", "Terms of service", CHANGED),
        Field("accessibility_statement", "Accessibility statement", CHANGED),
        Field("retention_days", "Retention period (days)"),
        Field("retention_mode", "Retention mode"),
        Field("retention_scrub_fields", "Fields cleared at retention", CHANGED),
        Field("public_archive_days", "Remove closed reports from the public map after (days)"),
        Field("timezone", "Time zone"),
        Field("legal_hold", "Legal hold", CHANGED),
        Field("translations", "Translations", CHANGED),
    ),
    singleton=True,
    creates=(),
)

ENTITIES: Sequence[Entity] = (SERVICE, DEPARTMENT, MAP_LAYER, STAFF_ACCOUNT, SYSTEM_SETTINGS)

_ID_TAIL = r"/(\d+)(?:/toggle)?$"


@dataclass(frozen=True)
class Target:
    entity: Entity
    op: str                     # "create" | "update" | "delete"
    item_id: Optional[int] = None


def match(method: str, path: str) -> Optional[Target]:
    """The item a request changes, if it is one this module can describe."""
    method = method.upper()
    path = (path or "").rstrip("/") or "/"
    for e in ENTITIES:
        if e.singleton:
            if path == e.collection and method in ("POST", "PUT", "PATCH"):
                return Target(e, "update")
            continue
        if method == "POST" and any(path == e.collection + c for c in e.creates):
            return Target(e, "create")
        m = re.fullmatch(re.escape(e.collection) + _ID_TAIL, path)
        if m and method in ("PUT", "PATCH"):
            return Target(e, "update", int(m.group(1)))
        if m and method == "DELETE" and e is not STAFF_ACCOUNT:
            return Target(e, "delete", int(m.group(1)))
    return None


# ------------------------------------------------------------------ snapshots

def _model(name: str):
    from app import models
    return getattr(models, name)


async def snapshot(db, entity: Entity, item_id: Optional[int]) -> Optional[Dict[str, Any]]:
    """The described fields of one item, resolved for reading, or None."""
    from sqlalchemy import select

    model = _model(entity.model)
    query = select(model).order_by(model.id).limit(1) if entity.singleton else \
        select(model).where(model.id == item_id)
    row = (await db.execute(query)).scalar_one_or_none()
    if row is None:
        return None
    snap: Dict[str, Any] = {"__id": row.id, "__name": getattr(row, entity.name_attr, None)}
    for f in entity.fields:
        if f.resolve == "user_departments":
            snap[f.attr] = await _user_departments(db, row.id)
        else:
            snap[f.attr] = await _resolve(db, f, getattr(row, f.attr, None))
    return snap


async def _user_departments(db, user_id: int) -> List[str]:
    from sqlalchemy import select
    from app.models import Department, user_departments
    rows = (await db.execute(
        select(Department.name).join(user_departments, user_departments.c.department_id == Department.id)
        .where(user_departments.c.user_id == user_id))).scalars().all()
    return sorted(str(n) for n in rows)


async def _resolve(db, f: Field, value: Any) -> Any:
    if f.resolve == "department" and value is not None:
        from sqlalchemy import select
        from app.models import Department
        name = (await db.execute(select(Department.name).where(Department.id == value))).scalar_one_or_none()
        return name or f"#{value}"
    if f.mode == CHANGED:
        # Only whether it changed matters: keep a fingerprint, not the value.
        return _fingerprint(value)
    return value


def _fingerprint(value: Any) -> Optional[str]:
    if value is None or value == "" or value == [] or value == {}:
        return None
    raw = json.dumps(value, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


# ------------------------------------------------------------------ the diff

def _show(value: Any) -> str:
    if value is None or value == "":
        return "(none)"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (list, tuple)):
        return ", ".join(str(v) for v in value) or "(none)"
    text = str(value).strip()
    return text if len(text) <= MAX_VALUE else text[: MAX_VALUE - 1] + "…"


def _humanize(key: str) -> str:
    return str(key).replace("_", " ").strip().capitalize()


def _on_off(value: Any) -> str:
    return "On" if value else "Off"


def describe_changes(entity: Entity, before: Optional[Dict[str, Any]],
                     after: Optional[Dict[str, Any]]) -> List[str]:
    """One line per changed field, in the entity's field order."""
    if not before or not after:
        return []
    lines: List[str] = []
    for f in entity.fields:
        old, new = before.get(f.attr), after.get(f.attr)
        if old == new:
            continue
        if f.resolve == "switches" and isinstance(old or {}, dict) and isinstance(new or {}, dict):
            old, new = old or {}, new or {}
            for key in sorted(set(old) | set(new)):
                if bool(old.get(key)) != bool(new.get(key)):
                    lines.append(f"{f.label}: {_humanize(key)} {_on_off(old.get(key))} → {_on_off(new.get(key))}")
            continue
        if f.mode == CHANGED:
            if old is None:
                lines.append(f"{f.label} added")
            elif new is None:
                lines.append(f"{f.label} removed")
            else:
                lines.append(f"{f.label} changed")
            continue
        lines.append(f"{f.label}: {_show(old)} → {_show(new)}")
    return lines


def headline(target: Target, name: Optional[str]) -> str:
    """'Updated service category "Pothole"' -- the sentence in the Details column."""
    noun = target.entity.noun
    if target.entity.singleton:
        return f"Updated the {noun}"
    verb = {"create": "Added", "update": "Updated", "delete": "Deleted"}[target.op]
    named = f" “{_show(name)}”" if name else ""
    return f"{verb} {noun}{named}"


def created_id(body: bytes) -> Optional[int]:
    """The id in a create response's JSON body (the item's own id, top level)."""
    try:
        data = json.loads(body or b"{}")
    except (ValueError, UnicodeDecodeError):
        return None
    value = data.get("id") if isinstance(data, dict) else None
    return value if isinstance(value, int) else None
