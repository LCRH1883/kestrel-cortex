"""Citations in drafts: format one citation, search the picker, build a table of authorities.

Scope:
- Authorities, pinpoints and legislation are shared across proceedings (they are about
  the law). What belongs to one proceeding (pinpoint uses, case notes, section uses and
  notes) only ever changes ordering, ``in_case`` flags and warnings for that proceeding.
- A pinpoint's quotation from an imported copy is never shown here; the picker preview
  uses the proposition (the user's own words).
- A citation link resolves only when it names this proceeding's code and an id that
  exists (a pinpoint must belong to the authority in the same link). Anything else is
  listed as unresolved with the href and text exactly as written in the draft, so no
  title, label or citation from elsewhere is ever looked up for it.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field

from django.db.models import Q

from caseorg_legal.authorities.models import Authority, AuthorityNote, AuthorityPinpoint, PinpointUse
from caseorg_core.cases.models import Proceeding
from caseorg_core.drafts import services as draft_services
from caseorg_core.drafts.models import WorkingDocument, WorkingRevision
from caseorg_core.extraction.pdf import normalize_for_search
from caseorg_legal.legislation.models import Instrument, Section, SectionNote, SectionUse

from . import formatter, links

UNOFFICIAL_SOURCES = {"a2aj", "user_file"}
TOA_HEADING = "Table of authorities"
PART_CASES = "Part I – Case law"
PART_LEGISLATION = "Part II – Legislation"
SEARCH_LIMIT = 20

W_NEGATIVE = "Negative treatment recorded ({n})"
W_UNVERIFIED = "Pinpoint not verified against the text"
W_CHANGED = "Section text changed since it was pinned"
W_REPEALED = "Repealed section"
W_REPEALED_INSTRUMENT = "Repealed instrument"
W_UNOFFICIAL = "Unofficial text — check the official version"
W_NO_CITATION = "No neutral or reporter citation recorded"


class CiteError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


# ------------------------------------------------------------------ urls


def authority_url(code: str, authority_id: int, pin_id: int | None = None, toa: bool = False) -> str:
    url = f"/c/{code}/authorities?id={authority_id}"
    if pin_id:
        url += f"&pin={pin_id}"
    return url + (f"&{links.TOA_PARAM}=1" if toa else "")


def section_url(code: str, section_id: int) -> str:
    return f"/c/{code}/legislation?section={section_id}"


def instrument_url(code: str, instrument_id: int, toa: bool = False) -> str:
    return f"/c/{code}/legislation?inst={instrument_id}" + (f"&{links.TOA_PARAM}=1" if toa else "")


# ------------------------------------------------------------------ warnings


def negative_count(authority: Authority) -> int:
    from caseorg_legal.research import treatment

    summary = treatment.summaries([authority.id]).get(authority.id, treatment.EMPTY_SUMMARY)
    return int(summary.get("negative_count") or 0)


def case_warnings(authority: Authority, pins: list[AuthorityPinpoint], negatives: int | None = None) -> list[str]:
    out = []
    n = negative_count(authority) if negatives is None else negatives
    if n:
        out.append(W_NEGATIVE.format(n=n))
    if any(p.verified_on is None for p in pins):
        out.append(W_UNVERIFIED)
    if not authority.neutral_citation and not authority.reporter_citation:
        out.append(W_NO_CITATION)
    return out


def instrument_warnings(inst: Instrument) -> list[str]:
    out = []
    if inst.repealed:
        out.append(W_REPEALED_INSTRUMENT)
    if getattr(inst, "source", "") in UNOFFICIAL_SOURCES or getattr(inst, "structured", True) is False:
        out.append(W_UNOFFICIAL)
    return out


def section_warnings(proceeding: Proceeding, sections: list[Section]) -> list[str]:
    out = []
    if any(s.repealed for s in sections):
        out.append(W_REPEALED)
    uses = SectionUse.objects.filter(proceeding=proceeding, section__in=sections).select_related("section")
    if any(u.changed_since_pinned for u in uses):
        out.append(W_CHANGED)
    return out


# ------------------------------------------------------------------ format


def _case_fields(a: Authority) -> dict:
    return {"style": a.style_of_cause, "neutral": a.neutral_citation, "reporter": a.reporter_citation,
            "court": a.court, "year": a.year}


def format_authority(proceeding: Proceeding, authority: Authority, pin: AuthorityPinpoint | None = None, *,
                     form: str = "full", short_name: str = "", establish_short: bool = False) -> dict:
    if pin is not None and pin.authority_id != authority.id:
        raise CiteError("That pinpoint is not in this authority.", 404)
    out = formatter.format_case(
        **_case_fields(authority), pin_kind=pin.kind if pin else "", pin_start=pin.start if pin else "",
        pin_end=pin.end if pin else "", form=form, short_name=short_name, establish_short=establish_short,
    )
    out.update({
        "url": authority_url(proceeding.code, authority.id, pin.id if pin else None),
        "kind": "case",
        "warnings": case_warnings(authority, [pin] if pin else []),
    })
    return out


def format_section(proceeding: Proceeding, section: Section, *, form: str = "full") -> dict:
    inst = section.instrument
    out = formatter.format_legislation(title=inst.title, citation=inst.citation, labels=[section.label], form=form)
    out.update({
        "url": section_url(proceeding.code, section.id),
        "kind": "legislation",
        "warnings": section_warnings(proceeding, [section]) + instrument_warnings(inst),
    })
    return out


# ------------------------------------------------------------------ picker search


def _tokens(q: str) -> list[str]:
    return normalize_for_search(q or "").split()


def _matches(text: str, tokens: list[str]) -> bool:
    return all(t in text for t in tokens)


def _case_rows(proceeding: Proceeding, q: str, limit: int) -> list[dict]:
    tokens = _tokens(q)
    used_pins = set(PinpointUse.objects.filter(proceeding=proceeding).values_list("pinpoint_id", flat=True))
    noted = set(AuthorityNote.objects.filter(proceeding=proceeding).values_list("authority_id", flat=True))
    notes: dict[int, list[str]] = {}
    for a_id, body in AuthorityNote.objects.filter(proceeding=proceeding).values_list("authority_id", "body"):
        notes.setdefault(a_id, []).append(body)
    scored = []
    for a in Authority.objects.prefetch_related("pinpoints"):
        pins = list(a.pinpoints.all())
        in_case = a.id in noted or any(p.id in used_pins for p in pins)
        base = [a.style_of_cause, formatter.style_of_cause(a.style_of_cause), a.neutral_citation,
                a.reporter_citation, formatter.strip_periods(a.reporter_citation), a.court, str(a.year or ""),
                a.notes, *notes.get(a.id, [])]
        text = normalize_for_search(" ".join(x for x in base if x))
        pin_texts = {p.id: normalize_for_search(" ".join([p.proposition, p.start, p.end,
                                                          formatter.pinpoint_label(p.kind, p.start, p.end)]))
                     for p in pins}
        if tokens and not _matches(text + " " + " ".join(pin_texts.values()), tokens):
            continue
        scored.append((0 if in_case else 1, formatter.sort_key(a.style_of_cause), a, pins, in_case))
    scored.sort(key=lambda x: (x[0], x[1]))
    rows: list[dict] = []
    for _, _, a, pins, in_case in scored[:limit]:
        style = formatter.style_of_cause(a.style_of_cause)
        cite = formatter.format_case(**_case_fields(a))["text"]
        rows.append({
            "kind": "case", "authority_id": a.id, "label": cite,
            "sublabel": " · ".join(x for x in (a.court, str(a.year or "")) if x),
            "preview": (a.notes or "")[:240], "in_case": in_case,
        })
        for p in pins:
            rows.append({
                "kind": "case", "authority_id": a.id, "pinpoint_id": p.id,
                "label": f"{style} at {formatter.pinpoint_words(p.kind, p.start, p.end)}",
                "sublabel": cite, "preview": p.proposition[:240], "in_case": p.id in used_pins,
            })
    return rows


_LABEL_AT_END = re.compile(r"^(.*?)[\s,]+(?:(?:s|ss|r|rr|section|rule)\.?\s+)?(\d[\w.()]*)$", re.IGNORECASE)


def _section_row(proceeding: Proceeding, s: Section, in_case: bool, preview: str = "") -> dict:
    inst = s.instrument
    cite = formatter.format_legislation(title=inst.title, citation=inst.citation, labels=[s.label], form="short")
    sub = [formatter.strip_periods(inst.citation), s.heading]
    jur = getattr(inst, "jurisdiction", "ca")
    if jur and jur != "ca":
        sub.insert(0, jur.upper())
    if s.repealed:
        sub.append("repealed")
    return {
        "kind": "legislation", "section_id": s.id, "label": cite["text"],
        "sublabel": " · ".join(x for x in sub if x), "preview": (preview or s.text)[:240], "in_case": in_case,
    }


def _legislation_rows(proceeding: Proceeding, q: str, limit: int) -> list[dict]:
    from caseorg_legal.legislation import services as leg_services

    tokens = _tokens(q)
    ids = set(SectionUse.objects.filter(proceeding=proceeding).values_list("section_id", flat=True))
    ids |= set(SectionNote.objects.filter(proceeding=proceeding).values_list("section_id", flat=True))
    rows: list[dict] = []
    seen: set[int] = set()
    for s in Section.objects.select_related("instrument").filter(id__in=ids).order_by(
        "instrument__short_title", "order"
    ):
        inst = s.instrument
        text = normalize_for_search(" ".join([inst.title, inst.code, inst.citation,
                                              formatter.strip_periods(inst.citation), s.label, s.heading, s.text]))
        if tokens and not _matches(text, tokens):
            continue
        rows.append(_section_row(proceeding, s, True))
        seen.add(s.id)
    if not tokens:
        return rows[:limit]
    # "Criminal Code 718.1" / "Criminal Code, s 718.1": an exact section of an instrument named by title, code or citation
    m = _LABEL_AT_END.match(q.strip())
    if m and m.group(1).strip():
        inst_tokens = _tokens(m.group(1))
        cond = Q()
        for t in m.group(1).split():
            cond &= Q(instrument__short_title__icontains=t) | Q(instrument__code__iexact=t) | Q(
                instrument__citation__icontains=t)
        if inst_tokens:
            for s in Section.objects.select_related("instrument").filter(cond, label=m.group(2)).order_by(
                "instrument__repealed", "instrument__short_title"
            )[:5]:
                if s.id not in seen:
                    rows.append(_section_row(proceeding, s, False))
                    seen.add(s.id)
    found = leg_services.search_sections(q, size=leg_services.PAGE_SIZE)
    for r in found["results"]:
        if r["section_id"] in seen:
            continue
        s = Section.objects.select_related("instrument").get(id=r["section_id"])
        snippet = "".join(x["text"] for x in r["snippet"])
        rows.append(_section_row(proceeding, s, False, snippet))
        seen.add(s.id)
    return rows[:limit]


def search(proceeding: Proceeding, q: str = "", kind: str = "all", limit: int = SEARCH_LIMIT) -> dict:
    kind = kind if kind in ("all", "case", "legislation") else "all"
    results: list[dict] = []
    if kind in ("all", "case"):
        results += _case_rows(proceeding, q, limit)
    if kind in ("all", "legislation"):
        results += _legislation_rows(proceeding, q, limit)
    return {"results": results}


# ------------------------------------------------------------------ table of authorities


@dataclass
class _CaseEntry:
    authority: Authority
    pins: dict[int, AuthorityPinpoint] = field(default_factory=dict)
    count: int = 0


@dataclass
class _InstEntry:
    instrument: Instrument
    sections: dict[int, Section] = field(default_factory=dict)
    count: int = 0


def draft_links(doc: WorkingDocument, revision: WorkingRevision, text: str | None = None) -> list[links.Link]:
    if doc.format == WorkingDocument.Format.DOCX:
        return links.docx_links(revision.blob.path.read_bytes())
    return links.markdown_links(revision.text if text is None else text)


def _int(value: str) -> int | None:
    return int(value) if value.isdigit() and len(value) < 18 else None


def table_of_authorities(proceeding: Proceeding, doc: WorkingDocument, revision: WorkingRevision,
                         text: str | None = None) -> dict:
    """The table for one revision. ``text`` replaces the revision's Markdown (e.g. a masked copy)."""
    found = draft_links(doc, revision, text)
    refs = [(link, links.classify(link.href)) for link in found]
    refs = [(link, ref) for link, ref in refs if ref is not None]

    a_ids = {_int(r.authority) for _, r in refs if r.kind == "case" and r.code == proceeding.code}
    p_ids = {_int(r.pin) for _, r in refs if r.kind == "case" and r.pin and r.code == proceeding.code}
    s_ids = {_int(r.section) for _, r in refs if r.section and r.code == proceeding.code}
    i_ids = {_int(r.inst) for _, r in refs if r.inst and r.code == proceeding.code}
    authorities = Authority.objects.in_bulk([x for x in a_ids if x])
    pins = AuthorityPinpoint.objects.in_bulk([x for x in p_ids if x])
    sections = Section.objects.select_related("instrument").in_bulk([x for x in s_ids if x])
    instruments = Instrument.objects.in_bulk([x for x in i_ids if x])

    cases: dict[int, _CaseEntry] = {}
    insts: dict[int, _InstEntry] = {}
    unresolved: list[dict] = []
    for link, ref in refs:
        ok = False
        if ref.code == proceeding.code:
            if ref.kind == "case":
                a = authorities.get(_int(ref.authority) or 0)
                pin = pins.get(_int(ref.pin) or 0) if ref.pin else None
                if a is not None and (not ref.pin or (pin is not None and pin.authority_id == a.id)):
                    ok = True
                    entry = cases.setdefault(a.id, _CaseEntry(a))
                    if not ref.toa:
                        entry.count += 1
                        if pin is not None:
                            entry.pins[pin.id] = pin
            elif ref.section:
                s = sections.get(_int(ref.section) or 0)
                if s is not None:
                    ok = True
                    entry = insts.setdefault(s.instrument_id, _InstEntry(s.instrument))
                    if not ref.toa:
                        entry.count += 1
                        entry.sections[s.id] = s
            else:
                inst = instruments.get(_int(ref.inst) or 0)
                if inst is not None:
                    ok = True
                    entry = insts.setdefault(inst.id, _InstEntry(inst))
                    if not ref.toa:
                        entry.count += 1
        if not ok:
            unresolved.append({"href": link.href, "text": link.text})

    # An inserted table's own entries are not citations: an entry only it mentions is dropped.
    cases = {k: v for k, v in cases.items() if v.count}
    insts = {k: v for k, v in insts.items() if v.count}

    from caseorg_legal.research import treatment

    summaries = treatment.summaries(list(cases))
    case_rows = []
    for e in sorted(cases.values(), key=lambda e: (formatter.sort_key(formatter.style_of_cause(
            e.authority.style_of_cause)), e.authority.id)):
        a = e.authority
        cite = formatter.format_case(**_case_fields(a))
        pin_list = sorted(e.pins.values(), key=lambda p: (p.kind != "para", _numeric(p.start), p.start, p.id))
        negatives = int(summaries.get(a.id, treatment.EMPTY_SUMMARY).get("negative_count") or 0)
        case_rows.append({
            "authority_id": a.id,
            "citation_markdown": cite["markdown"],
            "citation_text": cite["text"],
            "pinpoints": _unique(formatter.pinpoint_label(p.kind, p.start, p.end) for p in pin_list),
            "cited_count": e.count,
            "url": authority_url(proceeding.code, a.id),
            "warnings": case_warnings(a, pin_list, negatives),
        })
    leg_rows = []
    for e in sorted(insts.values(), key=lambda e: (formatter.sort_key(e.instrument.title), e.instrument.id)):
        inst = e.instrument
        cite = formatter.format_legislation(title=inst.title, citation=inst.citation)
        secs = sorted(e.sections.values(), key=lambda s: (s.order, s.id))
        rule = formatter.is_rules(inst.title)
        leg_rows.append({
            "instrument_id": inst.id,
            "citation_markdown": cite["markdown"],
            "citation_text": cite["text"],
            "sections": [formatter.section_words([s.label], rule=rule) for s in secs],
            "cited_count": e.count,
            "url": instrument_url(proceeding.code, inst.id),
            "warnings": section_warnings(proceeding, secs) + instrument_warnings(inst),
        })
    return {"cases": case_rows, "legislation": leg_rows, "unresolved": unresolved}


def _numeric(value: str) -> float:
    m = re.match(r"\d+(?:\.\d+)?", value or "")
    return float(m.group(0)) if m else float("inf")


def _unique(items) -> list[str]:
    out: list[str] = []
    for x in items:
        if x and x not in out:
            out.append(x)
    return out


# ------------------------------------------------------------------ insert into a Markdown draft


def _link(markdown_text: str, url: str) -> str:
    return f"[{markdown_text}]({url})"


def toa_markdown(proceeding: Proceeding, toa: dict, heading: str = TOA_HEADING) -> str:
    """The table as Markdown: Part I cases, Part II legislation, each entry a citation link marked toa=1."""
    lines = [f"## {formatter.md_escape(heading.strip() or TOA_HEADING)}", ""]
    if toa["cases"]:
        lines += [f"### {PART_CASES}", ""]
        lines += [f"- {_link(r['citation_markdown'], authority_url(proceeding.code, r['authority_id'], toa=True))}"
                  for r in toa["cases"]]
        lines.append("")
    if toa["legislation"]:
        lines += [f"### {PART_LEGISLATION}", ""]
        for r in toa["legislation"]:
            entry = _link(r["citation_markdown"], instrument_url(proceeding.code, r["instrument_id"], toa=True))
            if r["sections"]:
                entry += ", " + ", ".join(r["sections"])
            lines.append(f"- {entry}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")


def _existing_block(text: str, heading: str) -> tuple[int, int] | None:
    """Line span of a table inserted earlier (same heading, entries marked toa=1), to replace in place."""
    lines = text.split("\n")
    want = formatter.squash(heading).casefold()
    for i, line in enumerate(lines):
        m = _HEADING.match(line)
        if not m or links.plain_text(m.group(2)).casefold() != want:
            continue
        level = len(m.group(1))
        end = len(lines)
        for j in range(i + 1, len(lines)):
            h = _HEADING.match(lines[j])
            if h and len(h.group(1)) <= level:
                end = j
                break
        block = "\n".join(lines[i:end])
        if any((ref := links.classify(link.href)) is not None and ref.toa for link in links.markdown_links(block)):
            return i, end
    return None


def insert_toa(*, proceeding: Proceeding, doc: WorkingDocument, user, position: str = "end",
               heading: str = TOA_HEADING, parent_revision: int | None = None,
               idempotency_key: str | None = None) -> tuple[draft_services.SaveResult, dict]:
    """Save a new revision with the table added (or an earlier inserted table replaced), via the drafts save path."""
    if doc.format == WorkingDocument.Format.DOCX:
        raise CiteError("A table can't be inserted into a Word draft here. Copy it instead.")
    head = doc.head
    parent = parent_revision or head.number
    base = doc.revisions.filter(number=parent).first()
    if base is None:
        raise CiteError("No such revision of this draft.", 404)
    toa = table_of_authorities(proceeding, doc, base)
    if not toa["cases"] and not toa["legislation"]:
        raise CiteError("This draft has no citation links to list yet.")
    heading = formatter.squash(heading) or TOA_HEADING
    block = toa_markdown(proceeding, toa, heading)
    text = base.text
    span = _existing_block(text, heading)
    if span is not None:
        lines = text.split("\n")
        i, j = span
        content = "\n".join([*lines[:i], *block.rstrip("\n").split("\n"), "", *lines[j:]]).rstrip("\n") + "\n"
    elif position == "start":
        content = block + "\n" + text
    else:
        content = text.rstrip("\n") + ("\n\n" if text.strip() else "") + block
    result = draft_services.save_content(
        document_id=doc.id, user=user, content=content, parent_number=parent,
        idempotency_key=idempotency_key or f"toa-{uuid.uuid4().hex}",
    )
    return result, toa
