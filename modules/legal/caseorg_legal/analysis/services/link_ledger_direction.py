"""Match reported first-credit times to the same explicitly named ledger account."""

from caseorg_core.citations.services import Segment

from .common import AnalysisError
from .link_timeline import _credit_row, worksheet_rows
from .link_target_features import CreditAssertion

RULE = "selected-claim-ledger-credit-v1"


def assess_credit(target: CreditAssertion | None, anchor, block):
    if target is None:
        return None
    try:
        header, reference, _, date = _credit_row(anchor)
    except (AnalysisError, ValueError, KeyError, StopIteration):
        return None
    deadline = target.deadline

    headings = [field["value"].strip().casefold().replace("_", " ") for field in next(worksheet_rows(header))[2]]
    cells = next(worksheet_rows(block))[2]
    values = dict(zip(headings, (cell["value"].strip() for cell in cells), strict=True))
    accounts = {values[key] for key in ("account", "account holder") if values.get(key)}
    if (accounts != {target.account} or reference != target.reference
            or date.date() != deadline.date() or date.utcoffset() != deadline.utcoffset()):
        return None
    met = date < deadline if target.relation == "before" else date <= deadline
    segments = [
        Segment(block=header.block_key, start=0, end=len(header.text)),
        Segment(block=block.block_key, start=0, end=len(block.text)),
    ]
    return ("supports" if met else "contradicts"), segments
