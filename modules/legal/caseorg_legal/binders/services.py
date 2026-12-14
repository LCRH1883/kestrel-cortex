"""Case aliases, binder mapping, freezing and two-way paper lookup.

Public contract used by other apps (keep names and signatures stable):

    aliases_for(proceeding, evidence_item) -> list[dict]
    placements_for(proceeding, version, page=None) -> list[dict]
    resolve(proceeding, text) -> dict
    freeze(edition, user) -> BinderEdition

Every read is filtered through documents.scope for the given proceeding: an
item or version that proceeding may not see never appears, and a revoked grant
removes its placements on the next call. Exact label and location lookup is
plain parsing plus database queries; no AI is involved.

Numbers are always labelled with what they mean:
    "PDF page"            1-based page index in a pinned document version
    "printed page label"  the page number printed on a binder leaf
    "physical leaf"       the leaf's position in the printed volume
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Callable, Iterable

from django.db import connection, transaction
from django.db.models import Max
from django.utils import timezone

from caseorg_core import audit
from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion, FamilyLink, UseGrant
from caseorg_core.review import policy

from . import chat_exhibit_links
from .models import Audience, Binder, BinderEdition, BinderLeaf, BinderPlacement, CaseAlias, CourtExhibit, RecordProfile

PDF_PAGE = "PDF page"
PRINTED = "printed page label"
LEAF = "physical leaf"
LEAF_OR_PRINTED = "physical leaf or printed page label"

MANIFEST_FORMAT = "case-organizer.binder-manifest/1"

RECORD_PROFILE_GUIDANCE: dict[str, dict] = {
    RecordProfile.PRIVATE_PREP: {
        "label": RecordProfile.PRIVATE_PREP.label,
        "rule_ref": "Internal work product",
        "audience_default": Audience.PRIVATE,
        "required_sections": [
            "Working index",
            "Annotated documents & notes",
            "Draft argument / examination outlines",
        ],
        "excluded_items": [
            "Do not file or serve as a formal court record",
        ],
    },
    RecordProfile.PAPER_APP_RECORD: {
        "label": RecordProfile.PAPER_APP_RECORD.label,
        "rule_ref": "BC Supreme Court Civil Rules, Rule 8-1(15)",
        "audience_default": Audience.SHAREABLE,
        "required_sections": [
            "Title page (style of proceeding, parties, hearing date & time estimate)",
            "Index",
            "Notice of Application",
            "Application Response(s)",
            "Affidavits relied on",
            "Written argument (if application > 2 hours or directed)",
            "Draft order (if required)",
        ],
        "excluded_items": [
            "Affidavits of service",
            "Copies of authorities (unless consented/directed)",
            "Written argument where time estimate is 2 hours or less (unless directed)",
        ],
    },
    RecordProfile.PD72_ELECTRONIC: {
        "label": RecordProfile.PD72_ELECTRONIC.label,
        "rule_ref": "BC Supreme Court Practice Direction PD-72",
        "audience_default": Audience.SHAREABLE,
        "required_sections": [
            "Title page & hyperlinked index",
            "Notice of Application & Application Response(s)",
            "Affidavits relied on",
            "Copies of relied-on authorities (single searchable, bookmarked, hyperlinked PDF)",
            "Draft order",
        ],
        "excluded_items": [
            "Applications > 30 min or not before an associate judge",
            "Affidavits of service",
            "Unbookmarked or non-searchable scanned PDFs",
        ],
    },
    RecordProfile.PETITION_RECORD: {
        "label": RecordProfile.PETITION_RECORD.label,
        "rule_ref": "BC Supreme Court Civil Rules, Rule 16-1(11)",
        "audience_default": Audience.SHAREABLE,
        "required_sections": [
            "Title page & index",
            "Petition",
            "Response(s) to Petition",
            "Affidavits relied on",
            "Written argument (if hearing > 2 hours or directed)",
        ],
        "excluded_items": [
            "Affidavits of service",
            "Copies of authorities (file separately unless directed)",
        ],
    },
    RecordProfile.CONDENSED_BOOK: {
        "label": RecordProfile.CONDENSED_BOOK.label,
        "rule_ref": "BC Supreme Court Practice Direction PD-75",
        "audience_default": Audience.SHAREABLE,
        "required_sections": [
            "Table of contents",
            "Key excerpts of pleadings, affidavits & transcripts referred to in oral argument",
            "Key excerpts of relied-on authorities (tabbed/highlighted)",
        ],
        "excluded_items": [
            "Full copies of documents already in the main record (excerpts only)",
            "New evidence not in the record",
        ],
    },
    RecordProfile.TRIAL_RECORD: {
        "label": RecordProfile.TRIAL_RECORD.label,
        "rule_ref": "BC Supreme Court Civil Rules, Rule 12-3",
        "audience_default": Audience.SHAREABLE,
        "required_sections": [
            "Index",
            "Pleadings (Notice of Civil Claim, Response, Counterclaim, Reply)",
            "Particulars & Case Plan Order (if any)",
            "Orders affecting the conduct of the trial",
            "Trial brief(s) (if applicable)",
        ],
        "excluded_items": [
            "Affidavits and exhibits (belong in trial document book)",
            "Copies of authorities",
            "Affidavits of service",
        ],
    },
    RecordProfile.TRIAL_DOC_BOOK: {
        "label": RecordProfile.TRIAL_DOC_BOOK.label,
        "rule_ref": "BC Supreme Court Civil Rules, Part 12",
        "audience_default": Audience.SHAREABLE,
        "required_sections": [
            "Index of documents / authorities",
            "Agreed or proposed trial documents (tabbed & numbered)",
            "Relied-on case law & statutory authorities (Book of Authorities)",
        ],
        "excluded_items": [
            "Privileged documents",
            "Unproduced or undisclosed documents without leave",
        ],
    },
}


def profile_guidance(record_profile: str) -> dict:
    """Return rule-profile guidance for a Binder.record_profile value."""
    return RECORD_PROFILE_GUIDANCE.get(record_profile, RECORD_PROFILE_GUIDANCE[RecordProfile.PRIVATE_PREP])


class FrozenEditionError(Exception):
    """The edition is frozen; nothing in it may change."""


class MappingError(ValueError):
    """A requested mapping is invalid (bad range, collision, out of scope)."""


# --------------------------------------------------------------------- scope


class _Scope:
    """Per-request cache over documents.scope for one proceeding."""

    def __init__(self, proceeding):
        self.proceeding = proceeding
        self._item_ids: set[int] | None = None
        self._versions: dict[int, set[int]] = {}

    def item_visible(self, item_id: int) -> bool:
        if self._item_ids is None:
            self._item_ids = set(scope.visible_items(self.proceeding).values_list("pk", flat=True))
        return item_id in self._item_ids

    def version_visible(self, version: DocumentVersion | None) -> bool:
        if version is None:
            return False
        item_id = version.evidence_item_id
        if not self.item_visible(item_id):
            return False
        if item_id not in self._versions:
            self._versions[item_id] = set(
                scope.visible_versions(self.proceeding, version.evidence_item).values_list("pk", flat=True)
            )
        return version.pk in self._versions[item_id]


def _version_visible(proceeding, version: DocumentVersion) -> bool:
    return _Scope(proceeding).version_visible(version)


# ------------------------------------------------------------------- aliases


def aliases_for(proceeding, evidence_item) -> list[dict]:
    """This proceeding's own labels for an item, or [] if the item is not visible here."""
    if not _Scope(proceeding).item_visible(evidence_item.pk):
        return []
    return [alias_dict(a) for a in CaseAlias.objects.filter(proceeding=proceeding, evidence_item=evidence_item)]


def alias_dict(alias: CaseAlias) -> dict:
    return {
        "id": alias.id,
        "label": alias.label,
        "namespace": alias.namespace,
        "issuer": alias.issuer,
        "notes": alias.notes,
    }


def _alias_map(proceeding) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {}
    for item_id, label in CaseAlias.objects.filter(proceeding=proceeding).values_list("evidence_item_id", "label"):
        out.setdefault(item_id, []).append(label)
    return out


def create_alias(proceeding, evidence_item, *, label: str, namespace="", issuer="", notes="") -> CaseAlias:
    if not _Scope(proceeding).item_visible(evidence_item.pk):
        raise MappingError("That evidence item is not available in this proceeding.")
    label = _clean(label)
    if not label:
        raise MappingError("Enter a label.")
    if CaseAlias.objects.filter(proceeding=proceeding, label__iexact=label).exists():
        raise MappingError(f"{label} is already used in {proceeding.code}.")
    return CaseAlias.objects.create(
        proceeding=proceeding, evidence_item=evidence_item, label=label,
        namespace=namespace.strip(), issuer=issuer.strip(), notes=notes,
    )


# ---------------------------------------------------------------- claim uses

# Providers return [{"claim": "A12", "title": "...", ...}] for a version/page in
# a proceeding. The evidence-use owner registers one; until then results are [].
ClaimUseProvider = Callable[[object, DocumentVersion, "int | None"], list]
_CLAIM_USE_PROVIDERS: list[ClaimUseProvider] = []


def register_claim_use_provider(fn: ClaimUseProvider) -> ClaimUseProvider:
    if fn not in _CLAIM_USE_PROVIDERS:
        _CLAIM_USE_PROVIDERS.append(fn)
    return fn


def _claim_uses(proceeding, version: DocumentVersion | None, page: int | None) -> list:
    if version is None:
        return []
    uses: list = []
    for fn in _CLAIM_USE_PROVIDERS:
        try:
            uses.extend(fn(proceeding, version, page) or [])
        except Exception:  # a broken provider must never break paper lookup
            continue
    return uses


# ---------------------------------------------------------------- placements


def _leaf_qs(proceeding):
    return BinderLeaf.objects.filter(edition__binder__proceeding=proceeding).select_related(
        "edition__binder", "version__evidence_item"
    )


def _passage_leaf_ids(leaf_ids: Iterable[int]) -> set[int]:
    return set(BinderPlacement.objects.filter(leaf_id__in=list(leaf_ids)).values_list("leaf_id", flat=True))


def _leaf_dict(leaf: BinderLeaf, *, aliases: dict[int, list[str]], passages: set[int],
               interpretation: str | None = None, proceeding=None, with_uses: bool = False) -> dict:
    edition = leaf.edition
    version = leaf.version
    item = version.evidence_item if version else None
    item_aliases = aliases.get(item.pk, []) if item else []
    out = {
        "leaf_id": leaf.id,
        "edition_id": edition.id,
        "edition": edition.number,
        "binder_id": edition.binder_id,
        "binder": edition.binder.title,
        "frozen": edition.is_frozen,
        "volume": leaf.volume,
        "tab": leaf.tab,
        "leaf": leaf.leaf,
        "printed_label": leaf.printed_label,
        "leaf_kind": leaf.kind,
        "note": leaf.note,
        "label": item.label if item else None,
        "title": item.title if item else None,
        "alias": item_aliases[0] if item_aliases else None,
        "aliases": item_aliases,
        "version": version.number if version else None,
        "source_page": leaf.source_page,
        "passage": leaf.id in passages,
    }
    if interpretation:
        out["interpretation"] = interpretation
    if with_uses:
        out["claim_uses"] = _claim_uses(proceeding, version, leaf.source_page)
    return out


def _sort_key(row: dict):
    return (row["binder"].lower(), row["binder_id"], row["edition"], row["volume"], row["leaf"])


def placements_for(proceeding, version, page=None) -> list[dict]:
    """Every binder leaf in this proceeding that prints `version` (optionally one PDF page).

    Each dict has at least {edition, binder, volume, tab, leaf, printed_label,
    source_page, frozen}. Passage-level placements (BinderPlacement) that cover
    the page are included too, and flagged with "passage": true.
    """
    if not _version_visible(proceeding, version):
        return []
    leaves = _leaf_qs(proceeding).filter(version=version)
    if page is not None:
        leaves = leaves.filter(source_page=page)
    leaves = list(leaves)
    seen = {leaf.id for leaf in leaves}
    extra = BinderPlacement.objects.filter(edition__binder__proceeding=proceeding, version=version)
    if page is not None:
        extra = extra.filter(page_start__lte=page, page_end__gte=page)
    for placement in extra.select_related("leaf__edition__binder", "leaf__version__evidence_item"):
        if placement.leaf_id not in seen:
            seen.add(placement.leaf_id)
            leaves.append(placement.leaf)
    aliases = _alias_map(proceeding)
    passages = _passage_leaf_ids(seen)
    rows = [_leaf_dict(leaf, aliases=aliases, passages=passages) for leaf in leaves]
    rows.sort(key=_sort_key)
    return rows


# ------------------------------------------------------------------ resolve

DASHES = re.compile(r"[‐‑‒–—―−﹘﹣－]")


def _clean(text: str) -> str:
    text = DASHES.sub("-", text or "")
    text = text.replace(" ", " ")
    return re.sub(r"\s+", " ", text).strip()


def normalize(text: str) -> str:
    """Lower-case, unify dash variants, collapse spacing and spaces around dashes/slashes."""
    text = _clean(text).lower()
    text = re.sub(r"\s*([-/])\s*", r"\1", text)
    return text


def _key(text: str) -> str:
    """Comparison key for labels: case, spaces and punctuation ignored."""
    return re.sub(r"[\s\-_./#]", "", (text or "").upper())


def _tab_key(tab: str) -> str:
    tab = (tab or "").strip().lower()
    return tab.lstrip("0") or ("0" if tab else "")


def _label_key(label: str) -> str:
    return _tab_key(_key(label))


EV_LABEL = re.compile(r"^ev-?(\d{1,8})$")
EXHIBIT = re.compile(r"^(?:exhibit|exh|ex)(?:\s*no)?\s*-?\s*([a-z0-9][a-z0-9-]*)$")
FORWARD_TAIL = re.compile(
    r"^(?P<head>.+?)"
    r"(?:\s+(?:version|ver|v)\s*(?P<v>\d+))?"
    r"(?:\s+(?:pdf\s*page|pdf\s*p|page|pg|pp|p)\s*(?P<p>\d+))?$"
)


def _none(query: str, message: str, interpretation: str | None = None) -> dict:
    return {"kind": "none", "query": query, "interpretation": interpretation, "candidates": [], "message": message}


def resolve(proceeding, text) -> dict:
    """Resolve an evidence label, case alias, court exhibit or paper location.

    Returns {kind: forward|reverse|ambiguous|none, query, interpretation,
    candidates: [...], message, item?, matched?}. Each candidate carries
    label, alias, version, source_page (PDF page), edition, binder, volume,
    tab, leaf (physical leaf), printed_label, leaf_kind, interpretation and
    claim_uses.
    """
    query = _clean(text or "")
    q = normalize(query)
    if not q:
        return _none(query, "Type an evidence label, case label, exhibit number or a binder location.")
    sc = _Scope(proceeding)

    forward = _resolve_forward(proceeding, sc, query, q)
    if forward is not None:
        return forward

    location = _parse_location(q)
    if location is None:
        return _none(query, f"Nothing in {proceeding.code} matches “{query}”.")
    return _resolve_reverse(proceeding, sc, query, location)


# ---- forward: label → paper


def _find_item(proceeding, sc: _Scope, head: str):
    """Return (item, matched) for an evidence label, case alias or court exhibit, scoped."""
    # Case alias (exact, ignoring case/spacing/dash style). Aliases of items not visible here never match.
    key = _key(head)
    for alias in CaseAlias.objects.filter(proceeding=proceeding).select_related("evidence_item"):
        if _key(alias.label) == key and sc.item_visible(alias.evidence_item_id):
            return alias.evidence_item, {"type": "case alias", "text": alias.label}
    # Global evidence label.
    m = EV_LABEL.match(head)
    labels = {head.upper()}
    if m:
        labels.add(f"EV-{int(m.group(1)):04d}")
        labels.add(f"EV-{m.group(1)}")
    item = scope.visible_items(proceeding).filter(label__in=[l.upper() for l in labels]).first()
    if item is None and m is None:
        item = scope.visible_items(proceeding).filter(label__iexact=head).first()
    if item is not None:
        return item, {"type": "evidence label", "text": item.label}
    # Court exhibit designation.
    m = EXHIBIT.match(head)
    if m:
        want = _label_key(m.group(1))
        for ex in CourtExhibit.objects.filter(proceeding=proceeding).select_related("evidence_item"):
            designation = re.sub(r"^(?:exhibit|exh|ex)\.?\s*(?:no\.?\s*)?", "", ex.designation.strip(), flags=re.I)
            if _label_key(designation) == want and sc.item_visible(ex.evidence_item_id):
                return ex.evidence_item, {
                    "type": "court exhibit", "text": ex.designation, "hearing": ex.hearing,
                    "status": ex.status, "version": ex.version.number if ex.version else None,
                }
    return None, None


def _resolve_forward(proceeding, sc: _Scope, query: str, q: str) -> dict | None:
    item, matched = _find_item(proceeding, sc, q)
    version_no = page = None
    if item is None:
        m = FORWARD_TAIL.match(q)
        if not m or not (m.group("v") or m.group("p")):
            return None
        item, matched = _find_item(proceeding, sc, m.group("head").strip())
        if item is None:
            return None
        version_no = int(m.group("v")) if m.group("v") else None
        page = int(m.group("p")) if m.group("p") else None

    versions = list(scope.visible_versions(proceeding, item).select_related("evidence_item").order_by("number"))
    if version_no is None and matched.get("version"):
        version_no = matched["version"]
    if version_no is not None:
        versions = [v for v in versions if v.number == version_no]
        if not versions:
            return _none(query, f"{item.label} has no version {version_no} available in {proceeding.code}.", PDF_PAGE)

    aliases = _alias_map(proceeding)
    item_aliases = aliases.get(item.pk, [])
    rows: list[dict] = []
    for version in versions:
        for row in placements_for(proceeding, version, page):
            row["interpretation"] = PDF_PAGE
            row["claim_uses"] = _claim_uses(proceeding, version, row["source_page"])
            rows.append(row)
    # The cited passage first, then binder order.
    rows.sort(key=lambda r: (not r["passage"],) + _sort_key(r))

    where = f"PDF page {page}" if page else "this document"
    if rows:
        message = f"{item.label} ({', '.join(item_aliases) or 'no case label'}): {len(rows)} binder location(s) for {where}."
    else:
        message = f"No binder placement in {proceeding.code} for {item.label}" + (f", PDF page {page}." if page else ".")
    return {
        "kind": "forward",
        "query": query,
        "interpretation": PDF_PAGE,
        "matched": matched,
        "item": {
            "label": item.label,
            "title": item.title,
            "aliases": [alias_dict(a) for a in CaseAlias.objects.filter(proceeding=proceeding, evidence_item=item)],
            "versions": [v.number for v in versions],
            "version": version_no,
            "page": page,
            "claim_uses": _claim_uses(proceeding, versions[-1], page) if versions else [],
        },
        "candidates": rows,
        "message": message,
    }


# ---- reverse: paper → source

POSITIONAL = [
    # V2/T7/143, E1/V2/T7/143, vol2/tab7/leaf143
    re.compile(
        r"^(?:(?:edition|ed|e)(?P<edition>\d+)/)?(?:volume|vol|v)(?P<volume>\d+)/(?:tab|t)(?P<tab>[a-z0-9]+)/"
        r"(?:leaf|l|p)?(?P<leaf>\d+)$"
    ),
    # 1-2-7-143 (edition-volume-tab-leaf)
    re.compile(r"^(?P<edition>\d+)[-/](?P<volume>\d+)[-/](?P<tab>[a-z0-9]+)[-/](?P<leaf>\d+)$"),
    # 2-7-143 (volume-tab-leaf)
    re.compile(r"^(?P<volume>\d+)[-/](?P<tab>[a-z0-9]+)[-/](?P<leaf>\d+)$"),
]

TOKEN = re.compile(
    r"(?P<edition>\b(?:edition|edn|ed|e)\s*(?:no\s*)?(?P<edition_n>\d+)\b)"
    r"|(?P<volume>\b(?:volume|vol|v)\s*(?P<volume_n>\d+)\b)"
    r"|(?P<tab>\b(?:tab|t)\s*(?P<tab_n>[a-z]?\d+[a-z]?|[a-z])\b)"
    r"|(?P<leaf>\b(?:binder\s+leaf|physical\s+page|physical\s+p|leaves|leaf|lf|l)\s*(?P<leaf_n>\d+)\b)"
    r"|(?P<printed>\b(?:printed\s+page\s+label|printed\s+page|printed\s+label|printed\s+no|printed|label)"
    r"\s*(?P<printed_n>[a-z0-9]+(?:-[a-z0-9]+)?)\b)"
    r"|(?P<page>\b(?:page|pg|pp|p)\s*(?P<page_n>\d+)\b)"
    r"|(?P<num>\b(?P<num_n>\d+)\b)"
)
FILLER = re.compile(r"^(?:\s|,|;|:|\.|#|/|-|and|at|in|of|on|the|binder)*$")


def _parse_location(q: str) -> dict | None:
    """Parse a paper location into {edition, volume, tab, leaf, printed, page}; None if it isn't one."""
    for pattern in POSITIONAL:
        m = pattern.match(q)
        if m:
            d = m.groupdict()
            return {
                "edition": int(d["edition"]) if d.get("edition") else None,
                "volume": int(d["volume"]),
                "tab": d["tab"],
                "leaf": int(d["leaf"]),
                "printed": None,
                "page": None,
            }
    text = re.sub(r"[.,;:#]", " ", q)
    out: dict = {"edition": None, "volume": None, "tab": None, "leaf": None, "printed": None, "page": None}
    pos = 0
    found = False
    for m in TOKEN.finditer(text):
        if not FILLER.match(text[pos:m.start()]):
            return None
        pos = m.end()
        kind = m.lastgroup and next(k for k in ("edition", "volume", "tab", "leaf", "printed", "page", "num") if m.group(k))
        value = m.group(f"{kind}_n")
        if kind == "num":
            # A bare number: a page/leaf after a tab or volume, or on its own.
            if out["leaf"] is not None or out["printed"] is not None or out["page"] is not None:
                return None
            kind = "page"
        if out[kind] is not None:
            return None
        out[kind] = int(value) if kind in {"edition", "volume", "leaf", "page"} else value
        found = True
    if not found or not FILLER.match(text[pos:]):
        return None
    return out


def _resolve_reverse(proceeding, sc: _Scope, query: str, loc: dict) -> dict:
    leaves = _leaf_qs(proceeding)
    if loc["edition"] is not None:
        leaves = leaves.filter(edition__number=loc["edition"])
    if loc["volume"] is not None:
        leaves = leaves.filter(volume=loc["volume"])
    leaves = list(leaves)
    if loc["tab"] is not None:
        want = _tab_key(loc["tab"])
        leaves = [leaf for leaf in leaves if _tab_key(leaf.tab) == want]

    if loc["leaf"] is not None:
        modes = [(LEAF, loc["leaf"])]
    elif loc["printed"] is not None:
        modes = [(PRINTED, loc["printed"])]
    elif loc["page"] is not None:
        # "page 88" in a binder could mean the physical leaf or the printed number: try both, label each.
        modes = [(LEAF, loc["page"]), (PRINTED, str(loc["page"]))]
    else:
        modes = [(LEAF, None)]  # e.g. "vol 2 tab 7": every leaf in that tab
    asked = LEAF_OR_PRINTED if len(modes) == 2 else modes[0][0]

    hits: dict[int, tuple[BinderLeaf, str]] = {}
    for interpretation, value in modes:
        for leaf in leaves:
            if value is None:
                match = True
            elif interpretation == LEAF:
                match = leaf.leaf == value
            else:
                match = leaf.printed_label != "" and _label_key(leaf.printed_label) == _label_key(str(value))
            if match and leaf.id not in hits:
                hits[leaf.id] = (leaf, interpretation)

    # Scope: a source leaf whose version this proceeding may not see is dropped entirely.
    visible = [(leaf, i) for leaf, i in hits.values() if leaf.kind != BinderLeaf.Kind.SOURCE or sc.version_visible(leaf.version)]
    aliases = _alias_map(proceeding)
    passages = _passage_leaf_ids(leaf.id for leaf, _ in visible)
    rows = [
        _leaf_dict(leaf, aliases=aliases, passages=passages, interpretation=i, proceeding=proceeding, with_uses=True)
        for leaf, i in visible
    ]
    rows.sort(key=_sort_key)

    interpretations = {r["interpretation"] for r in rows}
    interpretation = interpretations.pop() if len(interpretations) == 1 else asked
    location = _describe(loc)
    if not rows:
        return {**_none(query, f"No binder leaf in {proceeding.code} matches {location}.", asked), "location": loc}
    kind = "reverse" if len(rows) == 1 else "ambiguous"
    if kind == "reverse":
        r = rows[0]
        target = (f"{r['label']} v{r['version']}, PDF page {r['source_page']}" if r["label"]
                  else f"a {r['leaf_kind']} leaf")
        message = f"{location} is {target}."
    else:
        message = f"{len(rows)} leaves match {location}. Pick the one you mean."
    return {
        "kind": kind,
        "query": query,
        "interpretation": interpretation,
        "location": loc,
        "candidates": rows,
        "message": message,
    }


def _describe(loc: dict) -> str:
    parts = []
    if loc["edition"] is not None:
        parts.append(f"edition {loc['edition']}")
    if loc["volume"] is not None:
        parts.append(f"volume {loc['volume']}")
    if loc["tab"] is not None:
        parts.append(f"tab {loc['tab'].upper()}")
    if loc["leaf"] is not None:
        parts.append(f"binder leaf {loc['leaf']}")
    if loc["printed"] is not None:
        parts.append(f"printed page label {loc['printed']}")
    if loc["page"] is not None:
        parts.append(f"page {loc['page']} (binder leaf or printed label)")
    return ", ".join(parts) or "that location"


# ------------------------------------------------------------- mapping edits


def court_privilege_problem(proceeding, version: DocumentVersion) -> str | None:
    """Privilege is the user's "not for court" tag: a privileged item never goes into
    a binder shared with the court, nor becomes a court exhibit. Private binders may
    hold anything the user can see."""
    flag = policy.privilege_block(proceeding, version=version)
    if flag is None:
        # An exhibit copy of chat messages whose chat or messages were tagged or marked since it was made.
        return chat_exhibit_links.court_problem(proceeding, version)
    label = version.evidence_item.label
    if flag == policy.PRIVILEGE_ASSERTED:
        why = "is marked privileged"
    elif flag == policy.PRIVILEGE_DISPUTED:
        why = "has disputed privilege"
    else:
        why = "is flagged as possibly privileged and still needs your review"
    return f"{label} {why}, so it can't be used in court. Use a private binder, or change its privilege review first."


def court_messages_problem(anchor) -> str | None:
    """The same tag on some messages of a chat: a passage that includes one stays out of court papers."""
    seqs = policy.marked_in_anchor(anchor)
    if not seqs:
        return None
    listed = ", ".join(str(s) for s in seqs[:20]) + ("…" if len(seqs) > 20 else "")
    return (f"{anchor.version.evidence_item.label}: {'message' if len(seqs) == 1 else 'messages'} {listed} "
            f"{'is' if len(seqs) == 1 else 'are'} marked not for court, so this passage can't be used in court. "
            "Choose a passage without them, use a private binder, or remove the mark first.")


def _check_court_use(edition: BinderEdition, proceeding, version: DocumentVersion, anchor=None) -> None:
    if edition.binder.audience == Audience.SHAREABLE:
        problem = court_privilege_problem(proceeding, version) or court_messages_problem(anchor)
        if problem:
            raise MappingError(problem)


def _check_draft(edition: BinderEdition) -> None:
    if edition.is_frozen:
        raise FrozenEditionError(f"Edition {edition.number} is frozen. Create a new edition to change the mapping.")


def _bump(label: str, step: int) -> str:
    """'1' + 2 → '3'; 'A-7' + 2 → 'A-9'; a label without trailing digits repeats unchanged."""
    m = re.match(r"^(.*?)(\d+)$", label)
    if not m:
        return label
    digits = m.group(2)
    return f"{m.group(1)}{int(digits) + step:0{len(digits)}d}"


def _page_count(version: DocumentVersion) -> int | None:
    run = version.extraction_runs.exclude(page_count__isnull=True).order_by("-generation").first()
    return run.page_count if run else None


def new_edition(binder: Binder, *, copy_from: BinderEdition | None = None, print_settings=None) -> BinderEdition:
    """Next edition of a binder; optionally start from an earlier edition's map."""
    with transaction.atomic():
        Binder.objects.select_for_update().filter(pk=binder.pk).first()
        number = (binder.editions.aggregate(n=Max("number"))["n"] or 0) + 1
        edition = BinderEdition.objects.create(binder=binder, number=number, print_settings=print_settings or {})
        if copy_from is not None:
            if copy_from.binder_id != binder.pk:
                raise MappingError("Copy only from an edition of the same binder.")
            mapping = {}
            for leaf in copy_from.leaves.all():
                old_id = leaf.pk
                leaf.pk = None
                leaf.edition = edition
                leaf.save()
                mapping[old_id] = leaf
            for placement in copy_from.placements.all():
                placement.pk = None
                placement.edition = edition
                placement.leaf = mapping[placement.leaf_id]
                placement.save()
        return edition


@transaction.atomic
def add_leaves(
    edition: BinderEdition,
    *,
    volume: int,
    tab: str,
    leaf_start: int,
    leaf_end: int | None = None,
    kind: str = BinderLeaf.Kind.SOURCE,
    version: DocumentVersion | None = None,
    page_start: int | None = None,
    printed_label: str = "",
    note: str = "",
    proceeding=None,
) -> list[BinderLeaf]:
    """Map one leaf or a run of consecutive leaves.

    For source leaves, leaves leaf_start..leaf_end show PDF pages
    page_start..page_start+n-1 of `version`. `printed_label` is the label on the
    first leaf; trailing digits count up across the range ("1" → 1, 2, 3...).
    """
    edition = BinderEdition.objects.select_for_update().select_related("binder__proceeding").get(pk=edition.pk)
    _check_draft(edition)
    proceeding = proceeding or edition.binder.proceeding
    leaf_end = leaf_end if leaf_end is not None else leaf_start
    if volume < 1 or leaf_start < 1 or leaf_end < leaf_start:
        raise MappingError("Volume and leaves start at 1, and the last leaf can't come before the first.")
    count = leaf_end - leaf_start + 1
    if count > 2000:
        raise MappingError("Map at most 2000 leaves at a time.")
    if kind not in BinderLeaf.Kind.values:
        raise MappingError("Unknown leaf type.")
    if kind == BinderLeaf.Kind.SOURCE:
        if version is None or page_start is None:
            raise MappingError("A source leaf needs an evidence version and a PDF page.")
        if not _version_visible(proceeding, version):
            raise MappingError("That version is not available in this proceeding.")
        if page_start < 1:
            raise MappingError("PDF pages start at 1.")
        _check_court_use(edition, proceeding, version)
        pages = _page_count(version)
        if pages is not None and page_start + count - 1 > pages:
            raise MappingError(
                f"{version.evidence_item.label} v{version.number} has {pages} PDF page(s); "
                f"leaves {leaf_start}–{leaf_end} would need pages {page_start}–{page_start + count - 1}."
            )
    else:
        version, page_start = None, None

    taken = list(
        edition.leaves.filter(volume=volume, leaf__gte=leaf_start, leaf__lte=leaf_end).values_list("leaf", flat=True)
    )
    if taken:
        shown = ", ".join(str(n) for n in sorted(taken)[:10])
        raise MappingError(f"Volume {volume} already has leaf {shown}. Remove it first or choose other leaves.")

    printed_label = (printed_label or "").strip()
    leaves = [
        BinderLeaf(
            edition=edition, volume=volume, tab=(tab or "").strip(), leaf=leaf_start + i,
            printed_label=_bump(printed_label, i) if printed_label else "",
            kind=kind, version=version,
            source_page=(page_start + i) if version else None, note=note.strip(),
        )
        for i in range(count)
    ]
    return BinderLeaf.objects.bulk_create(leaves)


@transaction.atomic
def place_family(
    edition: BinderEdition,
    *,
    proceeding,
    parent_version: DocumentVersion,
    volume: int,
    tab: str,
    leaf_start: int,
    include_attachments: bool = True,
    skip_privileged: bool = False,
    printed_label: str = "",
    note: str = "",
) -> dict:
    """Place an email (its fixed PDF reading copy) and optionally its visible attachments
    consecutively starting at `leaf_start`.

    Per-item privilege is enforced on shareable binders: the email and each
    attachment are checked independently. If an attachment is privileged on a
    shareable binder, raises MappingError unless `skip_privileged=True`.
    Attachments without a fixed/PDF page count are skipped and reported.
    """
    edition = BinderEdition.objects.select_for_update().select_related("binder__proceeding").get(pk=edition.pk)
    _check_draft(edition)
    proceeding = proceeding or edition.binder.proceeding
    if not _version_visible(proceeding, parent_version):
        raise MappingError("That version is not available in this proceeding.")
    _check_court_use(edition, proceeding, parent_version)
    parent_pages = _page_count(parent_version)
    if not parent_pages:
        raise MappingError(
            f"{parent_version.evidence_item.label} v{parent_version.number} has no fixed PDF pages to place in a binder."
        )

    queue: list[tuple[DocumentVersion, int, str]] = [(parent_version, parent_pages, "email")]
    skipped: list[dict] = []

    if include_attachments:
        sc = _Scope(proceeding)
        links = (
            FamilyLink.objects.filter(
                parent_version=parent_version,
                role__in=[FamilyLink.Role.ATTACHMENT, FamilyLink.Role.EMBEDDED_MESSAGE],
            )
            .select_related("child_version__evidence_item")
            .order_by("locator", "occurrence", "id")
        )
        seen_versions: set[int] = {parent_version.pk}
        for link in links:
            child_v = link.child_version
            if child_v is None or child_v.pk in seen_versions or not sc.version_visible(child_v):
                continue
            seen_versions.add(child_v.pk)
            if edition.binder.audience == Audience.SHAREABLE:
                problem = court_privilege_problem(proceeding, child_v)
                if problem:
                    if skip_privileged:
                        skipped.append({
                            "label": child_v.evidence_item.label,
                            "version": child_v.number,
                            "reason": "privileged",
                            "detail": problem,
                        })
                        continue
                    raise MappingError(problem)
            pages = _page_count(child_v)
            if not pages:
                skipped.append({
                    "label": child_v.evidence_item.label,
                    "version": child_v.number,
                    "reason": "no_pages",
                    "detail": f"{child_v.evidence_item.label} has no PDF page count yet.",
                })
                continue
            queue.append((child_v, pages, link.role))

    cursor = leaf_start
    label_offset = 0
    placed: list[dict] = []
    for ver, pages, role in queue:
        first_printed = _bump(printed_label.strip(), label_offset) if printed_label.strip() else ""
        created = add_leaves(
            edition,
            volume=volume,
            tab=tab,
            leaf_start=cursor,
            leaf_end=cursor + pages - 1,
            kind=BinderLeaf.Kind.SOURCE,
            version=ver,
            page_start=1,
            printed_label=first_printed,
            note=note,
            proceeding=proceeding,
        )
        placed.append({
            "label": ver.evidence_item.label,
            "version": ver.number,
            "role": role,
            "leaf_start": cursor,
            "leaf_end": cursor + pages - 1,
            "pages": pages,
            "leaf_count": len(created),
        })
        cursor += pages
        label_offset += pages

    return {"placed": placed, "skipped": skipped, "next_leaf": cursor}


@transaction.atomic
def add_placement(edition: BinderEdition, leaf: BinderLeaf, *, version: DocumentVersion, page_start: int,
                  page_end: int | None = None, anchor=None, proceeding=None) -> BinderPlacement:
    edition = BinderEdition.objects.select_for_update().select_related("binder__proceeding").get(pk=edition.pk)
    _check_draft(edition)
    proceeding = proceeding or edition.binder.proceeding
    if leaf.edition_id != edition.pk:
        raise MappingError("That leaf belongs to another edition.")
    if not _version_visible(proceeding, version):
        raise MappingError("That version is not available in this proceeding.")
    if anchor is not None and anchor.version_id != version.pk:
        raise MappingError("The passage belongs to a different version.")
    _check_court_use(edition, proceeding, version, anchor)
    page_end = page_end or page_start
    return BinderPlacement.objects.create(
        edition=edition, leaf=leaf, anchor=anchor, version=version, page_start=page_start, page_end=page_end
    )


@transaction.atomic
def delete_leaf(edition: BinderEdition, leaf: BinderLeaf) -> None:
    edition = BinderEdition.objects.select_for_update().get(pk=edition.pk)
    _check_draft(edition)
    if leaf.edition_id != edition.pk:
        raise MappingError("That leaf belongs to another edition.")
    leaf.placements.all().delete()
    leaf.delete()


# ------------------------------------------------------------------- freeze


def _canonical(data) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def build_manifest(edition: BinderEdition) -> dict:
    """Deterministic description of the print map: order, versions, blob hashes, pages, audience."""
    binder = edition.binder
    leaves = list(
        edition.leaves.select_related("version__evidence_item", "version__blob").order_by("volume", "leaf")
    )
    sources: dict[int, dict] = {}
    rows = []
    for leaf in leaves:
        row = {
            "volume": leaf.volume,
            "tab": leaf.tab,
            "leaf": leaf.leaf,
            "printed_label": leaf.printed_label,
            "kind": leaf.kind,
            "note": leaf.note,
            "evidence_label": None,
            "version": None,
            "version_id": None,
            "blob_sha256": None,
            "source_page": None,
        }
        if leaf.version is not None:
            v = leaf.version
            row.update({
                "evidence_label": v.evidence_item.label,
                "version": v.number,
                "version_id": v.id,
                "blob_sha256": v.blob.sha256,
                "source_page": leaf.source_page,
            })
            src = sources.setdefault(v.id, {
                "evidence_label": v.evidence_item.label, "version": v.number, "version_id": v.id,
                "blob_sha256": v.blob.sha256, "pages": [],
            })
            src["pages"].append(leaf.source_page)
        rows.append(row)
    placements = [
        {
            "volume": p.leaf.volume, "leaf": p.leaf.leaf, "version_id": p.version_id,
            "page_start": p.page_start, "page_end": p.page_end, "anchor_id": p.anchor_id,
        }
        for p in edition.placements.select_related("leaf").order_by("leaf__volume", "leaf__leaf", "page_start", "id")
    ]
    return {
        "format": MANIFEST_FORMAT,
        "proceeding": binder.proceeding.code,
        "binder": {"id": binder.id, "title": binder.title, "purpose": binder.purpose,
                   "hearing": binder.hearing, "audience": binder.audience},
        "edition": edition.number,
        "print_settings": edition.print_settings or {},
        "leaves": rows,
        "placements": placements,
        "sources": list(sources.values()),
    }


def manifest_sha256(manifest: dict) -> str:
    return hashlib.sha256(_canonical(manifest)).hexdigest()


def verify_for_freeze(edition: BinderEdition) -> list[str]:
    """Problems that block freezing; [] means the edition can be frozen."""
    proceeding = edition.binder.proceeding
    sc = _Scope(proceeding)
    problems = []
    leaves = list(edition.leaves.select_related("version__evidence_item"))
    if not leaves:
        problems.append("The edition has no leaves yet.")
    shareable = edition.binder.audience == Audience.SHAREABLE
    for leaf in leaves:
        if leaf.kind != BinderLeaf.Kind.SOURCE:
            continue
        where = f"volume {leaf.volume}, tab {leaf.tab}, leaf {leaf.leaf}"
        if not sc.version_visible(leaf.version):
            problems.append(f"{where}: the source is no longer available in {proceeding.code}.")
            continue
        if shareable:
            problem = sharing_problem(proceeding, leaf.version)
            if problem:
                problems.append(f"{where}: {problem}")
    return problems


def sharing_problem(proceeding, version: DocumentVersion) -> str | None:
    """Why this copy can't be printed in a binder shared with the court, or None.

    Adding such a leaf is allowed (it is flagged in the leaf map); freezing the edition is not.
    """
    problem = court_privilege_problem(proceeding, version)
    if problem:
        return problem
    cleared = scope.visible_acquisitions(proceeding).filter(
        evidence_item=version.evidence_item, blob_id=version.blob_id,
        grants__proceeding=proceeding, grants__status=UseGrant.Status.APPROVED,
        grants__audience=UseGrant.Audience.SHAREABLE,
    ).exists()
    return None if cleared else f"{version} is not cleared for sharing."


# Activity-log actions of this module; their plain words are registered in apps.py.
AUDIT_EDITION_FROZEN = "binder.edition_frozen"
AUDIT_HEARING_PACK = "export.hearing_pack"


@transaction.atomic
def freeze(edition, user) -> BinderEdition:
    """Freeze an edition: verify it, store its deterministic manifest and hash, and lock it."""
    edition = BinderEdition.objects.select_for_update().select_related("binder__proceeding").get(pk=edition.pk)
    _check_draft(edition)
    problems = verify_for_freeze(edition)
    if problems:
        raise MappingError(" ".join(problems))
    manifest = build_manifest(edition)
    edition.manifest = manifest
    edition.manifest_sha256 = manifest_sha256(manifest)
    edition.status = BinderEdition.Status.FROZEN
    edition.frozen_at = timezone.now()
    edition.frozen_by = user
    edition.save()
    binder = edition.binder
    audit.record(user, AUDIT_EDITION_FROZEN, proceeding=binder.proceeding,
                 target=("binder edition", edition.id, f"{binder.title} ed. {edition.number}"),
                 detail={"binder": binder.id, "edition": edition.number, "audience": binder.audience,
                         "manifest_sha256": edition.manifest_sha256})
    return edition


# --------------------------------------------------------------------- index


def index_rows(proceeding, edition: BinderEdition) -> list[dict]:
    """Printable private index: one row per leaf, scoped at read time."""
    sc = _Scope(proceeding)
    aliases = _alias_map(proceeding)
    # In a binder shared with the court, flag copies that would stop the edition being frozen.
    check_sharing = edition.binder.audience == Audience.SHAREABLE and not edition.is_frozen
    sharing: dict[int, str | None] = {}
    rows = []
    for leaf in edition.leaves.select_related("version__evidence_item").order_by("volume", "leaf"):
        row = {
            "leaf_id": leaf.id,
            "volume": leaf.volume,
            "tab": leaf.tab,
            "leaf": leaf.leaf,
            "printed_label": leaf.printed_label,
            "kind": leaf.kind,
            "evidence_label": None,
            "alias": None,
            "title": {"cover": "Cover / tab sheet", "insert": "Inserted sheet", "blank": "Blank leaf"}.get(leaf.kind, ""),
            "version": None,
            "source_page": None,
            "note": leaf.note,
            "available": True,
            "sharing_problem": None,
        }
        if leaf.kind == BinderLeaf.Kind.SOURCE:
            if sc.version_visible(leaf.version):
                item = leaf.version.evidence_item
                item_aliases = aliases.get(item.pk, [])
                row.update({
                    "evidence_label": item.label,
                    "alias": item_aliases[0] if item_aliases else None,
                    "title": item.title,
                    "version": leaf.version.number,
                    "source_page": leaf.source_page,
                })
                if check_sharing:
                    if leaf.version_id not in sharing:
                        sharing[leaf.version_id] = sharing_problem(proceeding, leaf.version)
                    row["sharing_problem"] = sharing[leaf.version_id]
            else:
                row.update({"title": "Source not available in this proceeding", "available": False})
        rows.append(row)
    return rows


# ------------------------------------------------------------- synthetic purge


def _set_purge(on: bool) -> None:
    with connection.cursor() as cursor:
        cursor.execute(f"SET LOCAL binders.allow_purge = '{'on' if on else 'off'}'")


@transaction.atomic
def purge_binders(binders) -> int:
    """Delete binders including frozen editions. Only for the synthetic-data reset."""
    binders = Binder.objects.filter(pk__in=[b.pk for b in binders])
    editions = BinderEdition.objects.filter(binder__in=binders)
    _set_purge(True)  # transaction-local opt-in past the frozen-edition trigger
    try:
        BinderPlacement.objects.filter(edition__in=editions).delete()
        BinderLeaf.objects.filter(edition__in=editions).delete()
        editions.delete()
        count = binders.count()
        binders.delete()
    finally:
        _set_purge(False)
    return count


__all__ = [
    "aliases_for", "placements_for", "resolve", "freeze", "register_claim_use_provider",
    "FrozenEditionError", "MappingError", "new_edition", "add_leaves", "add_placement", "delete_leaf",
    "build_manifest", "manifest_sha256", "index_rows", "create_alias", "normalize",
]
