"""Scope travels with derived data: may this draft be used, here, for this destination?

A working document is derived from every source it links to - directly through
its revision's DocumentSourceLink rows, and indirectly through the revision it
was copied, converted or cleaned from (``WorkingDocument.derived_from``, followed
recursively). Each source version is checked with ``review.policy.decide`` for
the draft's own proceeding and the requested destination, read fresh on every
call (nothing cached across requests), so a revoked grant, a new restriction or
a privilege hold takes effect on the next read without a re-index.

The draft is permitted for a destination only when every source is, unless a
DerivedUseApproval for that document, proceeding and destination expressly
covers each denied source (``waived_versions``) and was recorded on this or an
earlier revision. A sealed source can never be waived. Identical bytes acquired
separately for another proceeding never help: decide() only looks at grants for
the draft's proceeding.

Labels: a blocked source is named only when the user may still see that label
in this proceeding (documents.scope.visible_items); otherwise it is reported as
"a source no longer permitted", with no reason code, title or count per source.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.review import policy as review_policy

from .models import DerivedUseApproval, DocumentSourceLink, WorkingDocument, WorkingRevision

UI = review_policy.UI
LOCAL_AI = review_policy.LOCAL_AI
HOSTED_AI = review_policy.HOSTED_AI
EXPORT_PRIVATE = review_policy.EXPORT_PRIVATE
EXPORT_SHARED = review_policy.EXPORT_SHARED
DESTINATIONS = (UI, LOCAL_AI, HOSTED_AI, EXPORT_PRIVATE, EXPORT_SHARED)
UNWAIVABLE = {review_policy.SEALED, review_policy.NOT_AUTHENTICATED, review_policy.NO_PROCEEDING}
MAX_DERIVATION_DEPTH = 10

HIDDEN_SOURCE = "a source no longer permitted"
MASK = "[passage withheld: source not permitted here]"
NAME_MASK = "[source withheld]"

DESTINATION_LABELS = {
    UI: "use in this proceeding",
    LOCAL_AI: "the local AI model",
    HOSTED_AI: "hosted AI",
    EXPORT_PRIVATE: "private download",
    EXPORT_SHARED: "sharing with the court or other parties",
}


@dataclass
class SourceState:
    version: DocumentVersion
    decision: review_policy.Decision
    label_visible: bool

    @property
    def label(self) -> str:
        return self.version.evidence_item.label

    def public(self) -> dict:
        if not self.label_visible:
            return {"label": None, "display": HIDDEN_SOURCE}
        return {
            "label": self.label,
            "version": self.version.number,
            "display": f"{self.label} v{self.version.number}",
            "reason": self.decision.reason_code,
            "reason_label": review_policy.FLAG_LABELS.get(self.decision.reason_code, _REASONS.get(
                self.decision.reason_code, self.decision.reason_code)),
        }


_REASONS = {
    review_policy.NO_GRANT: "No longer granted for this proceeding",
    review_policy.NOT_AUTHENTICATED: "Not signed in",
}


@dataclass
class DerivedDecision:
    destination: str
    allowed: bool
    sources_allowed: bool
    blocked: list[SourceState] = field(default_factory=list)
    approval: DerivedUseApproval | None = None
    flags: tuple[str, ...] = ()

    def __bool__(self) -> bool:
        return self.allowed

    @property
    def waivable(self) -> bool:
        return bool(self.blocked) and all(s.decision.reason_code not in UNWAIVABLE for s in self.blocked)

    def summary(self) -> dict:
        """Safe to send to the browser: labels only where the user may still see them."""
        blocked = [s.public() for s in self.blocked]
        # Several hidden sources are reported once, without a count.
        visible = [b for b in blocked if b["label"]]
        if len(visible) < len(blocked):
            visible.append({"label": None, "display": HIDDEN_SOURCE})
        out = {
            "destination": self.destination,
            "destination_label": DESTINATION_LABELS.get(self.destination, self.destination),
            "allowed": self.allowed,
            "sources_allowed": self.sources_allowed,
            "blocked_sources": visible,
            "can_approve": not self.sources_allowed and not self.allowed and self.waivable,
            "flags": list(self.flags),
        }
        if self.approval is not None:
            out["approval"] = {
                "id": self.approval.id,
                "reason": self.approval.reason,
                "at": self.approval.at,
                "by": self.approval.approved_by.get_username() if self.approval.approved_by_id else None,
                "revision": self.approval.revision.number,
            }
        return out


class Evaluator:
    """Per-request memo of source decisions for one user and one proceeding."""

    def __init__(self, user, proceeding: Proceeding):
        self.user = user
        self.proceeding = proceeding
        self._decisions: dict[tuple[int, str], review_policy.Decision] = {}
        self._label_visible: dict[int, bool] = {}
        self._sources: dict[int, list[DocumentVersion]] = {}

    # ---- sources

    def source_versions(self, revision: WorkingRevision) -> list[DocumentVersion]:
        """Every source version this revision draws on, directly or through what it was derived from."""
        if revision.id in self._sources:
            return self._sources[revision.id]
        seen: dict[int, DocumentVersion] = {}
        rev: WorkingRevision | None = revision
        visited: set[int] = set()
        for _ in range(MAX_DERIVATION_DEPTH):
            if rev is None or rev.id in visited:
                break
            visited.add(rev.id)
            for link in DocumentSourceLink.objects.filter(revision=rev).select_related("version__evidence_item"):
                seen.setdefault(link.version_id, link.version)
            doc = rev.document
            rev = (
                WorkingRevision.objects.select_related("document").filter(pk=doc.derived_from_id).first()
                if doc.derived_from_id else None
            )
        out = sorted(seen.values(), key=lambda v: v.id)
        self._sources[revision.id] = out
        return out

    def prime(self, documents) -> None:
        """Read the sources of many documents' current revisions at once, for a list. A document derived from
        another one is left to ``source_versions``."""
        heads = {d.head_id: {} for d in documents if d.head_id and not d.derived_from_id}
        for link in DocumentSourceLink.objects.filter(revision_id__in=heads).select_related("version__evidence_item"):
            heads[link.revision_id].setdefault(link.version_id, link.version)
        for head, seen in heads.items():
            self._sources.setdefault(head, sorted(seen.values(), key=lambda v: v.id))

    def decide_version(self, version: DocumentVersion, destination: str) -> review_policy.Decision:
        key = (version.id, destination)
        if key not in self._decisions:
            self._decisions[key] = review_policy.decide(
                self.user, self.proceeding, version=version, destination=destination
            )
        return self._decisions[key]

    def label_visible(self, version: DocumentVersion) -> bool:
        item_id = version.evidence_item_id
        if item_id not in self._label_visible:
            self._label_visible[item_id] = scope.visible_items(self.proceeding).filter(pk=item_id).exists()
        return self._label_visible[item_id]

    # ---- the decision

    def evaluate(self, revision: WorkingRevision, destination: str = UI) -> DerivedDecision:
        if destination not in DESTINATIONS:
            raise ValueError(f"Unknown destination {destination!r}")
        if self.user is None or not getattr(self.user, "is_authenticated", False):
            return DerivedDecision(destination, False, False)
        if revision.document.proceeding_id != self.proceeding.id:
            # A draft belongs to exactly one proceeding; it never borrows another's scope.
            return DerivedDecision(destination, False, False)
        blocked: list[SourceState] = []
        flags: set[str] = set()
        for version in self.source_versions(revision):
            d = self.decide_version(version, destination)
            flags |= set(d.flags)
            if not d.allowed:
                blocked.append(SourceState(version, d, self.label_visible(version)))
        ordered = tuple(sorted(flags, key=lambda f: review_policy.PRIORITY.index(f)
                               if f in review_policy.PRIORITY else 99))
        if not blocked:
            return DerivedDecision(destination, True, True, flags=ordered)
        approval = current_approval(revision.document, self.proceeding, destination)
        covered = (
            approval is not None
            and approval.action == DerivedUseApproval.Action.APPROVE
            and approval.revision.number <= revision.number
            and all(s.version.id in set(approval.waived_versions) for s in blocked)
            and all(s.decision.reason_code not in UNWAIVABLE for s in blocked)
        )
        return DerivedDecision(
            destination, covered, False, blocked=blocked,
            approval=approval if covered else None, flags=ordered,
        )

    def permitted(self, revision: WorkingRevision, destination: str = UI) -> bool:
        return self.evaluate(revision, destination).allowed


def current_approval(document: WorkingDocument, proceeding: Proceeding, destination: str) -> DerivedUseApproval | None:
    return (
        DerivedUseApproval.objects.filter(document=document, proceeding=proceeding, destination=destination)
        .select_related("revision", "approved_by")
        .order_by("-at", "-id")
        .first()
    )


def evaluate(user, proceeding: Proceeding, revision: WorkingRevision, destination: str = UI) -> DerivedDecision:
    return Evaluator(user, proceeding).evaluate(revision, destination)


# ------------------------------------------------------------------ masking


_QUOTE_PREFIX = re.compile(r"^(\s*(?:>\s?)*)")


def _flat(text: str) -> str:
    return " ".join(_QUOTE_PREFIX.sub("", text).split())


def mask_text(text: str, revision: WorkingRevision, decision: DerivedDecision) -> str:
    """Withhold passages quoted from blocked sources, and their hidden labels and titles."""
    if decision.allowed or not decision.blocked:
        return text
    blocked_ids = {s.version.id for s in decision.blocked}
    quotes: list[str] = []
    rev: WorkingRevision | None = revision
    visited: set[int] = set()
    for _ in range(MAX_DERIVATION_DEPTH):  # quotes reached through derivation too
        if rev is None or rev.id in visited:
            break
        visited.add(rev.id)
        quotes += [
            q for q in DocumentSourceLink.objects.filter(revision=rev, version_id__in=blocked_ids)
            .values_list("original_quote", flat=True) if q
        ]
        doc = rev.document
        rev = WorkingRevision.objects.select_related("document").filter(pk=doc.derived_from_id).first() \
            if doc.derived_from_id else None
    whole = [_flat(q) for q in quotes]
    lines_set = {_flat(ln) for q in quotes for ln in q.splitlines() if _flat(ln)}
    out: list[str] = []
    prev_masked = False
    for line in text.splitlines(keepends=True):
        core = _flat(line)
        hit = bool(core) and (
            core in lines_set
            or (len(core) >= 12 and any(core in w for w in whole))
            or any(len(ql) >= 12 and ql in core for ql in lines_set)
        )
        if hit:
            if not prev_masked:
                prefix = _QUOTE_PREFIX.match(line).group(1)
                out.append(prefix + MASK + ("\n" if line.endswith("\n") else ""))
            prev_masked = True
            continue
        prev_masked = False
        out.append(line)
    masked = "".join(out)
    return mask_names(masked, decision)


def mask_names(text: str, decision: DerivedDecision) -> str:
    """Hidden sources' labels and titles never appear (headings, citation lines, titles)."""
    if decision.allowed:
        return text
    for s in decision.blocked:
        if s.label_visible:
            continue
        item = s.version.evidence_item
        for name in sorted({item.title, item.label}, key=len, reverse=True):
            if name and len(name) >= 3:
                text = text.replace(name, NAME_MASK)
    return text
