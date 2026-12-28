"""Propose a ledger account from a reviewed evidence link, preserving the written offset."""

import re
from datetime import datetime
from uuid import UUID

from django.db import transaction

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.services import AnchorError, Segment, create_text_anchor, current_run, verify_anchor
from caseorg_core.documents.models import DocumentVersion, UseGrant
from caseorg_core.documents import scope
from caseorg_core.extraction.tables import worksheet_rows
from caseorg_core.platform.document_intelligence import Feature, enabled
from caseorg_core.review import policy
from caseorg_core.sync.identity import pk_for_uuid, uuid_for
from caseorg_legal.arguments.models import EvidenceUse
from caseorg_legal.arguments.services import scoped_uses

from ..link_models import LinkAutomation
from ..models import GraphSuggestion
from .common import AnalysisError
from .link_targets import read_claim_targets

RULE = "reported-ledger-credit-v1"
STAMP = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d(?::00)?(?:Z|[+-]\d\d:\d\d)")


def _source(proceeding, user, pk, *, lock=False):
    uses = scoped_uses(proceeding, pk=pk, proposition__isnull=False).select_related(
        "anchor__version__evidence_item", "anchor__run", "proposition", "acquisition",
    )
    use = (uses.select_for_update(of=("self",)) if lock else uses).first()
    if use is None:
        return None
    grants = scope.approved_grants(proceeding).filter(
        acquisition=use.acquisition, purpose=UseGrant.Purpose.LITIGATION,
    )
    if lock:
        grants = grants.select_for_update(of=("self",))
    if not grants.first() or not policy.decide(
        user, proceeding, version=use.anchor.version, acquisition=use.acquisition, destination=policy.UI,
    ).allowed:
        return None
    return use


def source_for(s, user, *, lock=False):
    """Fail closed on a peer until the exact use and both citations arrive."""
    try:
        uid = UUID(s.idempotency_key.removeprefix(f"{RULE}:"))
    except ValueError:
        return None
    use = _source(s.proceeding, user, pk_for_uuid(EvidenceUse, uid), lock=lock)
    rows = list(s.citations.order_by("order").select_related("anchor__version"))
    if not use or len(rows) != 2 or rows[0].anchor_id != use.anchor_id:
        return None
    if any(not c.anchor_id or c.anchor.run_id != use.anchor.run_id
           or c.anchor.version_id != use.anchor.version_id or verify_anchor(c.anchor)["status"] != "resolved"
           for c in rows):
        return None
    if rows[0].role != "describes" or rows[1].role != "context":
        return None
    try:
        header, *_ = _credit_row(use.anchor)
    except AnalysisError:
        return None
    heading = rows[1].anchor
    if (len(heading.segments) != 1 or heading.segments[0].get("block_id") != header.pk
            or heading.quote != header.text):
        return None
    claim = (s.payload or {}).get("claim")
    if not isinstance(claim, str) or not claim.startswith("claim:"):
        return None
    if not read_claim_targets(s.proceeding, claim_local_id=claim.removeprefix("claim:"),
                              proposition_local_id=use.proposition.local_id):
        return None
    return use


def after_review(user, proceeding, use, claim):
    """Opt-in, bounded follow-up. No scan and no event write during evidence acceptance."""
    if not claim or not enabled(Feature.EVIDENCE_LINKING):
        return
    config = LinkAutomation.objects.filter(proceeding=proceeding, actor=user, enabled=True).first()
    if not config:
        return

    def publish():
        try:
            with transaction.atomic():
                consent = LinkAutomation.objects.select_for_update(no_key=True, of=("self",)).filter(
                    pk=config.pk, generation=config.generation, enabled=True, actor__is_active=True,
                    proceeding__trashed_at__isnull=True,
                ).select_related("actor", "proceeding").first()
                if consent:
                    propose_credit(consent.proceeding, consent.actor, use.pk, claim.local_id)
        except (AnalysisError, AnchorError):
            # A row outside the supported schema still makes a valid evidence use.
            return

    transaction.on_commit(publish, robust=True)


def _credit_row(anchor):
    version = anchor.version
    unsupported = AnalysisError("Select a complete ledger row with a reference and a first credit timestamp including its offset.")
    if (version.kind not in (DocumentVersion.Kind.CSV, DocumentVersion.Kind.XLSX) or len(anchor.segments) != 1
            or not anchor.run_id or verify_anchor(anchor)["status"] != "resolved"):
        raise unsupported
    blocks = anchor.run.blocks.filter(block_type="sheet_row").exclude(pk__in=policy.blocked_blocks(version, anchor.run, policy.UI))
    block = blocks.filter(pk=anchor.segments[0]["block_id"]).first()
    if not block or block.text != anchor.quote or block.geometry["row"] == 1:
        raise unsupported
    header = blocks.filter(block_key=f"s{block.geometry['sheet']}:r1").first()
    if not header:
        raise unsupported
    cells = next(worksheet_rows(block))[2]
    fields = next(worksheet_rows(header))[2]
    if any(c.get("formula") for c in fields):
        raise unsupported
    headings = [c["value"].strip().casefold().replace("_", " ") for c in fields]
    if len(cells) != len(headings) or len(set(headings)) != len(headings) or any(c.get("formula") for c in cells):
        raise unsupported
    row = dict(zip(headings, cells, strict=True))
    ref = row.get("ref", row.get("reference", {})).get("value", "").strip()
    written = row.get("first credit local", row.get("first credit", {})).get("value", "").strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9/-]{1,59}", ref) or not STAMP.fullmatch(written):
        raise unsupported
    try:
        date = datetime.fromisoformat(written)
    except ValueError:
        raise unsupported
    return header, ref, written, date


@transaction.atomic
def propose_credit(proceeding, user, use_id, claim):
    from . import suggestions

    if not enabled(Feature.EVIDENCE_LINKING):
        raise AnalysisError("Evidence matching is disabled.", 503)
    # Different claims and facts may cite the same source row. Serialize the
    # absent-suggestion check with explicit requests, including concurrent reviewers.
    Proceeding.objects.select_for_update(no_key=True).get(pk=proceeding.pk)
    use = _source(proceeding, user, use_id, lock=True)
    if not use or not read_claim_targets(proceeding, claim_local_id=claim, proposition_local_id=use.proposition.local_id):
        raise suggestions.not_found()
    anchor = use.anchor
    version = anchor.version
    if current_run(version) != anchor.run:
        raise AnalysisError("Select a ledger row in the current reading.")
    header, ref, written, date = _credit_row(anchor)
    uid = uuid_for(use)
    if not uid:
        raise suggestions.not_found()
    previous = GraphSuggestion.objects.filter(
        proceeding=proceeding, rule=RULE, citations__anchor__run=anchor.run,
        citations__anchor__segments=anchor.segments,
    ).order_by("pk")
    for other in previous:
        original = source_for(other, user)
        if original and original.acquisition_id == use.acquisition_id:
            if other.payload.get("claim") != f"claim:{claim}":
                raise AnalysisError("This row already has an event review. Check the existing event first.", 409)
            return {"local_id": other.local_id}
    head = create_text_anchor(version=version, run=anchor.run, user=user, reuse=True,
                              segments=[Segment(block=header.block_key, end=len(header.text))])
    proposal, _ = suggestions.propose(proceeding, user, {
        "kind": "event", "idempotency_key": f"{RULE}:{uid}",
        "payload": {"description": f"Ledger reports first credit for {ref}", "claim": f"claim:{claim}",
                    "date": {"precision": "day", "date_start": date.date().isoformat(),
                             "time": date.strftime("%H:%M"), "date_text": written}},
        "citations": [{"ref": f"anchor:{anchor.pk}", "role": "describes"},
                      {"ref": f"anchor:{head.pk}", "role": "context"}],
        "rationale": "Check the account holder and offset. A credit entry alone does not establish supplier receipt.",
    }, origin="rule", rule=RULE)
    if (proposal.rule != RULE or proposal.payload.get("claim") != f"claim:{claim}"
            or not proposal.citations_ok or not source_for(proposal, user)):
        raise AnalysisError("This source cannot be proposed for this allegation.", 409, "reference_changed")
    return {"local_id": proposal.local_id}
