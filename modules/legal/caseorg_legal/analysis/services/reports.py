"""Reports from the chronology (Print & share → Reports): Word, Excel and PDF files of the chosen events.

A report is a ``GraphSnapshot`` of one of ``REPORT_KINDS``; its ``request`` holds the event filters (or a saved
view id), the audience, the options and the formats; ``data`` is the frozen, audience-cleared content the files
are rendered from (``report_render``). No separate report table.

Rows: ``report_filters.list_rows`` (the chronology list's own read for the same filters), then the export gate
(``snapshots.Gate`` via ``Ctx``): an event resting on any source not cleared for the audience is left out, and
counted in ``omitted_count`` (shown in the app only). Private reports keep the user's own material and carry
the private stamp on every page; shareable reports never carry notes. Issue order follows ``ClaimIssue.order``.
"""

from __future__ import annotations

from collections import defaultdict

from caseorg_core.cases.merge_models import with_merged
from caseorg_core.cases.models import ClaimIssue, Party, Proceeding
from caseorg_core.chronology.models import Event

from . import report_extra, report_filters, snapshots
from .common import AnalysisError

FORMAT = "case-organizer.report/1"
MAX_HEADER = 200

REPORT_KINDS: dict[str, tuple[str, ...]] = {
    "events_by_issue": ("docx",),
    "detailed_chronology": ("docx",),
    "chronology_table": ("docx", "pdf"),
    "events_spreadsheet": ("xlsx",),
    "people_with_events": ("docx",),
    "document_list": ("docx", "xlsx"),
    "exhibit_list": ("docx", "xlsx"),
    "places_and_things": ("docx", "xlsx"),
    "transcript_excerpts": ("docx", "xlsx"),
}
REPORT_LABELS = {
    "events_by_issue": "Events by issue",
    "detailed_chronology": "Detailed chronology",
    "chronology_table": "Chronology table",
    "events_spreadsheet": "Events spreadsheet",
    "people_with_events": "People with events",
    "document_list": "Document list",
    "exhibit_list": "Exhibit list",
    "places_and_things": "Places and things",
    "transcript_excerpts": "Excerpts for court",
}
COLUMNS = ("date", "event", "kind", "issues", "people", "sources", "dispute", "tags", "notes")
DEFAULT_COLUMNS = {
    "chronology_table": ["date", "event", "issues", "sources"],
    "events_spreadsheet": ["date", "event", "kind", "issues", "people", "sources", "dispute", "tags"],
}
DEFAULT_OPTIONS = {
    "link_cites": True,
    "zip_documents": False,
    "quote_sources": True,
    "include_notes": False,
    "empty_issues": True,
    "header_line": "",
}


def is_report(kind) -> bool:
    return kind in REPORT_KINDS


def _bool(raw: dict, key: str) -> bool:
    value = raw.get(key, DEFAULT_OPTIONS[key])
    if not isinstance(value, bool):
        raise AnalysisError("Report options are on or off.")
    return value


def clean_options(kind: str, audience: str, raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    header = raw.get("header_line") or ""
    if not isinstance(header, str):
        raise AnalysisError("The header line must be text.")
    header = " ".join(header.split())
    if len(header) > MAX_HEADER:
        raise AnalysisError(f"Keep the header line under {MAX_HEADER} characters.")
    out = {k: _bool(raw, k) for k in ("link_cites", "zip_documents", "quote_sources", "include_notes", "empty_issues")}
    if audience == "shareable":
        out["include_notes"] = False  # notes are private work product
    out["header_line"] = header
    columns = raw.get("columns")
    if kind in DEFAULT_COLUMNS:
        if columns in (None, []):
            columns = list(DEFAULT_COLUMNS[kind])
        if not isinstance(columns, list) or any(c not in COLUMNS for c in columns):
            raise AnalysisError("Choose the columns from the list.")
        columns = list(dict.fromkeys(columns))
        if audience == "shareable":
            columns = [c for c in columns if c != "notes"]
        out["columns"] = columns or list(DEFAULT_COLUMNS[kind])
    if kind == "people_with_events":
        out["people"] = report_filters._ids(raw.get("people"), "People")
    return out


def clean_request(proceeding: Proceeding, user, raw: dict) -> dict:
    kind = raw.get("kind")
    if kind not in REPORT_KINDS:
        raise AnalysisError("Choose a report.")
    audience = raw.get("audience")
    if audience not in ("private", "shareable"):
        raise AnalysisError("Choose who the report is for.")
    filters = report_filters.clean(proceeding, user, raw.get("filters"))
    formats = raw.get("formats") or list(REPORT_KINDS[kind])
    if not isinstance(formats, list) or not formats or any(f not in REPORT_KINDS[kind] for f in formats):
        names = ", ".join(f.upper() for f in REPORT_KINDS[kind])
        raise AnalysisError(f"This report is made as {names}.")
    title = raw.get("title") or ""
    if not isinstance(title, str):
        raise AnalysisError("The title must be text.")
    title = " ".join(title.split())[:300]
    return {
        "kind": kind,
        "audience": audience,
        "title": title or f"{REPORT_LABELS[kind]} — {', '.join(report_filters.describe(filters))}",
        "filters": filters,
        "options": clean_options(kind, audience, raw.get("options")),
        "formats": [f for f in REPORT_KINDS[kind] if f in formats],
    }


# ------------------------------------------------------------------ build


def _hidden_sources(ctx: snapshots.Ctx, ids: list[int]) -> set[int]:
    """Shareable: events with an account of this case (or of every case) whose source is not cleared, even
    when the account itself is hidden here (e.g. sealed); such an event is left out, not shown without it."""
    from django.db.models import Q

    from caseorg_core.chronology.models import EventAccount

    out = set()
    qs = EventAccount.objects.filter(event_id__in=ids).filter(
        Q(proceeding__isnull=True) | Q(proceeding=ctx.proceeding)
    ).select_related("anchor__version", "evidence_use__anchor__version")
    for acc in qs:
        if acc.event_id not in out and not ctx.gate.source_ok(use=acc.evidence_use, anchor=acc.anchor):
            out.add(acc.event_id)
    return out


def _cleared_rows(ctx: snapshots.Ctx, payloads: list[dict], options: dict) -> list[dict]:
    ids = [p["id"] for p in payloads]
    accounts = snapshots._event_accounts(ctx, ids)
    blocked = _hidden_sources(ctx, ids) if not ctx.private else set()
    events = Event.objects.in_bulk(ids)
    include_notes = options.get("include_notes") and ctx.private
    rows = []
    for p in payloads:
        event = events.get(p["id"])
        accs = accounts.get(p["id"], [])
        if event is None or not snapshots._event_cleared(ctx, event, accs):
            continue
        if event.id in blocked:
            ctx.omit("event", event.id)
            continue
        refs = snapshots._record_event(ctx, event, accs)
        if p.get("competing_count"):
            dispute = "Disputed"
        elif p.get("disputed"):
            dispute = "Accounts differ"
        else:
            dispute = ""
        notes = []
        if include_notes:
            notes = [n for n in [p.get("notes") or ""] + [a.notes for a in accs] if n and n.strip()]
        rows.append({
            "n": len(rows) + 1,
            "_event": p["id"],
            "date_label": p.get("date_label") or "Date unknown",
            "precision": snapshots.PRECISION_TEXT.get(p.get("precision"), p.get("precision") or ""),
            "description": snapshots._clip(p.get("description") or "", 4000),
            "kind": p.get("kind_label") or "",
            "issues": [c["claim"] for c in p.get("claims") or []],
            "people": [{"party": r["party"]["id"], "name": r["party"]["name"], "role": r["role_label"]}
                       for r in p.get("roles") or []],
            "sources": refs,
            "dispute": dispute,
            "tags": [str(t.get("name") if isinstance(t, dict) else t) for t in p.get("tags") or []],
            "notes": notes,
        })
    return rows


def _issues(proceeding: Proceeding, rows: list[dict], options: dict, filters: dict) -> list[dict]:
    claims = ClaimIssue.objects.filter(proceeding=proceeding).order_by("order", "local_id")
    if filters.get("claim"):
        claims = claims.filter(local_id=filters["claim"])
    by_claim = defaultdict(list)
    for r in rows:
        for c in r["issues"]:
            by_claim[c].append(r["n"])
    out = [{"local_id": c.local_id, "title": c.title, "rows": by_claim.get(c.local_id, [])} for c in claims]
    if not options.get("empty_issues"):
        out = [i for i in out if i["rows"]]
    loose = [r["n"] for r in rows if not r["issues"]]
    if loose and not filters.get("claim"):
        out.append({"local_id": "", "title": "Not linked to an issue", "rows": loose})
    return out


def _people(rows: list[dict], options: dict) -> list[dict]:
    chosen = with_merged(options.get("people") or [])
    people: dict[int, dict] = {}
    for r in rows:
        for p in r["people"]:
            if chosen and p["party"] not in chosen:
                continue
            entry = people.setdefault(p["party"], {"name": p["name"], "rows": [], "roles": []})
            if r["n"] not in entry["rows"]:
                entry["rows"].append(r["n"])
            if p["role"] not in entry["roles"]:
                entry["roles"].append(p["role"])
    return sorted(people.values(), key=lambda e: e["name"].casefold())


def _documents(ctx: snapshots.Ctx, rows: list[dict]) -> list[dict]:
    cited = defaultdict(set)
    for r in rows:
        for ref in r["sources"]:
            cited[ref].add(r["n"])
    docs: dict[tuple, dict] = {}
    for s in ctx.sources:
        key = (s["evidence_label"], s["version"])
        d = docs.setdefault(key, {"evidence_label": s["evidence_label"], "version": s["version"],
                                  "title": s["title"], "case_labels": s["case_labels"], "pages": [],
                                  "sources": [], "events": set()})
        d["sources"].append(s["ref"])
        d["events"] |= cited.get(s["ref"], set())
        if s["page_start"] is not None:
            d["pages"].append(s["page_start"] if s["page_start"] == s["page_end"] or s["page_end"] is None
                              else f"{s['page_start']}–{s['page_end']}")
    out = []
    for d in sorted(docs.values(), key=lambda d: snapshots._natural(d["evidence_label"])):
        out.append({**d, "pages": [str(p) for p in dict.fromkeys(d["pages"])], "events": sorted(d["events"])})
    return out


def _exhibits(proceeding: Proceeding, documents: list[dict]) -> list[dict]:
    from caseorg_legal.binders.models import CourtExhibit

    labels = {d["evidence_label"]: d for d in documents}
    marked = defaultdict(list)
    for ex in (CourtExhibit.objects.filter(proceeding=proceeding, evidence_item__label__in=list(labels))
               .exclude(status=CourtExhibit.Status.WITHDRAWN).select_related("evidence_item")
               .order_by("hearing", "designation")):
        marked[ex.evidence_item.label].append(ex)
    out = []
    for label, d in labels.items():
        exs = marked.get(label) or []
        designations = [e.designation for e in exs] or list(d["case_labels"])
        if not designations:
            continue
        out.append({
            "designation": ", ".join(designations),
            "hearing": ", ".join(dict.fromkeys(e.hearing for e in exs if e.hearing)),
            "status": ", ".join(dict.fromkeys(e.get_status_display() for e in exs)) or "Case label",
            "date": ", ".join(e.date.isoformat() for e in exs if e.date),
            "evidence_label": label,
            "title": d["title"],
            "events": d["events"],
        })
    return sorted(out, key=lambda e: snapshots._natural(e["designation"]))


def _attach_files(proceeding, sources: list[dict]) -> dict[str, object]:
    """Give each source the relative path of its document inside the pack; return {path: version}."""
    from caseorg_core.documents import scope
    from caseorg_core.documents.models import DocumentVersion

    files: dict[str, object] = {}
    for s in sources:
        version = (DocumentVersion.objects.select_related("evidence_item", "blob")
                   .filter(evidence_item=scope.find_item(proceeding, s["evidence_label"]), number=s["version"]).first())
        ext = ""
        if version is not None and "." in (version.original_name or ""):
            ext = "." + version.original_name.rsplit(".", 1)[-1].lower()[:8]
        safe = "".join(ch for ch in s["evidence_label"] if ch.isalnum() or ch in "-_")
        path = f"documents/{safe}-v{s['version']}{ext}"
        s["file"] = path
        if version is not None:
            files[path] = version
    return files


def collect(proceeding: Proceeding, user, request: dict, *, frozen_at=None) -> tuple[dict, int, dict]:
    """``(data, omitted_count, {pack path: DocumentVersion})`` for a cleaned report request."""
    kind = request["kind"]
    audience = request["audience"]
    filters = request["filters"]
    options = request["options"]
    scope = snapshots.Scope("case", None, None, f"{proceeding.code} {proceeding.title}".strip())
    ctx = snapshots.Ctx(proceeding, user, audience, None, scope, None, None)
    payloads = report_filters.list_rows(proceeding, filters)
    rows = _cleared_rows(ctx, payloads, options)
    for claim in ClaimIssue.objects.filter(proceeding=proceeding):
        ctx.record("claim", claim)
    files = _attach_files(proceeding, ctx.sources)
    data = {
        "format": FORMAT,
        "kind": kind,
        "kind_label": REPORT_LABELS[kind],
        "title": request.get("title") or REPORT_LABELS[kind],
        "audience": audience,
        "proceeding": {"code": proceeding.code, "title": proceeding.title},
        "frozen_at": snapshots._frozen_iso(frozen_at),
        "header_line": options.get("header_line") or "",
        "filters": report_filters.describe(filters),
        "options": options,
        "notice": snapshots.NOTICE[audience],
        "rows": [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows],
        "sources": ctx.sources,
        "authorities": [],
    }
    if kind == "events_by_issue":
        data["issues"] = _issues(proceeding, rows, options, filters)
    if kind == "people_with_events":
        data["people"] = _people(rows, options)
    if kind in ("document_list", "exhibit_list"):
        data["documents"] = _documents(ctx, rows)
    if kind == "exhibit_list":
        data["exhibits"] = _exhibits(proceeding, data["documents"])
    if kind == "places_and_things":
        data["things"] = report_extra.places_and_things(ctx, rows, options)
    if kind == "transcript_excerpts":
        data["witnesses"] = report_extra.transcript_excerpts(ctx, options, filters)
    records = [{"kind": k, "id": i, "revision": rev} for k, i, rev in sorted(ctx.records, key=lambda t: (t[0], t[1]))]
    data["revisions"] = {"inputs_sha256": "", "records": records}
    data["revisions"]["inputs_sha256"] = snapshots.inputs_sha256(data)
    return data, ctx.omitted_count, files


def preview(proceeding: Proceeding, user, raw) -> dict:
    """The first page as HTML plus the counts the form shows; nothing is stored."""
    from .report_render import preview_html

    if not isinstance(raw, dict):
        raise AnalysisError("Send the report request as an object.")
    request = clean_request(proceeding, user, raw)
    data, omitted, _files = collect(proceeding, user, request)
    return {
        "title": data["title"],
        "html": preview_html(data),
        "row_count": len(data["rows"]),
        "omitted_count": omitted,
        "undated_left_out": report_filters.undated_left_out(proceeding, request["filters"]),
        "filters": data["filters"],
    }


def people_options(proceeding: Proceeding) -> list[dict]:
    """People who take part in this proceeding's events (for "Choose people…")."""
    ids = Event.objects.filter(links__proceeding=proceeding).values_list("roles__party_id", flat=True)
    return [{"id": p.id, "name": p.name} for p in Party.objects.filter(id__in=[i for i in ids if i]).order_by("name")]
