"""Tags and relevance for a case's evidence list, and applying them to many items at once.

Only items the case may show (``documents.scope.visible_items``) are read or changed; any other
label in a request is reported back as unavailable without saying whether it exists.

The relevance shown for an item in a case is its current whole-item call for that case; when the
case has none, the current call made outside any case (in the Evidence Inbox) applies. Tags added
here apply everywhere, the same as tags added on one item's Review tab, unless ``case_only`` asks
for this case only (Undo uses it to put back a removed tag that applied to this case only).
"""

from __future__ import annotations

from django.db import transaction
from django.db.models import Q

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import numbering, scope

from . import services
from .models import ItemTag, ReviewDecision, Tag

MAX_LABELS = 500
RELEVANCE = {value for value, _ in ReviewDecision.Relevance.choices}


class CodingError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _evidence(proceeding: Proceeding):
    """The case's evidence list: visible here, in the evidence area and not in Trash."""
    return scope.visible_items(proceeding).filter(area=numbering.EVIDENCE_AREA, trashed_at__isnull=True)


def _tags_here(proceeding: Proceeding):
    return Q(proceeding__isnull=True) | Q(proceeding=proceeding)


def _current_relevance(proceeding: Proceeding, item_ids) -> dict[int, str]:
    """Case call first, then the call made outside any case. Version- and purpose-specific calls
    are left to the Review tab."""
    rows = (
        ReviewDecision.objects.filter(
            item_id__in=item_ids, version__isnull=True, purpose="", superseded_by__isnull=True,
        )
        .filter(_tags_here(proceeding))
        .order_by("reviewed_at", "id")
        .values_list("item_id", "proceeding_id", "relevance")
    )
    general: dict[int, str] = {}
    here: dict[int, str] = {}
    for item_id, proceeding_id, relevance in rows:
        (here if proceeding_id else general)[item_id] = relevance
    return {**general, **here}


def coding(proceeding: Proceeding) -> dict:
    """Per visible label: tag names and relevance. ``tags`` lists only tags used in this case."""
    items = dict(_evidence(proceeding).values_list("pk", "label"))
    tags: dict[str, list[str]] = {}
    used: dict[str, dict] = {}
    rows = (
        ItemTag.objects.filter(item_id__in=items.keys()).filter(_tags_here(proceeding))
        .select_related("tag").order_by("tag__name", "id")
    )
    for it in rows:
        names = tags.setdefault(items[it.item_id], [])
        if it.tag.name not in names:
            names.append(it.tag.name)
        used.setdefault(it.tag.name, {"name": it.tag.name, "color": it.tag.color})
    relevance = _current_relevance(proceeding, items.keys())
    return {
        "tags": sorted(used.values(), key=lambda t: t["name"].lower()),
        "items": {
            label: {"tags": tags.get(label, []), "relevance": relevance.get(pk, ReviewDecision.Relevance.UNREVIEWED)}
            for pk, label in items.items()
        },
    }


def _labels(raw) -> list[str]:
    if not isinstance(raw, list) or not raw or not all(isinstance(v, str) and v.strip() for v in raw):
        raise CodingError("Choose at least one item.")
    labels = list(dict.fromkeys(v.strip() for v in raw))
    if len(labels) > MAX_LABELS:
        raise CodingError(f"Choose at most {MAX_LABELS} items at a time.")
    return labels


def _tag_name(raw) -> str:
    name = raw.strip() if isinstance(raw, str) else ""
    if not name:
        raise CodingError("Type a tag name.")
    if len(name) > Tag._meta.get_field("name").max_length:
        raise CodingError("Use a tag name of at most 60 characters.")
    return name


def apply(user, proceeding: Proceeding, data: dict) -> dict:
    """Apply one change to many items: ``add_tag``, ``remove_tag`` or ``relevance``.

    Repeating a request changes nothing more (a tag is added once; the same relevance is not
    recorded again), so a retry after a lost answer is safe. What an undo needs is read in the
    same transaction: ``scopes`` (per removed label: "everywhere" and/or "case") and ``before``
    (per relabelled item: its earlier relevance).
    """
    labels = _labels(data.get("labels"))
    ops = [key for key in ("add_tag", "remove_tag", "relevance") if data.get(key) not in (None, "")]
    if len(ops) != 1:
        raise CodingError("Choose one change: add a tag, remove a tag or set relevance.")
    op = ops[0]
    found = {
        item.label: item
        for item in _evidence(proceeding).filter(label__in=labels).order_by("label")
    }
    missing = [label for label in labels if label not in found]
    changed: list[str] = []
    undo: dict = {}
    with transaction.atomic():
        if op == "add_tag":
            name = _tag_name(data["add_tag"])
            case_only = data.get("case_only") is True
            tag = Tag.objects.filter(name__iexact=name).first() or Tag.objects.create(name=name)
            held = Q(proceeding=proceeding) if case_only else _tags_here(proceeding)
            for label, item in found.items():
                if not ItemTag.objects.filter(item=item, tag=tag).filter(held).exists():
                    ItemTag.objects.create(item=item, tag=tag, proceeding=proceeding if case_only else None,
                                           added_by=user)
                    changed.append(label)
            detail = {"tag": tag.name, **({"case_only": True} if case_only else {})}
        elif op == "remove_tag":
            name = _tag_name(data["remove_tag"])
            tag = Tag.objects.filter(name__iexact=name).first()
            scopes: dict[str, list[str]] = {}
            for label, item in found.items():
                here = ItemTag.objects.filter(item=item, tag=tag).filter(_tags_here(proceeding)) if tag else None
                kinds = sorted({"case" if pid else "everywhere" for pid in here.values_list("proceeding_id", flat=True)}
                               ) if here is not None else []
                if kinds:
                    here.delete()
                    changed.append(label)
                    scopes[label] = kinds
            detail = {"tag": tag.name if tag else name}
            undo = {"scopes": scopes}
        else:
            relevance = data["relevance"]
            if relevance not in RELEVANCE:
                raise CodingError("Choose a relevance from the list.")
            current = _current_relevance(proceeding, [item.pk for item in found.values()])
            before: dict[str, str] = {}
            for label, item in found.items():
                earlier = current.get(item.pk, ReviewDecision.Relevance.UNREVIEWED)
                if earlier != relevance:
                    services.record_decision(item=item, user=user, relevance=relevance, proceeding=proceeding)
                    changed.append(label)
                    before[label] = earlier
            detail = {"relevance": relevance}
            undo = {"before": before}
        if changed:
            audit.record(user, actions.EVIDENCE_CODED, proceeding=proceeding,
                         detail={**detail, "change": op, "labels": changed})
    return {"changed": changed, "unchanged": [label for label in found if label not in changed], "missing": missing,
            **undo}
