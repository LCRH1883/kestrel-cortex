"""Checks every proposal shares: permitted sources, exact quotes, and one listing's shared lookups."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from caseorg_core.ai.services import scope as ai_scope
from caseorg_core.cases.models import Proceeding
from caseorg_core.citations import quote_check
from caseorg_core.citations.models import Anchor
from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion, EvidenceItem
from caseorg_core.review import policy

from .proposal_registry import ProposalError

# ------------------------------------------------------------------ one listing's shared review lookups

# Lives only inside ``review_batch``: no scope, grant or policy decision outlives the call that made it.
_REVIEW_BATCH: ContextVar[dict | None] = ContextVar("proposal_review_batch", default=None)


@contextmanager
def review_batch():
    """Let the reviews of one list or count share lookups. A nested batch joins the outer one."""
    if _REVIEW_BATCH.get() is not None:
        yield
        return
    token = _REVIEW_BATCH.set({})
    try:
        yield
    finally:
        _REVIEW_BATCH.reset(token)


def review_memo(key, compute):
    """``compute()`` once per key within the current review batch (every time outside one).

    A ProposalError is remembered too and raised again for the same key."""
    memo = _REVIEW_BATCH.get()
    if memo is None:
        return compute()
    if key not in memo:
        try:
            memo[key] = (compute(), None)
        except ProposalError as error:
            memo[key] = (None, (str(error), error.status))
    value, error = memo[key]
    if error is not None:
        raise ProposalError(*error)
    return value


def prime_review_memo(values: dict) -> None:
    """Store lookups a handler loaded in bulk. Ignored outside a review batch."""
    memo = _REVIEW_BATCH.get()
    if memo is not None:
        for key, value in values.items():
            memo.setdefault(key, (value, None))


# ------------------------------------------------------------------ shared policy checks


def check_anchor_permitted(
    user,
    proceeding: Proceeding,
    anchor_id: Any,
    *,
    destination: str = policy.LOCAL_AI,
    privilege_override=None,
) -> Anchor:
    """Resolve ``anchor_id`` and enforce ``review.policy`` + message-mark guard."""
    try:
        aid = int(anchor_id)
    except (TypeError, ValueError) as exc:
        raise ProposalError("anchor_id must be an integer.", 400) from exc

    anchor = review_memo(
        ("anchor", aid), lambda: Anchor.objects.select_related("version__evidence_item").filter(pk=aid).first(),
    )
    if anchor is None:
        raise ProposalError(f"Anchor {aid} was not found.", 404)

    def decide():
        return ai_scope.decide_version(
            user, anchor.version, proceeding, destination=destination, privilege_override=privilege_override
        )

    # privilege_override is not hashable in general: share only the default decision.
    decision = decide() if privilege_override is not None else review_memo(
        ("version-decision", user.pk, proceeding.pk, anchor.version_id, destination), decide,
    )
    if not decision.allowed:
        raise ProposalError(
            f"Anchor {aid} is not permitted for destination {destination!r} ({decision.reason_code}).",
            403,
        )
    if ai_scope.anchor_withheld(anchor, proceeding, destination):
        raise ProposalError(
            f"Anchor {aid} is not permitted for destination {destination!r} ({policy.MESSAGE_MARKED}).",
            403,
        )
    return anchor


def check_item_permitted(
    user,
    proceeding: Proceeding,
    label: str,
    *,
    destination: str = policy.LOCAL_AI,
    privilege_override=None,
) -> EvidenceItem:
    """Resolve an evidence label and enforce ``review.policy``."""
    clean_label = str(label or "").strip()
    if not clean_label:
        raise ProposalError("label is required.", 400)
    item = scope.find_item(proceeding, clean_label)
    if item is None:
        raise ProposalError(f"Evidence item {clean_label!r} was not found.", 404)
    decision = ai_scope.decide_item(
        user, item, proceeding, destination=destination, privilege_override=privilege_override
    )
    if not decision.allowed:
        raise ProposalError(
            f"Evidence item {clean_label!r} is not permitted for destination {destination!r} ({decision.reason_code}).",
            403,
        )
    return item


def _validate_citations(
    user,
    proceeding: Proceeding,
    citations: list[dict[str, Any]] | None,
    *,
    destination: str,
    privilege_override=None,
) -> list[dict[str, Any]]:
    if not citations:
        return []
    if not isinstance(citations, list):
        raise ProposalError("citations must be a list of source reference objects.", 400)

    cleaned: list[dict[str, Any]] = []
    for raw in citations[:25]:
        if not isinstance(raw, dict):
            raise ProposalError("Each citation must be an object.", 400)
        entry: dict[str, Any] = {}
        anchor_id = raw.get("anchor_id")
        if anchor_id is not None:
            anchor = check_anchor_permitted(
                user, proceeding, anchor_id, destination=destination, privilege_override=privilege_override
            )
            entry["anchor_id"] = anchor.id
            entry["label"] = anchor.version.evidence_item.label
            entry["version"] = anchor.version.number
            entry["page"] = raw.get("page") or anchor.page_start
            ai_quote = str(raw.get("quote") or "").strip()
            if ai_quote:
                window = f"{anchor.prefix}{anchor.quote}{anchor.suffix}"
                _set_quote(entry, quote_check.check_quote(ai_quote, window, hint=len(anchor.prefix)))
            else:
                entry["quote"] = str(anchor.quote or "")[:500]
                entry["quote_check"] = quote_check.MATCHES
            cleaned.append(entry)
            continue

        label = str(raw.get("label") or "").strip()
        if label:
            ver_raw = raw.get("version")
            if ver_raw is not None:
                try:
                    ver_num = int(ver_raw)
                except (TypeError, ValueError) as exc:
                    raise ProposalError("Citation version must be an integer.", 400) from exc
                cited = scope.find_item(proceeding, label)
                version = (
                    DocumentVersion.objects.select_related("evidence_item")
                    .filter(evidence_item=cited, number=ver_num)
                    .first()
                ) if cited is not None else None
                if version is None:
                    raise ProposalError(f"Citation source {label} v{ver_num} not found.", 404)
                decision = ai_scope.decide_version(
                    user, version, proceeding, destination=destination, privilege_override=privilege_override
                )
                if not decision.allowed:
                    raise ProposalError(
                        f"Citation source {label} v{ver_num} is not permitted ({decision.reason_code}).",
                        403,
                    )
                entry["label"] = label
                entry["version"] = ver_num
            else:
                check_item_permitted(
                    user, proceeding, label, destination=destination, privilege_override=privilege_override
                )
                entry["label"] = label
            if raw.get("page") is not None:
                entry["page"] = raw.get("page")
            ai_quote = str(raw.get("quote") or "").strip()
            if ai_quote:
                window = _label_window(proceeding, label, entry.get("version"), entry.get("page"))
                if window is None:
                    entry["quote"] = ai_quote[:500]  # no reading to check against yet: suggestion_checks says so
                else:
                    _set_quote(entry, quote_check.check_quote(ai_quote, window))
            cleaned.append(entry)
    return cleaned


def _set_quote(entry: dict[str, Any], result: quote_check.QuoteCheck) -> None:
    """CF7: the source's wording replaces the AI's; the AI's is kept when it differed, for the person to see."""
    entry["quote_check"] = result.status
    entry["quote"] = (result.quote if result.ok else result.ai_quote)[:500]
    if result.status != quote_check.MATCHES:
        entry["ai_quote"] = result.ai_quote[:500]


LABEL_WINDOW_CHARS = 60_000


def _label_window(proceeding: Proceeding, label: str, version_number, page) -> str | None:
    """The text a label citation's quote is checked against: the cited page, else the whole reading (bounded)."""
    from caseorg_core.citations.services import current_run
    from caseorg_core.documents import scope as doc_scope

    versions = doc_scope.all_visible_versions(proceeding).filter(evidence_item__label=label)
    version = (versions.filter(number=version_number) if version_number else versions.order_by("-number")).first()
    reading = current_run(version) if version is not None else None
    if reading is None:
        return None
    blocks = reading.blocks.order_by("order")
    if isinstance(page, int) and blocks.filter(page=page).exists():
        blocks = blocks.filter(page=page)
    text, used = [], 0
    for chunk in blocks.values_list("text", flat=True):
        text.append(chunk)
        used += len(chunk) + 1
        if used >= LABEL_WINDOW_CHARS:
            break
    return "\n".join(text)[:LABEL_WINDOW_CHARS]


NOT_FOUND_MESSAGE = "A quote was not found in its source, so this cannot be accepted. Reject it, or ask again."
SOURCE_GONE = "A source is no longer available in this case."


def quote_not_found(citations) -> bool:
    return any(isinstance(c, dict) and c.get("quote_check") == quote_check.NOT_FOUND for c in citations or [])
