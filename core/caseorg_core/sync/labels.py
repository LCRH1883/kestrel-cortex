"""Label series that never collide between replicas.

A *series* is one sequence of human-visible numbers: ``"evidence"`` (EV-0042) or
``"analysis:<proceeding sync uuid>:P"`` (P3). Proceedings are keyed by their sync uuid, not their
code, because a code can be renamed and must mean the same proceeding on every replica.

- On the **hub** (the server, or a desktop that isn't paired), ``next_number`` takes the next value
  from ``LabelCounter`` under a row lock and skips any range reserved as a block.
- ``reserve_block`` (hub only) hands a range to a spoke and moves the counter past it, so the hub
  and the spoke can both number offline without colliding. Printed labels are never renumbered.
- On a **spoke** (a paired desktop), ``next_number`` uses its own unexhausted blocks. When none is
  left it raises ``NoLabelBlock``; provisional labels for that case come with S3 (pairing).

A counter starts lazily, from the existing data (see ``_INITIALIZERS``), so numbering continues
exactly where it is today.
"""

from __future__ import annotations

import re

from django.apps import apps
from django.db import connection, transaction
from django.utils import timezone

from .identity import current_replica
from .models import LabelBlock, LabelCounter, Replica

EVIDENCE = "evidence"


class NoLabelBlock(Exception):
    """A spoke has no reserved numbers left for this series."""

    def __init__(self, series: str):
        super().__init__(f"No reserved label block left for {series!r}; sync with the server to get more.")
        self.series = series


# --------------------------------------------------------------------------- series initialisers

_NUM = re.compile(r"(\d+)$")

# Analysis local-id prefixes → the model that owns them (series "analysis:<proceeding uuid>:<prefix>").
ANALYSIS_PREFIXES = {
    "P": "analysis.FactualProposition",
    "INC-": "analysis.Incident",
    "I": "analysis.InferenceStep",
    "SO": "analysis.SourceOriginGroup",
    "SG": "analysis.GraphSuggestion",
    "EX": "analysis.GraphSnapshot",
    "PAT-": "analysis.PatternHypothesis",
}


def analysis_series(proceeding, prefix: str) -> str:
    from .identity import uuid_for

    return f"analysis:{uuid_for(proceeding) or 'pk-' + str(proceeding.pk)}:{prefix}"


def _evidence_initial() -> int:
    """Continue exactly where evidence_label_seq is (labels before S0 came from it)."""
    with connection.cursor() as cur:
        cur.execute("SELECT to_regclass('evidence_label_seq') IS NOT NULL")
        if not cur.fetchone()[0]:
            return 1
        cur.execute("SELECT last_value, is_called FROM evidence_label_seq")
        last, called = cur.fetchone()
    return last + 1 if called else last


def _analysis_initial(series: str) -> int:
    _, proceeding_key, prefix = series.split(":", 2)
    model_label = ANALYSIS_PREFIXES.get(prefix)
    if model_label is None:
        return 1
    try:
        model = apps.get_model(model_label)
    except LookupError:
        return 1
    if proceeding_key.startswith("pk-"):
        filt = {"proceeding_id": int(proceeding_key[3:])}
    else:
        from .identity import object_for

        proceeding = object_for(apps.get_model("cases.Proceeding"), proceeding_key)
        filt = {"proceeding": proceeding}
    highest = 0
    for value in model.objects.filter(**filt).values_list("local_id", flat=True):
        if value.startswith(prefix) and (m := _NUM.search(value)):
            highest = max(highest, int(m.group(1)))
    return highest + 1


def initial_value(series: str) -> int:
    if series == EVIDENCE:
        return _evidence_initial()
    if series.startswith("analysis:"):
        return _analysis_initial(series)
    return 1


# --------------------------------------------------------------------------- allocation


def _locked_counter(series: str) -> LabelCounter:
    counter = LabelCounter.objects.select_for_update().filter(series=series).first()
    if counter is None:
        start = initial_value(series)
        with connection.cursor() as cur:
            cur.execute(
                "INSERT INTO sync_labelcounter (series, next_value, updated_at) VALUES (%s, %s, now()) "
                "ON CONFLICT (series) DO NOTHING",
                [series, start],
            )
        counter = LabelCounter.objects.select_for_update().get(series=series)
    return counter


def _skip_blocks(series: str, n: int) -> int:
    """Move n past every reserved block it falls into."""
    while True:
        block = LabelBlock.objects.filter(series=series, start__lte=n, end__gte=n).order_by("start").first()
        if block is None:
            return n
        n = block.end + 1


def next_number(series: str, *, floor: int | None = None, reuse: bool = False) -> int:
    """Next number of a series on this replica. ``floor`` is a minimum (e.g. highest existing + 1).

    ``reuse=True`` (hub only) starts from ``floor`` even when the counter is past it, so a freed
    highest number is handed out again, as analysis ids always have been. Reserved blocks are still
    skipped, so this never collides with a spoke. A spoke never reuses.
    """
    with transaction.atomic():
        if current_replica().role == Replica.Role.SPOKE:
            return _next_from_block(series, floor)
        counter = _locked_counter(series)
        start = floor if (reuse and floor is not None) else max(counter.next_value, floor or 0)
        n = _skip_blocks(series, start)
        counter.next_value = max(counter.next_value, n + 1)
        counter.save(update_fields=["next_value", "updated_at"])
        return n


def _next_from_block(series: str, floor: int | None) -> int:
    me = current_replica().uuid
    blocks = LabelBlock.objects.select_for_update().filter(series=series, replica=me, exhausted_at__isnull=True)
    for block in blocks.order_by("start"):
        n = max(block.next_value, floor or 0)
        if n > block.end:
            block.exhausted_at = timezone.now()
            block.save(update_fields=["exhausted_at"])
            continue
        block.next_value = n + 1
        if n == block.end:
            block.exhausted_at = timezone.now()
        block.save(update_fields=["next_value", "exhausted_at"])
        return n
    raise NoLabelBlock(series)


def reserve_block(series: str, size: int, replica_uuid) -> LabelBlock:
    """Hub only: reserve the next ``size`` numbers of a series for one replica."""
    if size < 1:
        raise ValueError("Block size must be at least 1")
    with transaction.atomic():
        if current_replica().role != Replica.Role.HUB:
            raise PermissionError("Only the hub reserves label blocks")
        counter = _locked_counter(series)
        start = _skip_blocks(series, counter.next_value)
        end = start + size - 1
        counter.next_value = end + 1
        counter.save(update_fields=["next_value", "updated_at"])
        return LabelBlock.objects.create(series=series, start=start, end=end, next_value=start, replica=replica_uuid)
