"""What a snapshot may carry: its scope, the gate every source passes, and the numbered registers."""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from django.db.models import Q

from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.chronology.models import EventAccount, EventRelation, Precision
from caseorg_core.chronology.services import View
from caseorg_core.citations.services import anchor_locator, chat_seqs, locator_label
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.review import policy

from ..models import GraphView, Incident
from .common import AnalysisError, text_place

FORMAT = "case-organizer.analysis-snapshot/1"
NOT_FOUND = "No such record in this proceeding."
QUOTE_LIMIT = 600
DIAGRAM_MAX_NODES = 25
EXPORT_MAX = 20000  # an export lists everything in scope; the screen caps lower

SCOPES = {
    "chronology": ("case", "claim", "incident"),
    "matrix": ("case", "claim"),
    "relationship": ("case", "claim", "incident", "view"),
    "proof": ("case", "claim", "argument", "view"),
    "key_events": ("case", "claim", "incident"),
    "worksheet": ("case", "claim", "argument"),
}

PRECISION_TEXT = {
    Precision.DAY: "Day",
    Precision.MONTH: "Month only",
    Precision.YEAR: "Year only",
    Precision.UNKNOWN: "Date unknown",
}

_NUM = re.compile(r"(\d+)$")


def not_found() -> AnalysisError:
    return AnalysisError(NOT_FOUND, 404, "not_found")


def _clip(text: str, limit: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _natural(local_id: str) -> tuple:
    m = _NUM.search(local_id or "")
    return (local_id[: m.start()] if m else local_id, int(m.group(1)) if m else 0, local_id or "")


def canonical(obj: Any) -> bytes:
    """Canonical JSON bytes: sorted keys, no spaces, UTF-8."""
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def edition_label(edition) -> str:
    return f"{edition.binder.title}, edition {edition.number}"


# ------------------------------------------------------------------ scope


@dataclass
class Scope:
    kind: str
    id: Any
    obj: Any
    description: str


def resolve_scope(proceeding: Proceeding, user, kind: str, scope: dict, *, audience: str = "private") -> Scope:
    """The request's scope re-checked in this proceeding. Wrong shape: 400; unknown, foreign or hidden: 404."""
    if not isinstance(scope, dict):
        raise AnalysisError("Choose what the export covers.")
    skind = scope.get("kind")
    if skind not in SCOPES.get(kind, ()):
        raise AnalysisError("That scope is not available for this kind of export.")
    value = scope.get("id")
    if skind == "case":
        return Scope("case", None, None, f"Whole case: {proceeding.code} {proceeding.title}".strip())
    if value in (None, ""):
        raise AnalysisError("Choose the record the export covers.")
    if skind == "claim":
        claim = ClaimIssue.objects.filter(proceeding=proceeding, local_id=str(value)).first()
        if claim is None:
            raise not_found()
        return Scope("claim", claim.local_id, claim, f"Allegation {claim.local_id}: {claim.title}")
    if skind == "incident":
        inc = Incident.objects.filter(proceeding=proceeding, local_id=str(value)).first()
        if inc is None:
            raise not_found()
        return Scope("incident", inc.local_id, inc, f"Incident {inc.local_id}: {inc.label}")
    if skind == "argument":
        from caseorg_legal.arguments.models import Argument

        try:
            arg_id = int(value)
        except (TypeError, ValueError):
            raise not_found() from None
        arg = Argument.objects.select_related("claim").filter(id=arg_id, proceeding=proceeding).first()
        if arg is None:
            raise not_found()
        return Scope("argument", arg.id, arg, f"Argument on {arg.claim.local_id}: {arg.title}")
    # saved view: the user's own view in this proceeding, of the matching kind
    try:
        view_id = int(value)
    except (TypeError, ValueError):
        raise not_found() from None
    view = GraphView.objects.filter(id=view_id, owner_id=getattr(user, "id", None), proceeding=proceeding).first()
    wanted = GraphView.Kind.PROOF if kind == "proof" else GraphView.Kind.RELATIONSHIP
    if view is None or view.kind != wanted:
        raise not_found()
    # A view's name is the user's own working label: private only.
    desc = f"Saved view: {view.name}" if audience == "private" else "Selected view of the case"
    return Scope("view", view.id, view, desc)


def parse_date(value, label: str) -> date | None:
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise AnalysisError(f"Enter the {label} date as YYYY-MM-DD.") from None


# ------------------------------------------------------------------ gate and registers


class Gate:
    """Source clearance for one audience, decided now (never cached across requests)."""

    def __init__(self, proceeding: Proceeding, user, audience: str):
        self.proceeding = proceeding
        self.user = user
        self.audience = audience
        self.shareable = audience == "shareable"
        self.destination = policy.EXPORT_SHARED if self.shareable else policy.EXPORT_PRIVATE
        self.view = View(proceeding)
        self.sc = self.view.sc
        self._versions: dict[int, bool] = {}
        self._uses: dict[int, bool] = {}
        self._propositions: dict[int, bool] = {}
        self._said: set[int] = set()  # facts left out for a reason this case may see
        self._paragraphs: dict[int, bool] = {}

    def version_ok(self, version) -> bool:
        if version is None:
            return False
        if version.id not in self._versions:
            self._versions[version.id] = self.sc.version_visible(version) and policy.decide(
                self.user, self.proceeding, version=version, destination=self.destination
            ).allowed
        return self._versions[version.id]

    def anchor_ok(self, anchor) -> bool:
        # A passage over chat messages marked not for court stays out of a shareable export, like a privileged item.
        return (anchor is not None and self.version_ok(anchor.version)
                and not policy.anchor_blocked(anchor, self.destination))

    def source_ok(self, use=None, anchor=None) -> bool:
        """Every given source passes (use: still a permitted use here AND its passage cleared)."""
        if use is not None:
            if use.id not in self._uses:
                self._uses[use.id] = (
                    self.sc.use_visible(use) and self.anchor_ok(use.anchor)
                    and policy.decide(
                        self.user, self.proceeding, version=use.anchor.version, acquisition=use.acquisition,
                        destination=self.destination,
                    ).allowed
                )
            if not self._uses[use.id]:
                return False
        if anchor is not None and not self.anchor_ok(anchor):
            return False
        return True

    def paragraph_ok(self, paragraph) -> bool:
        from caseorg_legal.register.models import DocumentFamilyVersion

        if paragraph is None:
            return True
        if paragraph.id not in self._paragraphs:
            mirrors = list(paragraph.register_anchors.filter(
                family_version__family__proceeding=self.proceeding,
            ).select_related(
                "family_version__document_version__evidence_item",
                "family_version__acquisition__evidence_item", "anchor__version__evidence_item",
            ))
            if mirrors:
                self._paragraphs[paragraph.id] = any(
                    self._filing_ok(mirror.family_version) and (mirror.anchor_id is None or self.anchor_ok(mirror.anchor))
                    for mirror in mirrors
                )
            else:
                filings = list(DocumentFamilyVersion.objects.filter(family__proceeding=self.proceeding).filter(
                    Q(pleading_version_id=paragraph.version_id)
                    | Q(pleading_version__isnull=True, family__pleading_version_id=paragraph.version_id)
                ).select_related("document_version__evidence_item", "acquisition__evidence_item"))
                self._paragraphs[paragraph.id] = not filings or any(self._filing_ok(filing) for filing in filings)
        return self._paragraphs[paragraph.id]

    def _filing_ok(self, filing) -> bool:
        version = filing.document_version
        if filing.acquisition_id is not None:
            return policy.decide(
                self.user, self.proceeding, version=version, acquisition=filing.acquisition,
                destination=self.destination,
            ).allowed
        return version is None or self.version_ok(version)

    def proposition_ok(self, proposition) -> bool:
        from caseorg_legal.arguments.models import EvidenceUse

        from .propositions import visible_propositions

        if proposition.id not in self._propositions:
            uses = EvidenceUse.objects.filter(
                proceeding=self.proceeding, proposition=proposition,
            ).select_related("anchor__version__evidence_item", "acquisition__evidence_item")
            seen = visible_propositions(self.proceeding).filter(id=proposition.id).exists()
            pleaded = seen and self.paragraph_ok(proposition.paragraph)
            failed = [use for use in uses if not self.source_ok(use=use)] if seen else []
            self._propositions[proposition.id] = pleaded and not failed
            if seen and (not pleaded or any(self.sc.use_visible(use) for use in failed)):
                self._said.add(proposition.id)
        return self._propositions[proposition.id]

    def proposition_said(self, proposition) -> bool:
        """May the app say that this fact is left out? Only when a reason for it can be seen in this case."""
        return not self.proposition_ok(proposition) and proposition.id in self._said


def _anchor_of(rec):
    """The passage a record (account, relation source, reasoning source) cites."""
    use = getattr(rec, "evidence_use", None)
    if use is not None:
        return use.anchor
    return getattr(rec, "anchor", None)


class Ctx:
    """Shared state for one build: gate, source and authority registers, records, omitted count."""

    def __init__(self, proceeding: Proceeding, user, audience: str, edition, scope: Scope,
                 date_from: date | None, date_to: date | None):
        self.proceeding = proceeding
        self.user = user
        self.audience = audience
        self.private = audience == "private"
        self.gate = Gate(proceeding, user, audience)
        self.edition = edition
        self.edition_label = edition_label(edition) if edition is not None else ""
        self.scope = scope
        self.date_from = date_from
        self.date_to = date_to
        self.sources: list[dict] = []
        self._source_refs: dict[int, str] = {}
        self.authorities: list[dict] = []
        self._authority_refs: dict[tuple, str] = {}
        self.records: set[tuple[str, int, int | None]] = set()
        self._omitted: set[tuple[str, int]] = set()
        self.unsaid_steps: set[int] = set()  # left out, but only for reasons this case may not see
        self._aliases: dict[int, list[str]] | None = None

    # ---- bookkeeping
    def record(self, kind: str, obj) -> None:
        self.records.add((kind, obj.id, getattr(obj, "revision", None)))

    def omit(self, kind: str, obj_id: int) -> None:
        self._omitted.add((kind, obj_id))

    @property
    def omitted_count(self) -> int:
        return len(self._omitted)

    @property
    def omitted(self) -> dict[str, list[int]]:
        """The records left out, by kind. For the app only."""
        out: dict[str, list[int]] = defaultdict(list)
        for kind, obj_id in sorted(self._omitted):
            out[kind].append(obj_id)
        return dict(out)

    @property
    def cited(self) -> dict[int, dict]:
        """{passage id: its entry in ``sources``}. For the app only."""
        by_ref = {s["ref"]: s for s in self.sources}
        return {anchor_id: by_ref[ref] for anchor_id, ref in self._source_refs.items()}

    def omit_steps(self, step_ids) -> None:
        for sid in step_ids:
            if sid not in self.unsaid_steps:
                self.omit("inference_step", sid)

    # ---- sources
    def _case_labels(self, item) -> list[str]:
        if self._aliases is None:
            from caseorg_legal.binders.models import CaseAlias

            self._aliases = defaultdict(list)
            for item_id, label in (
                CaseAlias.objects.filter(proceeding=self.proceeding).order_by("label", "id")
                .values_list("evidence_item_id", "label")
            ):
                self._aliases[item_id].append(label)
        # Only labels of items visible here (binders.services.aliases_for applies the same rule).
        return list(self._aliases.get(item.id, [])) if self.gate.sc.item_visible(item.id) else []

    def _paper(self, anchor) -> tuple[list[dict], bool]:
        if self.edition is None:
            return [], False
        from caseorg_legal.binders.services import placements_for

        rows = [r for r in placements_for(self.proceeding, anchor.version, anchor.page_start)
                if r["edition_id"] == self.edition.id]
        rows.sort(key=lambda r: (r["volume"], r["leaf"]))
        out, seen = [], set()
        for r in rows:
            key = (r["volume"], r["tab"], r["leaf"])
            if key in seen:
                continue
            seen.add(key)
            out.append({"edition": self.edition_label, "volume": str(r["volume"]), "tab": r["tab"] or "",
                        "leaf": str(r["leaf"])})
        if anchor.page_start is None:
            out = out[:1]
        return out, not out

    def source_ref(self, anchor) -> str:
        """``S<n>`` for a cleared passage, registering it on first use."""
        if anchor.id in self._source_refs:
            return self._source_refs[anchor.id]
        ref = f"S{len(self.sources) + 1}"
        self._source_refs[anchor.id] = ref
        version = anchor.version
        item = version.evidence_item
        paper, missing = self._paper(anchor)
        source = {
            "ref": ref,
            "evidence_label": item.label,
            "case_labels": self._case_labels(item),
            "title": item.title,
            "version": version.number,
            "page_start": anchor.page_start,
            "page_end": anchor.page_end,
            "quote": (anchor.quote or anchor.description or "")[:QUOTE_LIMIT],
            "paper": paper,
            "paper_missing": missing,
        }
        if version.kind == DocumentVersion.Kind.CHAT and chat_seqs(anchor):
            source["locator_label"] = locator_label(version, anchor, anchor_locator(anchor))
        elif place := text_place(anchor):
            source["locator_label"] = place
        self.sources.append(source)
        self.records.add(("anchor", anchor.id, None))
        return ref

    def refs(self, anchors) -> list[str]:
        out = []
        for a in anchors:
            if a is None:
                continue
            r = self.source_ref(a)
            if r not in out:
                out.append(r)
        return out

    def authority_ref(self, pu) -> str:
        pin = pu.pinpoint
        key = (pin.authority_id, pin.id, pu.role)
        if key not in self._authority_refs:
            ref = f"L{len(self.authorities) + 1}"
            self._authority_refs[key] = ref
            self.authorities.append({"ref": ref, "citation": pin.authority.citation, "pinpoint": pin.label,
                                     "role": pu.role})
        self.record("pinpoint_use", pu)
        return self._authority_refs[key]

    # ---- dates
    def in_window(self, obj) -> bool:
        """True when the record's period overlaps the window; undated records stay (shown as unknown)."""
        if self.date_from is None and self.date_to is None:
            return True
        from .timeline import placement

        place = placement({"precision": obj.precision, "date_start": obj.date_start, "date_end": obj.date_end,
                           "range_meaning": obj.range_meaning, "time": None})
        lo, hi = place["_lo"], place["_hi"]
        if lo is None:
            return True
        lo_w = self.date_from or date.min
        hi_w = (self.date_to + timedelta(days=1)) if self.date_to else date.max
        return hi > lo_w and lo < hi_w


# ------------------------------------------------------------------ event sources


def _event_accounts(ctx: Ctx, event_ids) -> dict[int, list[EventAccount]]:
    """Accounts attached to these events in this proceeding, including withdrawn sources.

    A private copy matches the screen: an event with at least one account this case may see keeps only those. When none
    may be seen, all are returned, so that ``_event_cleared`` leaves the event out. A shareable copy always gets all.
    """
    out: dict[int, list[EventAccount]] = defaultdict(list)
    qs = EventAccount.objects.filter(event_id__in=list(event_ids)).select_related(
        "anchor__version__evidence_item", "evidence_use__anchor__version__evidence_item", "evidence_use__claim",
    ).order_by("event_id", "id")
    for acc in qs.filter(Q(proceeding=ctx.proceeding) | Q(proceeding__isnull=True)):
        out[acc.event_id].append(acc)
    if ctx.private:
        for event_id, accounts in out.items():
            out[event_id] = [acc for acc in accounts if ctx.gate.view.account_visible(acc)] or accounts
    return out


def _accounts_ok(ctx: Ctx, accounts: list[EventAccount]) -> bool:
    return all(ctx.gate.source_ok(use=a.evidence_use, anchor=a.anchor) for a in accounts)


def _event_cleared(ctx: Ctx, event, accounts: list[EventAccount]) -> bool:
    """An event rests on the sources of the accounts given (``_event_accounts``): one failing source leaves it out."""
    if not all(ctx.gate.view.account_visible(account) for account in accounts):
        return False
    if _accounts_ok(ctx, accounts):
        return True
    ctx.omit("event", event.id)
    return False


def _record_event(ctx: Ctx, event, accounts: list[EventAccount]) -> list[str]:
    ctx.record("event", event)
    for a in accounts:
        ctx.record("event_account", a)
    return ctx.refs(_anchor_of(a) for a in accounts)


def _relation_sources(rel: EventRelation) -> list:
    return list(rel.sources.all())


def _relation_cleared(ctx: Ctx, rel: EventRelation) -> bool:
    if all(ctx.gate.source_ok(use=s.evidence_use, anchor=s.anchor) for s in _relation_sources(rel)):
        return True
    ctx.omit("event_relation", rel.id)
    return False
