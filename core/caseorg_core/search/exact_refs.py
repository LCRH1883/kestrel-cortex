"""Exact references: labels, aliases, paper locations, claim IDs, paragraph numbers and the court file number."""

from __future__ import annotations

import re

from caseorg_core.cases import extensions
from caseorg_core.cases.models import ClaimIssue

from .matching import _label_key, strip_quotes
from .search_scope import Scope
from .results import (
    _binder_chip, _paragraph_prefetch, _paragraphs, binder_result, claim_result, item_result, paragraph_result,
)

# ------------------------------------------------------------------ exact


CLAIM_ID = re.compile(r"^(?:(?P<code>[A-Za-z]\d+)[-\s]+)?(?P<id>[A-Za-z]{1,3}\d+(?:\.\d+)?)$")
PARAGRAPH = re.compile(r"^(?:¶+|para(?:graph)?\.?|par\.?)\s*(?P<label>\d+(?:\.\d+)?(?:\([a-z0-9]+\))?)$", re.I)
EV_LABEL = re.compile(r"^(?P<prefix>[A-Za-z]{1,4})[-\s]?0*(?P<num>\d{1,8})$")


def exact(sc: Scope, q: str, kinds: set[str]) -> tuple[list[dict], dict | None]:
    results: list[dict] = []
    resolver = None
    p = sc.proceeding
    text = strip_quotes(q)
    if not text:
        return results, None

    # Labels, case aliases, exhibit numbers and paper locations: the product's resolver.
    try:
        r = extensions.resolve_location(p, text)
    except Exception:  # noqa: BLE001
        r = None
    if r and r.get("kind") in {"forward", "reverse", "ambiguous"}:
        resolver = {k: r.get(k) for k in ("kind", "interpretation", "message", "query")}
        results += _from_resolver(sc, r, kinds)

    # Evidence label (fallback when binders is unavailable or found nothing).
    if not any(x["kind"] == "evidence_item" for x in results) and (m := EV_LABEL.match(text)) and "evidence_item" in kinds:
        want = f"{m.group('prefix').upper()}{int(m.group('num'))}"
        for item in sc.items.values():
            lm = EV_LABEL.match(item.label)
            if lm and f"{lm.group('prefix').upper()}{int(lm.group('num'))}" == want:
                results.append(item_result(sc, item, ["exact_label"]))

    # Claim ID, e.g. A12 or C1-A12 (another proceeding's prefix matches nothing).
    if "claim" in kinds and (m := CLAIM_ID.match(text)):
        if not m.group("code") or m.group("code").upper() == p.code.upper():
            claim = (
                ClaimIssue.objects.filter(proceeding=p, local_id__iexact=m.group("id"))
                .prefetch_related(_paragraph_prefetch()).first()
            )
            if claim:
                results.append(claim_result(p, claim, ["exact_label"]))

    # Paragraph number in the current pleadings, e.g. ¶12 or para 12.
    if "pleading_paragraph" in kinds and (m := PARAGRAPH.match(text)):
        for para in _paragraphs(p).filter(label=m.group("label")):
            if para.version.is_current:
                results.append(paragraph_result(p, para, ["exact_label"], {"excerpt": para.text, "highlights": []}))

    # This proceeding's own court file number.
    # A case with no court file number yet has nothing to match here.
    if "proceeding" in kinds and p.court_file_number and _label_key(text) == _label_key(p.court_file_number):
        results.append({
            "kind": "proceeding", "key": f"proceeding:{p.id}", "title": p.title or p.display_label,
            "label": p.court_file_number,
            "excerpt": " · ".join(x for x in (p.code, p.court, p.court_file_number) if x), "highlights": [],
            "match": ["exact_label"], "url": f"/c/{p.code}",
        })
    return results, resolver


def _from_resolver(sc: Scope, r: dict, kinds: set[str]) -> list[dict]:
    out: list[dict] = []
    code = sc.proceeding.code
    items_by_label = {i.label: i for i in sc.items.values()}
    if r["kind"] == "forward" and r.get("item") and "evidence_item" in kinds:
        info = r["item"]
        item = items_by_label.get(info.get("label"))
        if item is not None:
            out.append(item_result(
                sc, item, ["exact_label"], page=info.get("page"), version_no=info.get("version"),
                extra={
                    "aliases": [a.get("label") for a in info.get("aliases") or [] if a.get("label")],
                    "matched": r.get("matched"),
                    "binder_locations": [_binder_chip(c) for c in r.get("candidates") or []],
                    "excerpt": r.get("message") or item.title,
                },
            ))
    elif r["kind"] in {"reverse", "ambiguous"} and "binder_location" in kinds:
        for c in r.get("candidates") or []:
            label = c.get("label")
            if label and label not in items_by_label:
                continue  # defence in depth: never show a source this proceeding can't see
            out.append(binder_result(code, c, r.get("interpretation"), r.get("message") or ""))
    return out
