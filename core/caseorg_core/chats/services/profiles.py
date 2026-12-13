"""Format profiles as the app offers them: the read-only built-ins and your copies.

A profile key is a built-in key (``whatsapp-android``) or ``custom-<id>``. ``resolve`` gives the rules a
parse should use and, for your copy, the exact version, which the parse records. Versions are never
edited: ``save_version`` always adds one, so a version used by an import stays as it was.
"""

from __future__ import annotations

import copy
import re

from django.db import transaction

from ..models import ChatFormatProfile, ChatFormatProfileVersion
from ..parsers import profiles as builtin
from ..parsers import spec as specs

CUSTOM_RE = re.compile(r"^custom-(\d{1,12})$")


class ProfileError(ValueError):
    pass


def custom_id(key: str) -> int | None:
    m = CUSTOM_RE.match(key or "")
    return int(m.group(1)) if m else None


def latest(profile: ChatFormatProfile) -> ChatFormatProfileVersion:
    return profile.versions.order_by("-number").first()


def exists(key: str) -> bool:
    pid = custom_id(key)
    return key in builtin.BUILT_IN if pid is None else ChatFormatProfile.objects.filter(id=pid).exists()


def resolve(key: str) -> tuple[dict, ChatFormatProfileVersion | None]:
    """The rules for a key, with key and label filled in, and your version when it is a copy."""
    pid = custom_id(key)
    if pid is None:
        return builtin.get(key), None
    profile = ChatFormatProfile.objects.filter(id=pid).first()
    version = latest(profile) if profile else None
    if version is None:
        raise KeyError(f"Unknown format profile {key!r}")
    return {**copy.deepcopy(version.spec), "key": key, "label": profile.label}, version


def built_in_spec(key: str) -> dict:
    spec = builtin.get(key)
    spec.pop("key", None)
    spec.pop("label", None)
    return spec


def catalog() -> list[dict]:
    """Every profile for a picker: built-ins first, then your copies."""
    rows = [{**p, "built_in": True} for p in builtin.summary()]
    for p in ChatFormatProfile.objects.all():
        rows.append({"key": p.key, "label": p.label, "platform": p.platform, "built_in": False})
    return rows


def detail(key: str) -> dict:
    pid = custom_id(key)
    if pid is None:
        if key not in builtin.BUILT_IN:
            raise KeyError(key)
        p = builtin.BUILT_IN[key]
        return {"key": key, "label": p["label"], "platform": p["platform"], "built_in": True, "derived_from": "",
                "spec": built_in_spec(key), "versions": []}
    profile = ChatFormatProfile.objects.get(id=pid)
    versions = list(profile.versions.order_by("-number").select_related("created_by"))
    used = set(profile.versions.filter(parses__isnull=False).values_list("number", flat=True))
    return {
        "key": profile.key, "label": profile.label, "platform": profile.platform, "built_in": False,
        "derived_from": profile.derived_from, "spec": versions[0].spec if versions else {},
        "versions": [{"number": v.number, "note": v.note, "created_at": v.created_at, "used": v.number in used,
                      "created_by": v.created_by.get_username(), "spec_sha256": v.spec_sha256} for v in versions],
    }


@transaction.atomic
def duplicate(from_key: str, label: str, user) -> ChatFormatProfile:
    try:
        spec, _ = resolve(from_key)
    except KeyError as exc:
        raise ProfileError("Unknown format profile") from exc
    original = spec.get("label", from_key)
    if spec.get("layout") not in specs.LAYOUTS:
        raise ProfileError("This format can't be copied and changed yet.")
    spec = specs.clean(spec)
    profile = ChatFormatProfile.objects.create(label=(label.strip() or f"{original} (copy)")[:120],
                                               platform=spec["platform"], derived_from=from_key, created_by=user)
    _add(profile, spec, f"Copied from {original}", user)
    return profile


def _add(profile, spec: dict, note: str, user) -> ChatFormatProfileVersion:
    last = profile.versions.order_by("-number").values_list("number", flat=True).first() or 0
    return ChatFormatProfileVersion.objects.create(profile=profile, number=last + 1, spec=spec,
                                                   spec_sha256=builtin.spec_sha256(spec), note=note[:300],
                                                   created_by=user)


@transaction.atomic
def save_version(profile: ChatFormatProfile, spec: dict, note: str, user, label: str | None = None):
    """Add a version when the rules changed (returns it), or None when they are the same as the newest."""
    profile = ChatFormatProfile.objects.select_for_update().get(id=profile.id)
    spec = specs.clean(spec)
    if label is not None and label.strip() and label.strip() != profile.label:
        profile.label = label.strip()[:120]
    profile.platform = spec["platform"]
    profile.save()
    current = latest(profile)
    if current is not None and current.spec_sha256 == builtin.spec_sha256(spec):
        return None
    return _add(profile, spec, note, user)
