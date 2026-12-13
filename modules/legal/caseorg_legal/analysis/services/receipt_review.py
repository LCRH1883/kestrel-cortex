"""Conservative, bounded matching of first-person invoice receipt accounts."""

import re
from collections import defaultdict

from django.db.models import Q

from caseorg_core.chronology.models import EventAccount
from caseorg_core.chronology.services import View
from caseorg_core.citations.services import verify_anchor
from caseorg_core.documents import scope
from caseorg_core.extraction.models import ExtractionRun, SourceBlock
from caseorg_core.review import policy

MAX_ACCOUNTS = 240
MAX_PER_SIDE = 4
_RECEIPT = re.compile(
    r"I (?P<negative>never received|did not receive|received) (?:the )?invoice "
    r"(?P<reference>[A-Z]{2,12}[-/][A-Z0-9]{1,24})[.!]?", re.IGNORECASE,
)
_PARAGRAPH_BREAK = re.compile(r"\n[^\S\n]*\n")
_STATEMENT_BLOCKS = {"paragraph", "chat_message", "page"}


def _statement(proceeding, user, anchor):
    if (not anchor.run_id or anchor.run.version_id != anchor.version_id
            or anchor.run.status != ExtractionRun.Status.READY or len(anchor.segments) != 1
            or not anchor.quote or len(anchor.quote) > 140):
        return None
    match = _RECEIPT.fullmatch(" ".join(anchor.quote.split()))
    if match is None or not policy.decide(user, proceeding, version=anchor.version, destination=policy.UI).allowed:
        return None
    segment, = anchor.segments
    block = SourceBlock.objects.filter(
        pk=segment.get("block_id"), run_id=anchor.run_id, block_type__in=_STATEMENT_BLOCKS,
    ).first()
    if block is None or verify_anchor(anchor, blocks={block.pk: block})["status"] != "resolved":
        return None
    before, after = block.text[:segment["start"]], block.text[segment["end"]:]
    if block.block_type == "page":
        # A line wrap does not separate a sentence from a lead-in or qualification.
        before = _PARAGRAPH_BREAK.split(before)[-1]
        after = _PARAGRAPH_BREAK.split(after, maxsplit=1)[0]
    return match if not (before.strip() or after.strip()) else None


def candidates(proceeding, user):
    permitted = scope.all_visible_versions(proceeding)
    accounts = EventAccount.objects.filter(
        event__links__proceeding=proceeding, party__isnull=False, recorded_on__isnull=False,
    ).filter(Q(proceeding=proceeding) | Q(proceeding__isnull=True)).filter(
        Q(anchor__version__in=permitted) | Q(evidence_use__anchor__version__in=permitted)
    ).select_related("anchor__version__evidence_item", "evidence_use__anchor__version__evidence_item",
                     "anchor__run", "evidence_use__anchor__run")
    view = View(proceeding)
    groups = defaultdict(lambda: ([], []))
    seen = set()
    for account in accounts.order_by("-pk")[:MAX_ACCOUNTS]:
        if not view.account_visible(account):
            continue
        anchor = account.anchor or account.evidence_use.anchor
        match = _statement(proceeding, user, anchor) if anchor is not None else None
        if match is None:
            continue
        context = (account.event_id, account.party_id, account.recorded_on, match["reference"].casefold())
        index = 0 if match["negative"].casefold() == "received" else 1
        sides = groups[context]
        if len(sides[index]) >= MAX_PER_SIDE:
            continue
        for other in sides[1 - index]:
            pair = tuple(sorted((anchor.pk, other.pk)))
            if pair[0] == pair[1] or pair in seen or anchor.version.blob_id == other.version.blob_id:
                continue
            seen.add(pair)
            yield {
                "kind": "inconsistency",
                "payload": {"a": f"anchor:{pair[0]}", "b": f"anchor:{pair[1]}",
                            "note": "Possible difference in how receipt was described; verify both sources.",
                            "alternative_explanations": ["Delivery and acknowledgment may refer to different steps.",
                                                         "One account may use a different time cutoff or recipient."]},
                "rationale": "Same attributed person, event, recorded date and invoice reference; compare the wording.",
                "citations": [{"ref": f"anchor:{pk}", "role": "describes"} for pk in pair],
                "idempotency_key": f"rule:invoice_receipt:anchor:{pair[0]}-{pair[1]}",
            }
        if all(existing.pk != anchor.pk for existing in sides[index]):
            sides[index].append(anchor)
