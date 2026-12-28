"""Two-way paper lookup: a label to its places in the binder, and a place on paper to its source."""

from __future__ import annotations

import re

from caseorg_core.documents import scope

from .models import BinderLeaf, CaseAlias, CourtExhibit
from .placements import (
    _Scope, _alias_map, _claim_uses, _clean, _leaf_dict, _leaf_qs, _passage_leaf_ids, _sort_key, alias_dict,
    placements_for,
)

PDF_PAGE = "PDF page"
PRINTED = "printed page label"
LEAF = "physical leaf"
LEAF_OR_PRINTED = "physical leaf or printed page label"


# ------------------------------------------------------------------ resolve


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
    items = scope.own_first(scope.visible_items(proceeding), proceeding)
    item = items.filter(label__in=[l.upper() for l in labels]).first()
    if item is None and m is None:
        item = items.filter(label__iexact=head).first()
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
