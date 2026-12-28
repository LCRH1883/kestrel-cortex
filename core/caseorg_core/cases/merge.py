"""Merge two records of the same person (or organization), and undo it (plan §10.3).

Every row anywhere that points at the merged record is moved to the kept one: identifiers, addresses, roles in
cases, chat sender links and mentions, events, and so on, found from the model graph rather than listed by hand,
so a product module's tables move too. Four kinds of row stay where they are, and the merge lists them:

- rows of models the sync registry marks as immutable (filed pleadings, decision logs): they are never edited;
- a row the kept record already has (the same identifier, the same role in the same case);
- a link between the two records themselves;
- a row of a model that says ``stays_on_merge = True``: a text kept once per person, which its own module shows beside
  the kept record's. Moved, it could meet another copy's text for the kept person and stop that copy's sync.

The merged record is not deleted: the merge record marks it as merged into the kept one, and its name is added to the kept one
as an alias, so it is still recognised in chats and mail. ``PartyMerge`` records each row moved, so ``undo`` puts
exactly those rows back (those still on the kept record) and removes the alias.

A few small rows with one key per person (``RECREATED``) are made again on the other record rather than changed. Another
copy of the case may meanwhile have added the same row there: sync can match a new row to it by its natural key
(``registry.NATURAL_KEYS``), but it cannot turn an existing row into one that is already there, and would stop.
"""

from __future__ import annotations

from collections import Counter

from django.apps import apps
from django.db import IntegrityError, transaction

from caseorg_core.sync.registry import IMMUTABLE, REGISTRY

from . import parties as party_services
from .merge_rows import here, written
from .models import Party, PartyIdentifier, PartyLink, PartyMerge, ProceedingParty, merged_into


# Nothing refers to these rows, so a new row can stand for the old one. A party's role in a case can't be here: claims,
# court documents and much else refer to it.
RECREATED = frozenset({"cases.PartyIdentifier", "chronology.EventRole", "chats.ChatPersonColour"})


class MergeError(ValueError):
    pass


def _relations() -> list[tuple[type, str]]:
    """(model, field) for every foreign key to Party, including many-to-many tables."""
    out = []
    reverse = [f for f in Party._meta.get_fields(include_hidden=True) if f.auto_created and not f.concrete]
    for rel in reverse:  # include_hidden: keys declared with related_name="+" move too
        if rel.related_model is PartyMerge:
            continue  # the merge log itself
        if rel.many_to_many:
            through = rel.through
            out += [(through, f.name) for f in through._meta.fields if f.is_relation and f.related_model is Party]
        else:
            out.append((rel.related_model, rel.field.name))
    return list(dict.fromkeys(out))


def _label(model) -> str:
    return model._meta.label


def _put_on(model, pk, field: str, now: Party, to: Party):
    """Put one row that is on ``now`` on ``to``. Its id afterwards, or None when it is no longer on ``now``. Raises
    IntegrityError, with nothing changed, when ``to`` already has such a row."""
    rows = model._base_manager.filter(pk=pk, **{field: now})
    with transaction.atomic():
        if _label(model) not in RECREATED:
            return pk if rows.update(**{field: to}) else None
        row = rows.select_for_update().first()
        if row is None:
            return None
        row.pk = None
        setattr(row, field, to)
        row.save_base(raw=True, force_insert=True)  # raw: it keeps the time it was first added
        rows.delete()
        return row.pk


def _move(model, field: str, merged: Party, kept: Party, moved: list, left: list) -> None:
    label = _label(model)
    rows = list(model._base_manager.filter(**{field: merged}).values_list("pk", flat=True))
    if not rows:
        return
    if REGISTRY.get(label) == IMMUTABLE:
        left += [[label, pk, field, "a record that is never edited"] for pk in rows]
        return
    if getattr(model, "stays_on_merge", False):
        left += [[label, pk, field, "kept as it was, and shown with the kept record"] for pk in rows]
        return
    for pk in rows:
        if model is PartyLink and PartyLink.objects.filter(pk=pk).filter(
                from_party__in=[kept, merged], to_party__in=[kept, merged]).exists():
            left.append([label, pk, field, "a link between the two records"])
            continue
        try:
            if (new := _put_on(model, pk, field, merged, kept)) is not None:
                moved.append(written(model, new, field))
        except IntegrityError:
            left.append([label, pk, field, "the kept record already has this"])


def _summary(rows: list, with_why: bool = False) -> list[dict]:
    names = {}
    for r in rows:
        model = apps.get_model(r[0])
        names[r[0]] = str(model._meta.verbose_name)
    counts = Counter((r[0], r[3] if with_why else "") for r in rows)
    return [{"model": label, "what": names[label], "count": n, **({"why": why} if with_why else {})}
            for (label, why), n in sorted(counts.items())]


def _refresh_titles(rows: list) -> None:
    ids = [pk for label, pk, *_ in rows if label == _label(ProceedingParty)]
    for pp in ProceedingParty.objects.filter(pk__in=ids).select_related("proceeding"):
        party_services.refresh_title(pp.proceeding)


def merge(*, merged: Party, kept: Party, user=None, note: str = "", dry_run: bool = False) -> dict:
    """Move everything from ``merged`` to ``kept``. With dry_run, report what would happen and change nothing."""
    if merged.pk == kept.pk:
        raise MergeError("Choose two different records.")
    if merged_into(merged.pk) or merged_into(kept.pk):
        raise MergeError("One of these records was already merged into another; use that one.")
    if merged.kind != kept.kind:
        raise MergeError("A person can't be merged with an organization.")
    with transaction.atomic():
        moved: list = []
        left: list = []
        for model, field in _relations():
            _move(model, field, merged, kept, moved, left)
        created = []
        if merged.name.strip() and merged.name.strip().casefold() != kept.name.strip().casefold():
            alias = PartyIdentifier(party=kept, kind=PartyIdentifier.Kind.ALIAS, value=merged.name[:300],
                                    verified=True, note=f"Name of a merged record ({merged.pk})")
            try:
                with transaction.atomic():
                    alias.save()
                created.append(written(PartyIdentifier, alias.pk))
            except IntegrityError:
                pass  # the kept record already knows this name
        record = PartyMerge.objects.create(kept=kept, merged=merged, moved=moved, left=left, created=created,
                                           note=note[:300], created_by=user if user and user.is_authenticated else None)
        _refresh_titles(moved + left)  # left: the kept record has the role, and is named once
        out = {"id": None if dry_run else record.pk, "moved": _summary(moved), "left": _summary(left, True),
               "alias_added": bool(created), "dry_run": dry_run}
        if dry_run:
            transaction.set_rollback(True)
    return out


@transaction.atomic
def undo(*, record: PartyMerge, user=None) -> dict:
    if record.kind != PartyMerge.Kind.MERGE:
        raise MergeError("Only a merge can be undone.")
    if PartyMerge.objects.filter(undoes=record).exists():
        raise MergeError("This merge was already undone.")
    kept, merged = Party.objects.get(pk=record.kept_id), Party.objects.get(pk=record.merged_id)
    if merged_into(kept.pk):
        raise MergeError(f"{kept.name} was merged again since; undo that merge first.")
    back, left = [], []
    for label, pk, field, *shared in record.moved:
        model = apps.get_model(label)
        pk = here(model, pk, *shared)
        try:
            new = None if pk is None else _put_on(model, pk, field, kept, merged)
        except IntegrityError:
            new = None
        if new is None and model._base_manager.filter(pk=pk, **{field: merged}).exists():
            new = pk  # it is back already: the kept record turned out to have its own (sync.give_way)
        if new is None:
            left.append([label, pk, field, "changed since the merge"])
        else:
            back.append(written(model, new, field))
    for label, pk, *shared in record.created:
        model = apps.get_model(label)
        model._base_manager.filter(pk=here(model, pk, *shared)).delete()
    undone = PartyMerge.objects.create(kind=PartyMerge.Kind.UNDO, kept=kept, merged=merged, undoes=record,
                                       moved=back, left=left,
                                       created_by=user if user and user.is_authenticated else None)
    _refresh_titles(back + record.left)
    return {"id": undone.pk, "moved": _summary(back), "left": _summary(left, True)}


def history(party: Party) -> list[dict]:
    rows = PartyMerge.objects.filter(kept=party) | PartyMerge.objects.filter(merged=party)
    out = []
    for m in rows.select_related("kept", "merged", "created_by").order_by("-created_at", "-id"):
        out.append({
            "id": m.pk, "kind": m.kind, "kind_label": m.get_kind_display(), "at": m.created_at,
            "by": m.created_by.get_username() if m.created_by else "",
            "kept": {"party_id": m.kept_id, "name": m.kept.name}, "merged": {"party_id": m.merged_id,
                                                                              "name": m.merged.name},
            "moved": _summary(m.moved), "left": _summary(m.left, True), "note": m.note,
            "undone": m.kind == PartyMerge.Kind.MERGE and hasattr(m, "undone_by"),
        })
    return out
