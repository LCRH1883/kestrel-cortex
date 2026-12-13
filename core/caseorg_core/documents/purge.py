"""Erasing rows for good, with everything that points at them (used by ``documents.trash.erase``).

The walk follows reverse foreign keys only, so it reaches rows that *refer to* what is erased, never rows those refer
to. For each referring row:

- a link that may be empty (nullable ``PROTECT``/``SET_NULL``) is cleared: the row stays, without the link
  (e.g. a court register version becomes paper only);
- a row that cannot exist without it (``CASCADE``, or a required ``PROTECT``) is erased the same way, first.

Append-only history that has a purge switch (``caseorg.allow_synthetic_purge``) is removed with it. History that has
none (e.g. the chat privilege-mark log) stops the erase: ``Blocked``.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field

from django.db import IntegrityError, connection, models, transaction
from django.db.models.deletion import CASCADE, DO_NOTHING, PROTECT, RESTRICT, SET_DEFAULT, SET_NULL

# Rows whose history may never be erased, by model label.
NEVER = {
    "chats.ChatPrivilegeMarkLog": "the history of not-for-court marks on its chat messages",
    "audit.AuditEvent": "the activity log",
}


class Blocked(Exception):
    pass


@dataclass
class Plan:
    # ("null", model, field name, pks) and ("delete", model, pks), in the order they must run.
    ops: list[tuple] = field(default_factory=list)
    seen: dict = field(default_factory=lambda: defaultdict(set))

    def counts(self) -> dict[str, int]:
        """{"evidence items": 1, "passages": 4, …}: rows erased, by kind."""
        c: Counter = Counter()
        for op in self.ops:
            if op[0] == "delete":
                c[str(op[1]._meta.verbose_name_plural)] += len(op[2])
        return dict(c)


def plan(model, pks, into: Plan | None = None) -> Plan:
    """Work out how to erase ``model`` rows ``pks`` and everything that needs them. Raises ``Blocked``."""
    p = into or Plan()
    _walk(model, set(pks), p)
    return p


def _relations(model) -> list[tuple[type, models.Field]]:
    """(referring model, its foreign key) for every key pointing at ``model``, including keys declared with
    ``related_name="+"`` and the join rows of many-to-many fields (from either side)."""
    out: list[tuple[type, models.Field]] = []
    for f in model._meta.get_fields(include_hidden=True):
        if f.many_to_many:
            through = f.remote_field.through if f.concrete or not f.auto_created else f.through
            if through is None or not through._meta.auto_created:
                continue  # a declared through model is reached by its own foreign keys
            out += [(through, tf) for tf in through._meta.concrete_fields
                    if tf.is_relation and tf.related_model is model]
        elif f.auto_created and not f.concrete and (f.one_to_many or f.one_to_one):
            out.append((f.related_model, f.field))
    seen: set = set()
    unique = []
    for related, fk in out:
        key = (related._meta.label, fk.name)
        if key not in seen:
            seen.add(key)
            unique.append((related, fk))
    return unique


def _walk(model, pks: set, p: Plan) -> None:
    pks = pks - p.seen[model]
    if not pks:
        return
    p.seen[model] |= pks
    for related, fk in _relations(model):
        # Many-to-many join rows have no rule of their own: they go with what they join.
        on_delete = CASCADE if related._meta.auto_created else fk.remote_field.on_delete
        if on_delete is DO_NOTHING:
            continue
        refs = related._base_manager.filter(**{f"{fk.name}__in": pks})
        ref_pks = list(refs.values_list("pk", flat=True))
        if not ref_pks:
            continue
        if on_delete in (SET_NULL, SET_DEFAULT) or (on_delete in (PROTECT, RESTRICT) and fk.null):
            p.ops.append(("null", related, fk.name, ref_pks))
            continue
        if on_delete not in (CASCADE, PROTECT, RESTRICT):
            raise Blocked(f"Can't erase: {related._meta.verbose_name} uses it in a way that can't be undone.")
        if related._meta.label in NEVER:
            raise Blocked(f"Can't erase: it would remove {NEVER[related._meta.label]}.")
        _walk(related, set(ref_pks), p)
    p.ops.append(("delete", model, sorted(pks, key=str)))


def run(p: Plan, *, frozen_binders: bool = False) -> None:
    """Carry out a plan. Call inside a transaction. ``frozen_binders`` lets it remove frozen binder editions too
    (erasing a whole case); erasing one item never may."""
    with connection.cursor() as cursor:
        cursor.execute("SET LOCAL caseorg.allow_synthetic_purge = 'on'")
        if frozen_binders:
            cursor.execute("SET LOCAL binders.allow_purge = 'on'")
    try:
        _run_ops(p)
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL caseorg.allow_synthetic_purge = 'off'")
            if frozen_binders:
                cursor.execute("SET LOCAL binders.allow_purge = 'off'")


def _run_ops(p: Plan) -> None:
    for op in p.ops:
        if op[0] == "null":
            _, model, name, pks = op
            # A row the plan deletes anyway is not cleared first (clearing could break its own checks).
            pks = [pk for pk in pks if pk not in p.seen[model]]
            if pks:
                _clear(model, name, pks)
        else:
            _, model, pks = op
            # Referrers are already gone or cleared, so this removes exactly these rows.
            model._base_manager.filter(pk__in=pks)._raw_delete(connection.alias)


def _clear(model, name: str, pks: list) -> None:
    """Clear the link on these rows; a row that can't exist without it (its own check needs a link, e.g. a source
    that must point at exactly one thing) is erased instead, with whatever refers to it."""
    f = model._meta.get_field(name)
    value = None if f.null else f.get_default()
    try:
        with transaction.atomic():
            model._base_manager.filter(pk__in=pks).update(**{name: value})
        return
    except IntegrityError:
        pass
    for pk in pks:  # one by one: only the rows that need the link go
        try:
            with transaction.atomic():
                model._base_manager.filter(pk=pk).update(**{name: value})
        except IntegrityError:
            _run_ops(plan(model, [pk]))


def still_referenced(model, pk) -> bool:
    """Whether any row still points at ``model`` row ``pk``."""
    for related, fk in _relations(model):
        if related._base_manager.filter(**{fk.name: pk}).exists():
            return True
    return False


def forward_ids(p: Plan, target: type[models.Model]) -> set:
    """Ids of ``target`` rows that the rows this plan deletes point at (e.g. their file blobs)."""
    out: set = set()
    for op in p.ops:
        if op[0] != "delete":
            continue
        model, pks = op[1], op[2]
        for f in model._meta.concrete_fields:
            if f.is_relation and f.related_model is target:
                out |= set(model._base_manager.filter(pk__in=pks).exclude(**{f.name: None})
                           .values_list(f.attname, flat=True))
    return out
