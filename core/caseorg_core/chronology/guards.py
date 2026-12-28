"""Which events a court record already cites, so merge, archive and bulk changes leave them alone.

An event is cited when:
- a filed pleading rests on it: a proposition linked to the event takes its wording from, or has a party's position
  in, a paragraph of a filed pleading version;
- a frozen binder edition carries it: an analysis export resolved against a frozen edition recorded the event among
  the records it was built from.

The product's models are looked up by app label, never imported: core never imports a product module, and a
product without them simply has nothing cited (as ``cases.trash`` does for binder editions).
"""

from __future__ import annotations

from django.apps import apps

FILED = "a filed pleading cites it"
FROZEN = "a frozen binder edition cites it"


def _model(app_label: str, name: str):
    try:
        return apps.get_model(app_label, name)
    except LookupError:
        return None


def _filed(ids: set[int]) -> set[int]:
    found: set[int] = set()
    proposition = _model("analysis", "FactualProposition")
    if proposition is not None:
        found |= set(proposition.objects.filter(event_id__in=ids, paragraph__version__status="filed")
                     .values_list("event_id", flat=True))
    position = _model("analysis", "PropositionPosition")
    if position is not None:
        found |= set(position.objects.filter(proposition__event_id__in=ids, paragraph__version__status="filed")
                     .values_list("proposition__event_id", flat=True))
    return found


def _frozen(ids: set[int]) -> set[int]:
    snapshot = _model("analysis", "GraphSnapshot")
    if snapshot is None:
        return set()
    found: set[int] = set()
    rows = snapshot.objects.filter(binder_edition__frozen_at__isnull=False).values_list("data", flat=True)
    for data in rows.iterator():
        records = ((data or {}).get("revisions") or {}).get("records") or []
        found |= {r.get("id") for r in records if isinstance(r, dict) and r.get("kind") == "event"} & ids
    return found


def cited(event_ids) -> dict[int, str]:
    """{event id: plain reason} for every given event a filed pleading or frozen binder edition cites."""
    ids = {int(i) for i in event_ids}
    if not ids:
        return {}
    out = {i: FROZEN for i in _frozen(ids)}
    out.update({i: FILED for i in _filed(ids)})
    return out
