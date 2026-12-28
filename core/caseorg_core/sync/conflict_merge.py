"""One record changed in two places: which of its details can be picked one by one, and writing the picked mix.

``details`` splits a record's differences into the parts a person may take from either copy. Fields that only mean
something together are one part (a date with its precision, time and time zone; a status with who and when), so a merge
never makes up a date or a decision. Only records an app registered can be merged (``hooks.register_merge_parts``).
Every database rule of such a record must fall inside one part (``test_sync_conflict_merge``), so a mix of two valid
copies is valid too.

``merge_problem`` says why a record cannot be merged. ``merge_shown`` and ``keep_both_shown`` write the result as an
ordinary server change, over the row the person was shown.
"""

from __future__ import annotations

import uuid as uuid_mod

from django.core.exceptions import FieldDoesNotExist
from django.utils import timezone

from . import applier, conflict_apply, conflict_choices, hooks, rows
from .identity import pk_for_uuid

SERVER, DESKTOP = "server", "desktop"

# A date as chronology.DatedMixin keeps it: one detail, shown as one date.
DATE = ("Date and time", ("precision", "date_start", "date_end", "range_meaning", "time", "timezone", "date_text",
                          "date_qualifier"))

# Never a detail: the server's value stays. Numbers of rows on one computer mean nothing on another.
FIXED = frozenset({"created_by", "created_at", "updated_by", "revision", "manual_order", "saved_note_id", "anchor_id",
                   "draft_id", "comment_id", "target_id"})

NOT_SPLIT = "The parts of this record depend on each other, so one version has to be chosen."
ONE_DETAIL = "Only one detail differs, so there is nothing to combine. Choose one version."
EVERY_PART = "Choose a version for every detail."
ONE_RECORD = "This is one record, so one version has to be chosen."


def parts(model) -> list[tuple[str, tuple[str, ...]]] | None:
    """[(name, fields)] for every detail of this kind of record, or None when it cannot be merged."""
    named = hooks.merge_parts(model) if model is not None else None
    if named is None:
        return None
    together = {field for _, fields in named for field in fields}
    own = [(str(f.verbose_name)[:1].upper() + str(f.verbose_name)[1:], (f.name,)) for f in rows.synced_fields(model)
           if f.name not in together and f.name not in FIXED and not getattr(f, "auto_now", False)]
    return [*named, *own]


def differing_parts(model, server: dict, desktop: dict) -> list[tuple[str, tuple[str, ...]]]:
    differ = set(conflict_choices.differing(model, server, desktop))
    return [(name, fields) for name, fields in parts(model) or () if differ & set(fields)]


def merge_problem(model, server: dict, desktop: dict) -> str | None:
    if parts(model) is None:
        return NOT_SPLIT
    return ONE_DETAIL if len(differing_parts(model, server, desktop)) < 2 else None


def keep_both_problem(model) -> str | None:
    kept = hooks.keep_both(model)
    if kept is None:
        return ONE_RECORD
    return kept.reason or None


# --------------------------------------------------------------------------- what the person sees


def _word(model, name: str, value, scope) -> str:
    try:
        field = model._meta.get_field(name)
    except FieldDoesNotExist:
        return ""
    if value is None or value == "":
        return ""
    if field.is_relation:
        if rows.is_user_model(field.related_model):
            return str(value.get("username", "")) if isinstance(value, dict) else ""
        related = field.related_model
        try:
            pk = pk_for_uuid(related, uuid_mod.UUID(str(value)))
        except ValueError:
            pk = None
        if pk is None or pk not in scope.allowed(related, {pk}):
            return f"a {related._meta.verbose_name} you cannot see here"
        return str(related._base_manager.get(pk=pk))
    if isinstance(value, bool):
        return "yes" if value else "no"
    if field.choices:
        return str(dict(field.flatchoices).get(value, value))
    if isinstance(value, (list, tuple)):
        return ", ".join(str(v) for v in value)
    return str(value)


def _text(model, name: str, fields: tuple[str, ...], values: dict, scope) -> str:
    """One copy's version of a detail in words; empty when it holds nothing."""
    if (name, fields) == DATE:
        plain = {f: rows.decode_value(model._meta.get_field(f), values[f]) for f in fields if f in values}
        obj = model(**plain)
        if obj.date_start is None:
            return obj.date_text or "Date unknown"
        note = "" if obj.time is not None or obj.precision != "day" else ", no time"
        return f"{obj.date_label}{note}" + (f" (“{obj.date_text}”)" if obj.date_text else "")
    words = [(str(model._meta.get_field(f).verbose_name), _word(model, f, values.get(f), scope)) for f in fields]
    if len(fields) == 1:
        return words[0][1]
    return "; ".join(f"{label}: {word}" for label, word in words if word)


def details(model, server: dict, desktop: dict, scope) -> list[dict]:
    """The differing details for Settings: ``key`` is what ``merge_shown`` expects in ``picks``."""
    return [{"key": fields[0], "label": name, "server": _text(model, name, fields, server, scope),
             "desktop": _text(model, name, fields, desktop, scope)}
            for name, fields in differing_parts(model, server, desktop)]


# --------------------------------------------------------------------------- writing it


def merge_shown(c, user, shown_token, picks, targets=()) -> str:
    """Write the picked mix. Returns which status describes the result: all of one copy is no merge."""
    model = rows.model_for_table(c.table_name)
    live, now = conflict_apply.locked_as_shown(c, model, shown_token)
    problem = conflict_apply.apply_problem(c, model, live, user, targets) or merge_problem(model, now, c.desktop_fields)
    if problem:
        raise conflict_apply.CannotResolve(problem)
    found = differing_parts(model, now, c.desktop_fields)
    if (not isinstance(picks, dict) or set(picks) != {fields[0] for _, fields in found}
            or any(side not in (SERVER, DESKTOP) for side in picks.values())):
        raise conflict_apply.CannotResolve(EVERY_PART)
    if set(picks.values()) == {SERVER}:
        return conflict_choices.KEEP
    taken = {f: c.desktop_fields[f] for _, fields in found if picks[fields[0]] == DESKTOP
             for f in fields if f in c.desktop_fields}
    for field in rows.synced_fields(model):  # the merge is a new edit, made here and now
        if getattr(field, "auto_now", False):
            taken[field.name] = rows.encode_value(field, timezone.now() if field.get_internal_type() == "DateTimeField"
                                                  else timezone.localdate())
        elif field.name == "revision" and field.get_internal_type().endswith("IntegerField"):
            taken[field.name] = max(now.get("revision") or 0, c.desktop_fields.get("revision") or 0) + 1
        elif field.name == "updated_by":
            taken[field.name] = {"username": user.get_username()}
    conflict_apply.write(c, user, taken)
    c.server_fields = now
    return conflict_choices.MERGE


def keep_both_shown(c, user, shown_token, targets=()) -> str:
    """The server's record stays; the desktop's version becomes a second record with its own identity."""
    model = rows.model_for_table(c.table_name)
    live, now = conflict_apply.locked_as_shown(c, model, shown_token)
    problem = conflict_apply.apply_problem(c, model, live, user, targets) or keep_both_problem(model)
    if live is None:
        problem = problem or "One of the two copies was deleted, so there are not two to keep."
    if problem:
        raise conflict_apply.CannotResolve(problem)
    copy = dict(c.desktop_fields or {})
    copy.update({name: now[name] for name in FIXED & copy.keys() if name in now})
    copy = hooks.keep_both(model).prepare(copy)
    with conflict_apply.plain_refusal():
        pk = applier.insert_copy(model, copy, user)
        conflict_apply.check_scope(c, user, model, pk)
    c.server_fields = now
    return conflict_choices.BOTH
