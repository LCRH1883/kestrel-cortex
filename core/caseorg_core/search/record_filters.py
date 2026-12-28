"""Product records behind the search operators (``claim:``, ``incident:``, ``has:gap``, ``review:``, ``element:``, …).

``search.operators`` knows core's own records (allegations, pleaded paragraphs, events, evidence items). A product adds
its records from ``AppConfig.ready()``:

    from caseorg_core.search import record_filters
    record_filters.register(my_module)

The source provides these functions; ``v`` is ``operators.Visible``, one search's lazily read visible records, and
``v.cache`` is a dict the source may use to read its own sets once per search. A key is ``<kind>:<id>``.

- ``claim_keys(v, claim) -> set[str]``: records linked to this allegation.
- ``incident_keys(v, local_id) -> set[str] | None``: None when this proceeding has no such incident.
- ``gap_keys(v) -> set[str]``: records with a current gap.
- ``review_keys(v, status) -> set[str]``: records with this review status.
- ``operator_keys(v, name, value, *, claim=None, element="", page="") -> Picked | None``: the operators core only
  passes on. ``name`` is ``element``, ``pattern``, ``relation``, ``shared-source``, ``binder`` or ``gap`` (gaps of one
  ``element``). ``claim`` (a ClaimIssue) and ``element`` say whose links are meant, ``page`` is a page of the binder.
  None when this proceeding has no such record; raise ``FilterProblem`` with a plain sentence for a value that cannot
  be read. Never word a message so that it tells a hidden record from a missing one.
- ``rows(kind, proceeding, ids) -> list[dict]``: result rows, in order, for the source's own kinds.

The source must return only records this proceeding may see. With none registered these filters match nothing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from types import SimpleNamespace

from django.db.models import Q


class FilterProblem(ValueError):
    """A filter that cannot be used as written; the message is shown to the user."""


@dataclass
class Picked:
    """What one filter selects: result keys, the source passages that go with them, and why (by key)."""

    keys: set[str]
    passages: Q | None = None  # on SourceBlock; None: this filter selects no passages
    notes: dict[str, str] = field(default_factory=dict)
    notice: str = ""  # said above the results, e.g. which names matched

    def __and__(self, other: Picked) -> Picked:
        both = self.passages is not None and other.passages is not None
        return Picked(self.keys & other.keys, self.passages & other.passages if both else None,
                      {**self.notes, **other.notes}, self.notice or other.notice)


def page_passages(sc, pages: dict[int, set[int]]) -> Q:
    """The passages on these pages: {version id: page numbers}. Versions outside ``sc`` are never read."""
    from caseorg_core.extraction.models import SourceBlock

    wanted = {version: found for version, found in pages.items() if version in sc.versions}
    if not wanted:
        return Q(pk__in=[])
    rows = SourceBlock.objects.filter(run_id__in=sc.run_ids, run__version_id__in=wanted).values_list(
        "pk", "run__version_id", "page", "page_hint")
    return Q(pk__in=[pk for pk, version, page, hint in rows if (page if page is not None else hint) in wanted[version]])


def item_passages(sc, item_ids: set[int]) -> Q:
    """Every passage of these evidence items' visible versions."""
    return Q(run__version_id__in=[v.id for v in sc.versions.values() if v.evidence_item_id in item_ids])


_NONE = SimpleNamespace(
    claim_keys=lambda v, claim: set(),
    incident_keys=lambda v, local_id: None,
    gap_keys=lambda v: set(),
    review_keys=lambda v, status: set(),
    operator_keys=lambda v, name, value, *, claim=None, element="", page="": (
        Picked(keys=set()) if name in ("gap", "shared-source") else None),
    rows=lambda kind, proceeding, ids: [],
)
_source = _NONE


def register(source) -> None:
    """Register (or replace) the source. Safe to call from ready()."""
    global _source
    missing = [name for name in vars(_NONE) if not callable(getattr(source, name, None))]
    if missing:
        raise TypeError(f"search filter source lacks {', '.join(missing)}")
    _source = source


def unregister() -> None:
    """Remove the source (mainly for tests)."""
    global _source
    _source = _NONE


def source():
    return _source
