"""Keep one immutable review per source row, including reviews made on disconnected copies."""

import re

from django.db.models import Q

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.models import Anchor
from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction.tables import worksheet_rows
from caseorg_core.sync import applier
from caseorg_core.sync.identity import uuid_for

from ..document_models import TransactionDecision
from .decision_anchors import valid_position, verified_block
from .decision_input import Review, recorded_reviewer
from .transactions import EARLIER_RULES, PDF_RULE, RULE, parse_money, row_keys


def requires_snapshot(fields):
    # No child collection travels with the decision. Previews are local to each copy.
    return False


def prepare(decision, event, policy, uuids, change):
    # The general export policy checks whether an item belongs to *any* eligible case.
    # A decision is usable only in the specific case in which the review took place.
    return (scope.all_visible_versions(decision.proceeding).filter(pk=decision.anchor.version_id).exists()
            and valid_position(decision.anchor))


def _check_values(values, provenance):
    if "reviewer" in provenance and recorded_reviewer(provenance) is None:
        raise applier.Alarm(["provenance"])
    # The applier inserts the original JSON verbatim. Reject non-string account
    # references even if a serializer would coerce them to a usable string.
    extras = {k: provenance[k] for k in ("account", "posting_date", "balance") if k in provenance}
    if any(not isinstance(value, str) for value in extras.values()):
        raise applier.Alarm(["provenance"])
    accepted = values.get("accepted")
    if accepted is True:
        data = {k: values.get(k) for k in ("date", "amount", "currency", "direction", "description")}
        data["column"] = provenance.get("column")
    elif accepted is False:
        data = {}
    else:
        raise applier.Alarm(["accepted"])
    review = Review(data={**data, **extras}, partial=not accepted)
    if not review.is_valid():
        raise applier.Alarm(sorted(review.errors))


def _check_row(anchor, block, values, provenance):
    """The review must identify the cited row, even when this device has no local job."""
    locator = values.get("locator")
    fingerprint = values.get("fingerprint")
    source_key = provenance.get("source_key", "")
    if not isinstance(locator, str) or len(locator) > 100:
        raise applier.Alarm(["locator"])
    if not isinstance(fingerprint, str) or not re.fullmatch("[a-f0-9]{64}", fingerprint):
        raise applier.Alarm(["fingerprint"])
    if source_key != "" or provenance.get("rule") in ("statement-v2", *EARLIER_RULES, RULE, PDF_RULE):
        if not isinstance(source_key, str) or not re.fullmatch("[a-f0-9]{64}", source_key):
            raise applier.Alarm(["provenance"])
    if anchor.version.kind == "pdf":
        # PDF grids are local and may require a disconnected drive. Verify the pinned page.
        if not re.fullmatch(rf"p{block.page}:t[1-9][0-9]*:r[1-9][0-9]*", locator):
            raise applier.Alarm(["locator"])
        return
    try:
        (_, position, cells), = worksheet_rows(block)
    except (KeyError, TypeError, ValueError) as exc:
        raise applier.Alarm(["segments"]) from exc
    if locator != position:
        raise applier.Alarm(["locator"])
    expected, key = row_keys(provenance["reading"], provenance["source_hash"], position, cells, block.text)
    if fingerprint != expected:
        raise applier.Alarm(["fingerprint"])
    if source_key and source_key != key:
        raise applier.Alarm(["provenance"])
    if values["accepted"]:
        column = provenance["column"]
        if column >= len(cells):
            raise applier.Alarm(["provenance"])
        cell = cells[column]
        segment = anchor.segments[0]
        # Text anchors trim surrounding whitespace from a selected cell.
        if (not cell["start"] <= segment["start"] < segment["end"] <= cell["end"]
                or anchor.quote != cell["value"].strip()
                or (not parse_money(anchor.quote) and "cached" not in cell)):
            raise applier.Alarm(["provenance"])


def receive(pk, uid, values, change, users, policy):
    """Validate inside the sync savepoint, then let the immutable applier insert or compare."""
    if change.get("natural_key"):
        # Do not silently reassign an earlier review's UUID to an independently made decision.
        raise applier.Alarm(["natural_key"])
    if pk is not None:
        return False
    proceeding = Proceeding.objects.filter(pk=values.get("proceeding_id")).first()
    anchor = Anchor.objects.select_related("run", "version__blob").filter(pk=values.get("anchor_id")).first()
    if not proceeding or not anchor or not anchor.run_id:
        raise applier.Skip("The decision's source is unavailable.")
    # Use the same lock as a local review. A second UUID on the same row is an
    # independent review even if both reviewers happened to choose the same values.
    if (not DocumentVersion.objects.select_for_update().filter(pk=anchor.version_id).exists()
            or not scope.all_visible_versions(proceeding).filter(pk=anchor.version_id).exists()):
        raise applier.Skip("The decision's source is unavailable in this case.")
    provenance = values.get("provenance")
    reading_id = uuid_for(anchor.run)
    block = verified_block(anchor)
    if (
        not block
        or not isinstance(provenance, dict)
        or not reading_id or provenance.get("reading") != str(reading_id)
        or provenance.get("source_hash") != anchor.version.blob.sha256
        or (values.get("accepted") and (type(provenance.get("column")) is not int or provenance["column"] < 0))
    ):
        raise applier.Alarm(["provenance"])
    _check_values(values, provenance)
    _check_row(anchor, block, values, provenance)
    duplicate = Q(fingerprint=values["fingerprint"])
    source_key = provenance.get("source_key", "")
    if source_key != "":
        duplicate |= Q(anchor__version_id=anchor.version_id, locator=values["locator"],
                       provenance__source_key=source_key) & ~Q(anchor__run_id=anchor.run_id)
    if TransactionDecision.objects.filter(duplicate, proceeding=proceeding).exists():
        raise applier.Alarm(["uuid"])
    return False
