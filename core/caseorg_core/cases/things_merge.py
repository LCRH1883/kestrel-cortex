"""Merge two records of the same place or thing, and undo it (follows ``cases.merge`` for people).

Every row that points at the merged thing moves to the kept one, found from the model graph so a product module's
tables move too. A row the kept thing already has (the same case, the same event with the same involvement) stays
and is listed. The merged record is not deleted: the ``ThingMerge`` row hides it, and its names become aliases of the
kept one. Undo puts back exactly the rows that moved and removes the aliases added.

A merge is refused outright when a record that is never edited (a filed or frozen record, by the sync registry's
``IMMUTABLE`` class) points at either thing or at one of their event links: such a record must keep citing exactly
what it cited.
"""

from __future__ import annotations

from collections import Counter

from django.apps import apps
from django.db import IntegrityError, transaction

from caseorg_core.sync.registry import IMMUTABLE, REGISTRY

from .merge_rows import here, written
from .thing_models import EventThing, Thing, ThingMerge, merged_thing_ids


class ThingMergeError(ValueError):
    pass


def _relations(model) -> list[tuple[type, str]]:
    """(model, field) for every foreign key to ``model``, hidden ones included; the merge log itself left out."""
    out = []
    for rel in model._meta.get_fields(include_hidden=True):
        if not (rel.auto_created and not rel.concrete) or rel.related_model is ThingMerge:
            continue
        if rel.many_to_many:
            through = rel.through
            out += [(through, f.name) for f in through._meta.fields if f.is_relation and f.related_model is model]
        else:
            out.append((rel.related_model, rel.field.name))
    return list(dict.fromkeys(out))


def cited_by_fixed_record(*things: Thing) -> list[str]:
    """Names of never-edited records that point at these things or their event links (empty when none)."""
    found = []
    link_ids = list(EventThing.objects.filter(thing__in=things).values_list("id", flat=True))
    for target, ids in ((Thing, [t.pk for t in things]), (EventThing, link_ids)):
        if not ids:
            continue
        for model, field in _relations(target):
            if REGISTRY.get(model._meta.label) != IMMUTABLE:
                continue
            if model._base_manager.filter(**{f"{field}__in": ids}).exists():
                found.append(str(model._meta.verbose_name))
    return sorted(set(found))


def _summary(rows: list, with_why: bool = False) -> list[dict]:
    counts = Counter((r[0], r[3] if with_why else "") for r in rows)
    return [{"model": label, "what": str(apps.get_model(label)._meta.verbose_name), "count": n,
             **({"why": why} if with_why else {})} for (label, why), n in sorted(counts.items())]


def _user(user):
    return user if user is not None and user.is_authenticated else None


def merge(*, merged: Thing, kept: Thing, user=None, note: str = "", dry_run: bool = False) -> dict:
    if merged.pk == kept.pk:
        raise ThingMergeError("Choose two different records.")
    if Thing.objects.filter(pk__in=[merged.pk, kept.pk], id__in=merged_thing_ids()).exists():
        raise ThingMergeError("One of these records was already merged into another; use that one.")
    fixed = cited_by_fixed_record(merged, kept)
    if fixed:
        raise ThingMergeError(f"Can't merge: a record that is never edited cites one of these ({', '.join(fixed)}).")
    with transaction.atomic():
        moved: list = []
        left: list = []
        for model, field in _relations(Thing):
            label = model._meta.label
            for pk in model._base_manager.filter(**{field: merged}).values_list("pk", flat=True):
                try:
                    with transaction.atomic():
                        model._base_manager.filter(pk=pk).update(**{field: kept})
                    moved.append(written(model, pk, field))
                except IntegrityError:
                    left.append([label, pk, field, "the kept record already has this"])
        known = {n.casefold() for n in kept.names()}
        added = [n for n in merged.names() if n.casefold() not in known]
        if added:
            kept.aliases = [*(kept.aliases or []), *added]
            kept.save(update_fields=["aliases"])
        record = ThingMerge.objects.create(kept=kept, merged=merged, moved=moved, left=left, aliases_added=added,
                                           note=note[:300], created_by=_user(user))
        out = {"id": None if dry_run else record.pk, "moved": _summary(moved), "left": _summary(left, True),
               "aliases_added": added, "dry_run": dry_run}
        if dry_run:
            transaction.set_rollback(True)
    return out


@transaction.atomic
def undo(*, record: ThingMerge, user=None) -> dict:
    if record.kind != ThingMerge.Kind.MERGE:
        raise ThingMergeError("Only a merge can be undone.")
    if ThingMerge.objects.filter(undoes=record).exists():
        raise ThingMergeError("This merge was already undone.")
    kept, merged = Thing.objects.get(pk=record.kept_id), Thing.objects.get(pk=record.merged_id)
    if Thing.objects.filter(pk=kept.pk, id__in=merged_thing_ids()).exists():
        raise ThingMergeError(f"{kept.name} was merged again since; undo that merge first.")
    back, left = [], []
    for label, pk, field, *shared in record.moved:
        model = apps.get_model(label)
        pk = here(model, pk, *shared)
        try:
            with transaction.atomic():
                n = model._base_manager.filter(pk=pk, **{field: kept}).update(**{field: merged})
        except IntegrityError:
            n = 0
        if n:
            back.append(written(model, pk, field))
        else:
            left.append([label, pk, field, "changed since the merge"])
    gone = {a.casefold() for a in record.aliases_added}
    kept.aliases = [a for a in (kept.aliases or []) if str(a).casefold() not in gone]
    kept.save(update_fields=["aliases"])
    undone = ThingMerge.objects.create(kind=ThingMerge.Kind.UNDO, kept=kept, merged=merged, undoes=record,
                                       moved=back, left=left, created_by=_user(user))
    return {"id": undone.pk, "moved": _summary(back), "left": _summary(left, True)}


def history(thing: Thing) -> list[dict]:
    rows = ThingMerge.objects.filter(kept=thing) | ThingMerge.objects.filter(merged=thing)
    return [{
        "id": m.pk, "kind": m.kind, "kind_label": m.get_kind_display(), "at": m.created_at,
        "kept": {"id": m.kept_id, "name": m.kept.name}, "merged": {"id": m.merged_id, "name": m.merged.name},
        "moved": _summary(m.moved), "left": _summary(m.left, True), "aliases_added": m.aliases_added,
        "undone": m.kind == ThingMerge.Kind.MERGE and hasattr(m, "undone_by"),
    } for m in rows.select_related("kept", "merged").order_by("-created_at", "-id")]
