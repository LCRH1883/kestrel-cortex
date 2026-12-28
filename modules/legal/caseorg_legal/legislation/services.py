"""Legislation reads and per-proceeding writes.

The text (Instrument, Section) is public and shared; notes and uses belong to one
proceeding and are only ever returned, counted or searched for that proceeding.
Search runs on Postgres full-text search (english), offline.
"""

from __future__ import annotations

import logging
import math

from django.contrib.postgres.search import SearchHeadline, SearchQuery, SearchRank
from django.db import IntegrityError, transaction
from django.db.models import Case, Count, F, Q, QuerySet, When

from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.extraction.pdf import normalize_for_search

from . import fetch, importer
from .models import LICENCE_NOTE, Instrument, Jurisdiction, LegislationSource, Section, SectionNote, SectionUse

log = logging.getLogger(__name__)

PAGE_SIZE = 20
HIT_START, HIT_STOP = "\x02", "\x03"
MAX_QUERY_CHARS = 300


class LegislationError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


# ------------------------------------------------------------------ status and update


def status_payload() -> dict:
    row = LegislationSource.objects.order_by("-id").first()
    ready = LegislationSource.objects.filter(status=LegislationSource.Status.READY).order_by("-id").first()
    return {
        "status": row.status if row else "empty",
        "progress": row.progress if row else 0,
        "incomplete": bool(ready and ready.counts.get("incomplete")),
        "message": row.message if row else "",
        "commit_sha": (ready.commit_sha if ready else "") or "",
        "imported_at": ready.imported_at.isoformat() if ready and ready.imported_at else None,
        "include_regulations": ready.include_regulations if ready else False,
        "counts": status_counts(),
        "licence_note": LICENCE_NOTE,
    }


def status_counts() -> dict:
    """The federal import's counts (acts, regulations, sections: kept for older clients) plus what tells
    "no federal import yet" apart from "provincial laws only": federal_acts, federal_regulations,
    provincial_instruments and instruments per jurisdiction."""
    out = importer.counts()
    by_jurisdiction = dict(
        Instrument.objects.order_by().values("jurisdiction").annotate(n=Count("id")).values_list("jurisdiction", "n")
    )
    out.update({
        "federal_acts": out["acts"],
        "federal_regulations": out["regulations"],
        "provincial_instruments": sum(n for j, n in by_jurisdiction.items() if j != Jurisdiction.CANADA),
        "by_jurisdiction": {j: by_jurisdiction.get(j, 0) for j in Jurisdiction.values},
    })
    return out


def check_update(*, user=None) -> dict:
    latest = fetch.latest_sha(user=user)
    ready = LegislationSource.objects.filter(status=LegislationSource.Status.READY).order_by("-id").first()
    if ready and ready.counts.get("incomplete"):
        return {"latest_sha": latest, "current_sha": None, "update_available": True, "incomplete": True}
    current = ready.commit_sha if ready else ""
    return {"latest_sha": latest, "current_sha": current or None, "update_available": latest != current}


# ------------------------------------------------------------------ instruments and sections


def _page(request_page, total: int) -> tuple[int, int]:
    pages = max(1, math.ceil(total / PAGE_SIZE))
    try:
        page = int(request_page or 1)
    except (TypeError, ValueError):
        page = 1
    return max(1, min(page, pages)), pages


UNOFFICIAL_NOTICE = "Not an official version."


def jurisdiction_filter(raw) -> str:
    """A known jurisdiction code from a query parameter, or "" (no filter)."""
    value = str(raw or "").strip().lower()
    return value if value in Jurisdiction.values else ""


def instrument_row(inst: Instrument, section_count: int | None = None) -> dict:
    return {
        "id": inst.id,
        "jurisdiction": inst.jurisdiction,
        "jurisdiction_label": inst.get_jurisdiction_display(),
        "kind": inst.kind,
        "code": inst.code,
        "short_title": inst.title,
        "citation": inst.citation,
        "section_count": section_count if section_count is not None else inst.sections.count(),
        "repealed": inst.repealed,
        "source": inst.source,
        "currency_date": inst.currency_date.isoformat() if inst.currency_date else None,
        "structured": inst.structured,
    }


def list_instruments(*, q: str = "", kind: str = "", page=1, jurisdiction: str = "") -> dict:
    qs = Instrument.objects.all()
    jurisdiction = jurisdiction_filter(jurisdiction)
    if jurisdiction:
        qs = qs.filter(jurisdiction=jurisdiction)
    if kind in Instrument.Kind.values:
        qs = qs.filter(kind=kind)
    q = (q or "").strip()[:MAX_QUERY_CHARS]
    if q:
        cond = Q()
        for token in q.split():
            cond &= (Q(short_title__icontains=token) | Q(long_title__icontains=token) | Q(code__iexact=token)
                     | Q(code__istartswith=token) | Q(citation__icontains=token))
        qs = qs.filter(cond)
    total = qs.count()
    page, pages = _page(page, total)
    rows = qs.annotate(n=Count("sections")).order_by("repealed", "short_title", "code")[
        (page - 1) * PAGE_SIZE: page * PAGE_SIZE
    ]
    return {"results": [instrument_row(i, i.n) for i in rows], "page": page, "pages": pages, "total": total}


def instrument_detail(inst: Instrument) -> dict:
    toc = list(inst.sections.order_by("order", "id").values(
        "id", "label", "heading", "path", "repealed", "missing_from_source",
    ))
    for entry in toc:
        if entry["missing_from_source"]:
            entry["repealed"] = False
    out = instrument_row(inst, len(toc))
    out.update({
        "long_title": inst.long_title,
        "in_force_start": inst.in_force_start.isoformat() if inst.in_force_start else None,
        "last_amended": inst.last_amended.isoformat() if inst.last_amended else None,
        "official_url": inst.official_url,
        "source_sha": inst.source_sha,
        "source_ref": inst.source_ref,
        "fetched_at": inst.fetched_at.isoformat() if inst.fetched_at else None,
        "licence_note": licence_note(inst),
        "unofficial_notice": UNOFFICIAL_NOTICE,
        "toc": toc,
    })
    return out


def licence_note(inst: Instrument) -> str:
    return inst.licence_note or (LICENCE_NOTE if inst.jurisdiction == Jurisdiction.CANADA else UNOFFICIAL_NOTICE)


def instrument_ref(inst: Instrument) -> dict:
    return {"id": inst.id, "jurisdiction": inst.jurisdiction, "code": inst.code, "kind": inst.kind,
            "short_title": inst.title, "citation": inst.citation, "official_url": inst.official_url,
            "source": inst.source, "structured": inst.structured, "licence_note": licence_note(inst),
            "source_sha": inst.source_sha, "currency_date": inst.currency_date.isoformat() if inst.currency_date else None,
            "fetched_at": inst.fetched_at.isoformat() if inst.fetched_at else None}


def section_detail(section: Section) -> dict:
    siblings = Section.objects.filter(instrument_id=section.instrument_id)
    prev_id = (siblings.filter(Q(order__lt=section.order) | Q(order=section.order, id__lt=section.id))
               .order_by("-order", "-id").values_list("id", flat=True).first())
    next_id = (siblings.filter(Q(order__gt=section.order) | Q(order=section.order, id__gt=section.id))
               .order_by("order", "id").values_list("id", flat=True).first())
    return {
        "id": section.id,
        "instrument": instrument_ref(section.instrument),
        "label": section.label,
        "heading": section.heading,
        "path": section.path,
        "text": section.text,
        "repealed": section.explicitly_repealed,
        "missing_from_source": section.missing_from_source,
        "anchor": section.anchor,
        "prev_id": prev_id,
        "next_id": next_id,
    }


def section_ref(label: str) -> str:
    """'718.1' → 's. 718.1'; 'Schedule I' stays as it is."""
    return f"s. {label}" if label[:1].isdigit() else label


def find_section(instrument_code: str, label: str, *, jurisdiction: str = "") -> Section | None:
    """A section by instrument code (or citation) and label.

    Federal before provincial and Acts before Regulations when a code is shared, unless
    a jurisdiction is given.
    """
    code = (instrument_code or "").strip()
    label = (label or "").strip()
    if not code or not label:
        return None
    qs = Section.objects.select_related("instrument").filter(
        Q(instrument__code__iexact=code) | Q(instrument__citation__iexact=code)
    )
    jurisdiction = jurisdiction_filter(jurisdiction)
    if jurisdiction:
        qs = qs.filter(instrument__jurisdiction=jurisdiction)
    qs = qs.annotate(provincial=Case(When(instrument__jurisdiction=Jurisdiction.CANADA, then=0), default=1))
    order = ("provincial", "instrument__kind")
    hit = qs.filter(instrument__code__iexact=code, label=label).order_by(*order).first()
    if hit is None:
        hit = qs.filter(label=label).order_by(*order).first()
    if hit is None:
        hit = qs.filter(label__iexact=label).order_by(*order).first()
    return hit


# ------------------------------------------------------------------ full-text search


def snippet_segments(headline: str) -> list[dict]:
    """Split a ts_headline result marked with \\x02…\\x03 into plain {text, hit} segments."""
    out: list[dict] = []
    hit = False
    buf = ""
    for ch in headline or "":
        if ch in (HIT_START, HIT_STOP):
            if buf:
                out.append({"text": buf, "hit": hit})
            buf = ""
            hit = ch == HIT_START
            continue
        buf += ch
    if buf:
        out.append({"text": buf, "hit": hit})
    merged: list[dict] = []
    for seg in out:
        if merged and merged[-1]["hit"] == seg["hit"]:
            merged[-1]["text"] += seg["text"]
        else:
            merged.append(seg)
    return merged


def search_sections(q: str, *, kind: str = "", instrument=None, page=1, size: int = PAGE_SIZE,
                    jurisdiction: str = "") -> dict:
    q = (q or "").replace(HIT_START, " ").replace(HIT_STOP, " ").strip()[:MAX_QUERY_CHARS]
    if not q:
        return {"results": [], "page": 1, "pages": 1, "total": 0}
    query = SearchQuery(q, search_type="websearch", config="english")
    qs: QuerySet[Section] = Section.objects.filter(search=query)
    if kind in Instrument.Kind.values:
        qs = qs.filter(instrument__kind=kind)
    jurisdiction = jurisdiction_filter(jurisdiction)
    if jurisdiction:
        qs = qs.filter(instrument__jurisdiction=jurisdiction)
    if instrument not in (None, ""):
        s = str(instrument).strip()
        qs = qs.filter(instrument_id=int(s)) if s.isdigit() else qs.filter(instrument__code__iexact=s)
    total = qs.count()
    page_size = max(1, min(size, PAGE_SIZE))
    pages = max(1, math.ceil(total / page_size))
    try:
        page = max(1, min(int(page or 1), pages))
    except (TypeError, ValueError):
        page = 1
    rows = (
        qs.select_related("instrument")
        .annotate(rank=SearchRank(F("search"), query))
        .order_by("-rank", "repealed", "instrument__short_title", "order")[(page - 1) * page_size: page * page_size]
    )
    rows = list(rows)
    headlines = dict(
        Section.objects.filter(id__in=[r.id for r in rows]).annotate(
            hl=SearchHeadline("text", query, config="english", start_sel=HIT_START, stop_sel=HIT_STOP,
                              max_words=40, min_words=15, max_fragments=2, fragment_delimiter=" … ")
        ).values_list("id", "hl")
    )
    results = []
    for r in rows:
        results.append({
            "section_id": r.id,
            "instrument_id": r.instrument_id,
            "instrument_code": r.instrument.code,
            "instrument_kind": r.instrument.kind,
            "jurisdiction": r.instrument.jurisdiction,
            "instrument_title": r.instrument.title,
            "label": r.label,
            "heading": r.heading,
            "repealed": r.explicitly_repealed,
            "missing_from_source": r.missing_from_source,
            "snippet": snippet_segments(headlines.get(r.id) or r.text[:240]),
        })
    return {"results": results, "page": page, "pages": pages, "total": total}


# ------------------------------------------------------------------ notes and uses (one proceeding each)


def note_payload(note: SectionNote) -> dict:
    return {
        "id": note.id,
        "body": note.body,
        "author": note.created_by.get_username(),
        "created_at": note.created_at.isoformat(),
        "updated_at": note.updated_at.isoformat(),
    }


def use_payload(use: SectionUse) -> dict:
    claim = use.claim or (use.argument.claim if use.argument else None)
    return {
        "id": use.id,
        "section_id": use.section_id,
        "role": use.role,
        "role_label": use.get_role_display(),
        "proposition": use.proposition,
        "note": use.note,
        "claim": claim.local_id if claim else None,
        "claim_title": claim.title if claim else None,
        "argument": (
            {"id": use.argument.id, "title": use.argument.title, "side": use.argument.side}
            if use.argument else None
        ),
        "element": {"id": use.element_id, "label": use.element.label} if use.element_id else None,
        "changed_since_pinned": use.changed_since_pinned,
        "created_at": use.created_at.isoformat(),
    }


def _uses_qs(proceeding: Proceeding) -> QuerySet[SectionUse]:
    return SectionUse.objects.filter(proceeding=proceeding).select_related(
        "section", "claim", "argument__claim", "element"
    )


def section_context(proceeding: Proceeding, section: Section) -> dict:
    notes = SectionNote.objects.filter(proceeding=proceeding, section=section).select_related("created_by")
    return {
        "section_id": section.id,
        "notes": [note_payload(n) for n in notes],
        "uses": [use_payload(u) for u in _uses_qs(proceeding).filter(section=section)],
    }


def create_note(*, proceeding: Proceeding, section: Section, user, body: str) -> SectionNote:
    return SectionNote.objects.create(proceeding=proceeding, section=section, body=body.strip(), created_by=user)


def note_in_scope(proceeding: Proceeding, note_id: int) -> SectionNote:
    note = SectionNote.objects.select_related("section").filter(id=note_id, proceeding=proceeding).first()
    if note is None:
        raise LegislationError("No such note in this proceeding.", 404)
    return note


def attach_section(
    *, proceeding: Proceeding, section: Section, user, proposition: str, claim: ClaimIssue | None = None,
    argument=None, element=None, role: str = SectionUse.Role.SUPPORTING, note: str = "",
) -> SectionUse:
    proposition = (proposition or "").strip()
    if not proposition:
        raise LegislationError("Say what the section stands for.")
    if element is not None:
        if argument is not None:
            raise LegislationError("Attach to an element or to an argument, not both.")
        if element.claim.proceeding_id != proceeding.id:
            raise LegislationError("That element belongs to another proceeding.", 404)
        if claim is not None and claim.id != element.claim_id:
            raise LegislationError("That element is part of a different allegation.")
        claim = element.claim
    if claim is None and argument is None:
        raise LegislationError("Choose an allegation or an argument.")
    if claim is not None and claim.proceeding_id != proceeding.id:
        raise LegislationError("That allegation belongs to another proceeding.", 404)
    if argument is not None:
        if argument.proceeding_id != proceeding.id:
            raise LegislationError("That argument belongs to another proceeding.", 404)
        if claim is not None and argument.claim_id != claim.id:
            raise LegislationError("That argument is about a different allegation.")
        claim = None  # the argument carries the claim
    try:
        with transaction.atomic():
            return SectionUse.objects.create(
                proceeding=proceeding, section=section, claim=claim, argument=argument, element=element, role=role,
                proposition=proposition, note=(note or "").strip(), text_snapshot=section.text,
                snapshot_sha=section.text_sha, created_by=user,
            )
    except IntegrityError as exc:
        raise LegislationError("That section is already pinned there.", 409) from exc


# ------------------------------------------------------------------ search provider


def search_provider(*, user, proceeding: Proceeding, query: str, normalized: str, limit: int) -> list[dict]:
    """Sections pinned or noted in this proceeding whose text, heading, note or proposition matches."""
    tokens = normalized.split()
    if not tokens:
        return []
    notes: dict[int, list[str]] = {}
    for section_id, body in SectionNote.objects.filter(proceeding=proceeding).values_list("section_id", "body"):
        notes.setdefault(section_id, []).append(body)
    props: dict[int, list[str]] = {}
    for section_id, prop, note in SectionUse.objects.filter(proceeding=proceeding).values_list(
        "section_id", "proposition", "note"
    ):
        props.setdefault(section_id, []).extend([prop, note])
    ids = set(notes) | set(props)
    if not ids:
        return []
    hits = []
    for s in Section.objects.select_related("instrument").filter(id__in=ids).order_by("instrument__code", "order"):
        own = notes.get(s.id, []) + props.get(s.id, [])
        text = normalize_for_search(" ".join([s.instrument.title, s.instrument.code, s.label, s.heading, s.text,
                                              *own]))
        if not all(t in text for t in tokens):
            continue
        snippet = s.heading or s.text[:200]
        for extra in props.get(s.id, []):
            if extra and all(t in normalize_for_search(extra) for t in tokens):
                snippet = extra[:200]
                break
        hits.append({
            "kind": "legislation",
            "id": s.id,
            "title": f"{s.instrument.title}, {section_ref(s.label)}",
            "snippet": snippet,
            "url": f"/c/{proceeding.code}/legislation?section={s.id}",
            "score": sum(text.count(t) for t in tokens),
        })
        if len(hits) >= limit:
            break
    return hits
