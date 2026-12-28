"""Qualify broadened chronology date and spreadsheet extraction on synthetic examples.

End-to-end qualification (real vault ingest -> extraction -> timeline_discovery.discover ->
suggestions.decide("accept") -> chronology.event_payload + timeline.build) covering:
  1. Non-ledger spreadsheet layouts (multi-row headers, deep preamble, split Y/M/D,
     split Date+Time, 3+ date columns with metadata, 2-column vertical KV, vertically
     merged dates with context anchor, CSV incident log, ODS schedule).
  2. Broadened date wording & non-ledger document formats (YYYY/MM/DD, ordinal/verbose
     English, shorthand EN/KO ranges, period boundaries, legal qualifiers, EN/KO
     procedural/minutes phrasing, bounded relative dates in .emlx/.odt/.rtf, promises).
  3. Ambiguous, unsafe, and non-occurrence dates staying OUT of the dated timeline
     (03/04/2026 in prose & spreadsheet, yearless/seasonal dates, boundary qualifiers
     before/after/about, non-promise boundaries, invalid dates, formula/hidden/blank/
     competing-date-column spreadsheet rows, denials/planned/cancelled rows).
  4. Accepted event source-link integrity (every accepted Event links via EventAccount
     to a resolved Anchor on the exact ingested DocumentVersion, exposes a non-empty
     source locator & verbatim quote in event_payload, and respects UseGrant scoping).

Runs strictly on synthetic in-memory fixtures inside a rolled-back transaction and a
temporary vault directory so no live database or vault state is modified.
"""

from __future__ import annotations

import argparse
import datetime as dt
import io
import json
import os
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

import openpyxl


# ------------------------------------------------------------------ synthetic fixture builders


def _save_wb(wb: openpyxl.Workbook, xml_replacements: dict[str, list[tuple[str, str]]] | None = None) -> bytes:
    buf = io.BytesIO()
    wb.save(buf)
    raw = buf.getvalue()
    if not xml_replacements:
        return raw
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw), "r") as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename in xml_replacements:
                xml = data.decode("utf-8")
                for old, new in xml_replacements[item.filename]:
                    xml = xml.replace(old, new)
                data = xml.encode("utf-8")
            zout.writestr(item, data)
    return out.getvalue()


def _xlsx_multirow_and_unsafe() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Incident Log"
    ws["A1"] = "Synthetic Facility Incident Schedule"
    ws.append(["Schedule", "Incident", "Incident", "Derived", "Internal"])
    ws.append(["Event Date", "Activity", "Status", "Formula Note", "Hidden Notes"])
    ws.append(["2026-04-10", "Main breaker inspected", "Completed", "=B4", "HIDDEN_COL_TOKEN"])
    ws.append(["03/04/2026", "Ambiguous numeric date row", "Completed", "", ""])
    ws.append(["2026-04-18", "Backup turbine overhaul", "Planned tentative check", "", ""])
    ws.append(["2026-04-19", "Transformer surge claim", "Denied by engineer", "", ""])
    ws.append(["=DATE(2026,4,20)", "Formula date row", "Completed", "", ""])
    ws.append(["2026-04-21", '="Computed formula text"', "Completed", "", ""])
    ws.append(["", "Unmerged blank date row", "Completed", "", ""])
    ws.append(["2026-04-25", "Hidden row incident", "Completed", "", ""])
    ws.row_dimensions[11].hidden = True
    ws.column_dimensions["E"].hidden = True

    hidden_ws = wb.create_sheet("Hidden Archive")
    hidden_ws.sheet_state = "hidden"
    hidden_ws.append(["Event Date", "Activity", "Status"])
    hidden_ws.append(["2026-04-26", "Hidden sheet incident", "Completed"])

    return _save_wb(
        wb,
        {
            "xl/worksheets/sheet1.xml": [
                ("<f>B4</f></c>", "<f>B4</f><v>Main breaker inspected</v></c>"),
                ("<f>DATE(2026,4,20)</f></c>", "<f>DATE(2026,4,20)</f><v>2026-04-20</v></c>"),
                (
                    '<f>="Computed formula text"</f></c>',
                    '<f>="Computed formula text"</f><v>Computed formula text</v></c>',
                ),
            ]
        },
    )


def _xlsx_deep_preamble() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Project Timeline"
    for idx in range(1, 13):
        ws.append([f"Cover line {idx}: synthetic project briefing metadata"])
    ws.append(["Start Date", "End Date", "Milestone", "Outcome"])
    ws.append(["2026-05-01", "2026-05-05", "Site foundation poured", "Signed off"])
    ws.append(["2026-05-12", "", "Structural inspection passed", "Verified"])
    return _save_wb(wb)


def _xlsx_split_ymd() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "YMD Log"
    ws.append(["Year", "Month", "Day", "Event", "Notes"])
    ws.append([2026, "April", 14, "Cooling tower flushed", "Completed"])
    ws.append([2026, 2, 30, "Invalid February 30 row", "Completed"])
    ws2 = wb.create_sheet("연월일 기록")
    ws2.append(["연도", "월", "일", "내용"])
    ws2.append([2026, 4, 15, "배관 점검 완료"])
    return _save_wb(wb)


def _xlsx_split_date_time() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Shift Log"
    ws.append(["Date", "Time", "Entry", "Status"])
    ws.append(["2026-04-16", "2:30 PM", "Emergency valve closed", "Confirmed"])
    return _save_wb(wb)


def _xlsx_multi_date_metadata() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Ticket Register"
    ws.append(["Created On", "Incident Date", "Last Modified", "Summary"])
    ws.append(["2026-04-01", "2026-04-12", "2026-04-19", "Water sensor tripped in bay 3"])
    return _save_wb(wb)


def _xlsx_competing_date_columns() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Ambiguous Dates"
    ws.append(["Signed Date", "Filed Date", "Item"])
    ws.append(["2026-04-02", "2026-04-09", "Competing two-date row"])
    return _save_wb(wb)


def _xlsx_vertical_kv() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Filing Sheet"
    ws.append(["Petition Filed", "2026-04-03"])
    ws.append(["Notice Served", "2026/04/08"])
    ws.append(["Hearing Planned", "2026-05-20"])
    ws.append(["Ambiguous Stamp", "03/04/2026"])
    return _save_wb(wb)


def _xlsx_merged_dates() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Inspection Days"
    ws.append(["Date", "Activity", "Status"])
    ws.append(["2026-04-17", "Morning leak check", "Completed"])
    ws.append(["", "Afternoon pressure test", "Completed"])
    ws.merge_cells("A2:A3")
    ws.append(["", "Unmerged trailing blank date", "Completed"])
    return _save_wb(wb)


def _csv_incident_log() -> bytes:
    return (
        "Incident Date,Location,Event Description,Status\n"
        "2026/04/11,North Pump Room,Auxiliary pump restarted,Verified\n"
        "03/04/2026,South Vault,Ambiguous CSV date check,Verified\n"
        "2026-04-29,Roof Deck,Drone survey scheduled,Planned\n"
    ).encode("utf-8")


def _ods_maintenance_schedule() -> bytes:
    from caseorg_core.extraction.vendor_formats import ODS_MEDIA

    content = """<?xml version="1.0" encoding="UTF-8"?>
<office:document-content
    xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
    xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"
    xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"
    office:version="1.2">
  <office:body><office:spreadsheet>
    <table:table table:name="Maintenance">
      <table:table-row>
        <table:table-cell office:value-type="string"><text:p>Date</text:p></table:table-cell>
        <table:table-cell office:value-type="string"><text:p>Action</text:p></table:table-cell>
        <table:table-cell office:value-type="string"><text:p>Status</text:p></table:table-cell>
      </table:table-row>
      <table:table-row>
        <table:table-cell office:value-type="string"><text:p>2026-04-13</text:p></table:table-cell>
        <table:table-cell office:value-type="string"><text:p>Intake seal replaced</text:p></table:table-cell>
        <table:table-cell office:value-type="string"><text:p>Verified</text:p></table:table-cell>
      </table:table-row>
      <table:table-row>
        <table:table-cell office:value-type="string"><text:p>2026-04-22</text:p></table:table-cell>
        <table:table-cell office:value-type="string"><text:p>Calibration audit postponed</text:p></table:table-cell>
        <table:table-cell office:value-type="string"><text:p>Cancelled</text:p></table:table-cell>
      </table:table-row>
      <table:table-row>
        <table:table-cell office:value-type="string" table:formula="of:=DATE(2026;4;24)"><text:p>2026-04-24</text:p></table:table-cell>
        <table:table-cell office:value-type="string"><text:p>Formula ODS row</text:p></table:table-cell>
        <table:table-cell office:value-type="string"><text:p>Verified</text:p></table:table-cell>
      </table:table-row>
    </table:table>
  </office:spreadsheet></office:body>
</office:document-content>"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("mimetype", ODS_MEDIA, compress_type=zipfile.ZIP_STORED)
        zf.writestr("content.xml", content)
    return buf.getvalue()


def _odt_date_wordings() -> bytes:
    from caseorg_core.extraction.vendor_formats import ODT_MEDIA

    paragraphs = [
        "Date: 2026-04-20",
        "The engineer tested the generator on 2026/04/05.",
        "The contractor submitted the compliance bond on April 10th, 2026.",
        "The parties signed the amended protocol on the 1st day of May, 2026.",
        "Site dewatering ran from April 10–14, 2026.",
        "The vendor promised to deliver the spare seal on 2026-05-18.",
        "The vendor promised to deliver the permit no later than 2026-05-15.",
        "Site clearing started at the beginning of April 2026.",
        "Quarterly auditing completed in Q2 2026.",
    ]
    body = "".join(f"<text:p>{p}</text:p>" for p in paragraphs)
    content = f"""<?xml version="1.0" encoding="UTF-8"?>
<office:document-content
    xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
    xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"
    office:version="1.2">
  <office:body><office:text><text:h text:outline-level="1">Synthetic Date Memo</text:h>{body}</office:text></office:body>
</office:document-content>"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("mimetype", ODT_MEDIA, compress_type=zipfile.ZIP_STORED)
        zf.writestr("content.xml", content)
    return buf.getvalue()


def _rtf_procedural_and_ambiguous() -> bytes:
    lines = [
        "Synthetic Procedural Minutes.",
        "Order entered on 15 May 2026.",
        "The clerk logged a receipt on 03/04/2026.",
        "The inspector visited on 4 March.",
        "The shipment arrived in April.",
        "The drainage work started in Spring 2026.",
        "The notice was issued on or about April 10, 2026.",
        "The tenant vacated prior to 2026-05-01.",
        "Repairs resumed subsequent to 2026-03-01.",
        "The dossier was closed by May 8, 2026.",
        "The pump has operated since March 2025.",
        "Access remained restricted until 2026-06-01.",
        "The invalid filing date was 2026-02-30.",
        "The contractor never delivered the spare seal on 2026-04-16.",
    ]
    return (r"{\rtf1\ansi\deff0 " + r"\par ".join(lines) + r"\par }").encode("ascii")


def _md_korean_wordings() -> bytes:
    return (
        "# 합성 회의록\n\n"
        "2026년 4월 9일 선고.\n\n"
        "2026년 4월 10일~14일 현장 정밀 점검을 진행했다.\n\n"
        "2026년 4월 중순 배수 공사를 마쳤다.\n\n"
        "2026년 4월 10일 경에 합의서를 전달했다.\n"
    ).encode("utf-8")


def _emlx_relative_dates() -> bytes:
    rfc822 = (
        "From: Ops Lead <ops@synthetic.example.invalid>\r\n"
        "To: Counsel Desk <desk@synthetic.example.invalid>\r\n"
        "Date: Fri, 17 Apr 2026 09:30:00 +0000\r\n"
        "Subject: Synthetic valve sequence\r\n"
        "Message-ID: <qualify-rel-001@synthetic.example.invalid>\r\n"
        "Content-Type: text/plain; charset=utf-8\r\n"
        "\r\n"
        "The same day the crew sealed the intake manifold.\r\n"
        "3 days earlier the technician isolated the east circuit.\r\n"
        "The previous week the surveyor recorded baseline readings.\r\n"
        "이틀 전 담당자가 현장 사진 보고서를 제출했다.\r\n"
        "> On 2026-04-01 someone wrote: quoted line must stay excluded.\r\n"
    ).encode("utf-8")
    return f"{len(rfc822)}\n".encode("ascii") + rfc822 + b"<?xml version='1.0'?><plist></plist>"


def _xlsx_native_dates_and_reversed() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Native Dates"
    ws.append(["Start Date", "End Date", "Activity", "Status"])
    ws.append([dt.date(2026, 4, 10), None, "Native ISO date check", "Completed"])
    ws["A2"].number_format = "yyyy-mm-dd"
    ws.append([dt.date(2026, 4, 11), None, "Native formatted date check", "Completed"])
    ws["A3"].number_format = "d-mmm-yyyy"
    ws.append([dt.datetime(2026, 4, 12, 14, 30), None, "Native timestamp check", "Completed"])
    ws["A4"].number_format = "yyyy-mm-dd hh:mm"
    ws.append([dt.date(2026, 5, 10), dt.date(2026, 5, 1), "Reversed range excluded", "Completed"])
    ws["A5"].number_format = "yyyy-mm-dd"
    ws["B5"].number_format = "yyyy-mm-dd"
    return _save_wb(wb)


def _csv_hyphenated_dotted_and_2digit() -> bytes:
    return (
        "Date,Activity,Status\n"
        "10-Apr-2026,Excel hyphenated DMY export,Verified\n"
        "Apr-12-2026,Excel hyphenated MDY export,Verified\n"
        "2026.04.13,Korean dotted ISO export,Verified\n"
        "2026. 4. 14.,Korean spaced dotted export,Verified\n"
        "03/04/26,Two-digit slash ambiguous row,Verified\n"
        "04-05-26,Two-digit dash ambiguous row,Verified\n"
    ).encode("utf-8")


def _xlsx_multi_sheet_mixed() -> bytes:
    wb = openpyxl.Workbook()
    s1 = wb.active
    s1.title = "Schedule"
    s1.append(["Event Date", "Milestone", "Status"])
    s1.append(["2026-04-21", "Primary sheet valve audit", "Completed"])

    s2 = wb.create_sheet("Key Dates")
    s2.append(["Certificate Issued", "2026-04-23"])
    s2.append(["Draft Stamp", "03/04/2026"])

    s3 = wb.create_sheet("Hidden Tab")
    s3.sheet_state = "hidden"
    s3.append(["Event Date", "Milestone"])
    s3.append(["2026-04-24", "Hidden tab secret event"])

    s4 = wb.create_sheet("Competing Dates")
    s4.append(["Signed Date", "Filed Date", "Item"])
    s4.append(["2026-04-02", "2026-04-09", "Multi-sheet competing date row"])
    return _save_wb(wb)


def _md_unanchored_and_reversed() -> bytes:
    return (
        "# Undated Field Notes\n\n"
        "The contractor called 3 days earlier.\n\n"
        "The same day the auxiliary pipe burst.\n\n"
        "이틀 전 담당자가 구두로 통보했다.\n\n"
        "Site trenching ran April 14–10, 2026.\n"
    ).encode("utf-8")


def _emlx_out_of_bounds_relative() -> bytes:
    rfc822 = (
        "From: Ops Lead <ops@synthetic.example.invalid>\r\n"
        "To: Counsel Desk <desk@synthetic.example.invalid>\r\n"
        "Date: Fri, 17 Apr 2026 09:30:00 +0000\r\n"
        "Subject: Synthetic long offset note\r\n"
        "Message-ID: <qualify-oob-001@synthetic.example.invalid>\r\n"
        "Content-Type: text/plain; charset=utf-8\r\n"
        "\r\n"
        "The pump tripped 45 days earlier.\r\n"
        "\r\n"
        "-- \r\n"
        "Signed 2026-01-10 Ops Lead\r\n"
    ).encode("utf-8")
    return f"{len(rfc822)}\n".encode("ascii") + rfc822 + b"\n<?xml version='1.0'?><plist version='1.0'><dict></dict></plist>"


# ------------------------------------------------------------------ verification helpers


@dataclass
class CaseResult:
    case_id: str
    category: str
    passed: bool
    detail: str
    events_accepted: int = 0
    placed_on_timeline: int = 0
    kept_undated: int = 0
    ambiguous_leaks: int = 0
    unlinked_events: int = 0


def _ingest_and_discover(proceeding, user, *, filename: str, raw: bytes, content_type: str):
    import hashlib

    from caseorg_core.documents.intake import import_file
    from caseorg_core.extraction import jobs as extraction_jobs
    from caseorg_legal.analysis.models import GraphSuggestion
    from caseorg_legal.analysis.services import timeline_discovery

    _ = content_type
    result = import_file(
        user=user,
        stream=io.BytesIO(raw),
        filename=filename,
        proceeding=proceeding,
        request_id=hashlib.sha256(f"{proceeding.code}:{filename}".encode() + raw[:64]).hexdigest()[:40],
        synthetic=True,
    )
    ver = result.version
    run = ver.extraction_runs.order_by("-generation").first()
    assert run is not None, f"No ExtractionRun created for {filename}"
    extraction_jobs.run_extraction(run.id)
    run = ver.extraction_runs.order_by("-generation").first()
    assert run is not None
    cursor = None
    while True:
        cursor = timeline_discovery.discover(user, proceeding, run, after_block=cursor)
        if cursor is None:
            break
    sgs = list(
        GraphSuggestion.objects.filter(
            proceeding=proceeding,
            rule=timeline_discovery.RULE,
            citations__anchor__version=ver,
        )
        .distinct()
        .order_by("id")
    )
    return ver, sgs


def _accept_and_verify_events(proceeding, user, ver, event_sgs):
    """Accept every EVENT suggestion and verify its EventAccount source link + timeline placement."""
    from caseorg_core.chronology import services as chronology
    from caseorg_core.chronology.models import Event
    from caseorg_core.citations.services import verify_anchor
    from caseorg_legal.analysis.services import suggestions, timeline

    accepted: list[tuple[Event, dict]] = []
    unlinked: list[str] = []

    for sg in event_sgs:
        reviewed = suggestions.review(
            proceeding,
            user,
            sg.local_id,
            {"revision": sg.revision, "action": "accept"},
        )
        assert reviewed.accepted_kind == "event" and reviewed.accepted_id, (
            f"Accept failed for {sg.local_id}: kind={reviewed.accepted_kind}, id={reviewed.accepted_id}"
        )
        ev = Event.objects.prefetch_related("accounts__anchor__version__evidence_item").get(
            pk=int(reviewed.accepted_id)
        )
        view = chronology.View(proceeding)
        payload = chronology.event_payload(ev, [view], view, strict=True)
        accounts = payload["accounts"] if payload else []

        # Every accepted event MUST link back to a resolved source Anchor on this exact DocumentVersion.
        if not accounts:
            unlinked.append(f"event:{ev.id} has 0 accounts")
        else:
            linked_ok = False
            for acc in accounts:
                src = acc.get("source")
                if not src or not src.get("anchor_id"):
                    continue
                db_acc = next((a for a in ev.accounts.all() if a.id == acc["id"]), None)
                if db_acc is None or db_acc.anchor_id is None:
                    continue
                if db_acc.anchor.version_id != ver.id:
                    unlinked.append(f"event:{ev.id} anchor version mismatch")
                    continue
                check = verify_anchor(db_acc.anchor)
                if check["status"] != "resolved":
                    unlinked.append(f"event:{ev.id} anchor {db_acc.anchor_id} status={check['status']}")
                    continue
                if not (src.get("where") and src.get("label") and (src.get("quote") or acc.get("wording"))):
                    unlinked.append(f"event:{ev.id} missing source metadata: {src}")
                    continue
                if src["label"] not in (acc.get("source_text") or ""):
                    unlinked.append(f"event:{ev.id} source_text missing label: {acc.get('source_text')!r}")
                    continue
                if db_acc.anchor.page_start is None and src["where"] not in (acc.get("source_text") or ""):
                    unlinked.append(
                        f"event:{ev.id} non-page source_text missing locator {src['where']!r}: {acc.get('source_text')!r}"
                    )
                    continue
                linked_ok = True
                break
            if not linked_ok:
                unlinked.append(f"event:{ev.id} has no verified source link")

        accepted.append((ev, payload))

    tl = timeline.build(proceeding, [])
    placed_items = {int(item["event_id"]): item for item in tl["items"] if item.get("type") == "event" and item.get("event_id")}
    undated_items = {
        int(item["event_id"]): item
        for item in tl["context"]["undated"]
        if item.get("type") == "event" and item.get("event_id")
    }
    for eid, item in (*placed_items.items(), *undated_items.items()):
        if int(item.get("account_count") or 0) < 1:
            unlinked.append(f"timeline event:{eid} has account_count={item.get('account_count')}")
    return accepted, set(placed_items), set(undated_items), unlinked


# ------------------------------------------------------------------ qualification runner


def run_qualification(user, proceeding) -> dict:
    """Run all synthetic chronology qualification checks against an isolated proceeding."""
    from caseorg_core.cases.models import Proceeding
    from caseorg_core.documents.models import UseGrant
    from caseorg_core.extraction.vendor_formats import ODS_MEDIA, ODT_MEDIA, RTF_MEDIA
    from caseorg_legal.analysis.models import GraphSuggestion, SuggestionCitation
    from caseorg_legal.analysis.services import timeline

    XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    EMLX = "message/x-emlx"
    results: list[CaseResult] = []

    case_seq = 0

    def _fresh_case(case_id: str) -> Proceeding:
        nonlocal case_seq
        case_seq += 1
        return Proceeding.objects.create(
            code=f"QCH-{case_seq:02d}",
            label=f"Qualify {case_id}",
            title=f"Synthetic Chronology Qualification {case_id}",
            is_synthetic=True,
        )

    def _run_case(
        case_id: str,
        category: str,
        filename: str,
        raw: bytes,
        content_type: str,
        *,
        expected_placed: list[tuple[str, str, str | None, str | None]],
        expected_undated_substrings: list[str] | None = None,
        expected_propositions_substrings: list[str] | None = None,
        forbidden_substrings: list[str] | None = None,
        require_context_citation_on: str | None = None,
        expected_where_substrings: dict[str, str] | None = None,
        check_idempotent_rediscovery: bool = False,
        check_grant_revocation: bool = False,
    ):
        """
        expected_placed: list of (desc_substring, expected_date_start_iso, expected_date_end_iso_or_none, expected_time_or_none)
        expected_undated_substrings: substrings of accepted EVENTs that MUST stay OUT of timeline['items'] and appear in context['undated'].
        expected_propositions_substrings: substrings expected as PROPOSITION (never EVENT).
        forbidden_substrings: substrings that MUST NOT appear in any discovered suggestion or timeline item.
        """
        p = _fresh_case(case_id)
        ver, sgs = _ingest_and_discover(p, user, filename=filename, raw=raw, content_type=content_type)
        event_sgs = [s for s in sgs if s.kind == GraphSuggestion.Kind.EVENT]
        prop_sgs = [s for s in sgs if s.kind == GraphSuggestion.Kind.PROPOSITION]

        accepted, placed_ids, undated_ids, unlinked = _accept_and_verify_events(p, user, ver, event_sgs)
        errors: list[str] = list(unlinked)
        ambiguous_leaks = 0

        # Check every expected placed dated event
        placed_events = [(ev, pl) for ev, pl in accepted if ev.id in placed_ids]
        undated_events = [(ev, pl) for ev, pl in accepted if ev.id in undated_ids]

        for sub, exp_start, exp_end, exp_time in expected_placed:
            matches = [ev for ev, _ in placed_events if sub in ev.description]
            if not matches:
                all_ev_descs = [f"{ev.description} [{ev.precision}:{ev.date_start}..{ev.date_end}]" for ev, _ in accepted]
                errors.append(f"missing placed event '{sub}' (got: {all_ev_descs})")
                continue
            ev = matches[0]
            got_start = ev.date_start.isoformat() if ev.date_start else None
            got_end = ev.date_end.isoformat() if ev.date_end else None
            got_time = ev.time_label or None
            if got_start != exp_start:
                errors.append(f"'{sub}' date_start={got_start} != {exp_start}")
            if exp_end is not None and got_end != exp_end:
                errors.append(f"'{sub}' date_end={got_end} != {exp_end}")
            if exp_time is not None and got_time != exp_time:
                errors.append(f"'{sub}' time={got_time} != {exp_time}")

        # Check every expected undated / ambiguous / qualified event stays STRICTLY OUT of placed timeline items
        for sub in expected_undated_substrings or ():
            leaked = [ev for ev, _ in placed_events if sub in ev.description]
            if leaked:
                ambiguous_leaks += len(leaked)
                errors.append(f"AMBIGUOUS LEAK onto dated timeline: '{sub}'")
            kept = [ev for ev, _ in undated_events if sub in ev.description]
            if not kept:
                all_ev_descs = [f"{ev.description} [{ev.precision}:{ev.date_qualifier}:{ev.date_start}]" for ev, _ in accepted]
                errors.append(f"expected undated event '{sub}' in context.undated (got: {all_ev_descs})")

        # Ensure NO unexpected extra placed events snuck onto the dated timeline
        if len(placed_events) != len(expected_placed):
            unexpected = [
                f"{ev.description} ({ev.date_start})"
                for ev, _ in placed_events
                if not any(sub in ev.description for sub, *_ in expected_placed)
            ]
            if unexpected:
                ambiguous_leaks += len(unexpected)
                errors.append(f"unexpected placed timeline events: {unexpected}")

        # Check propositions (denials / planned / cancelled) never became EVENTs
        for sub in expected_propositions_substrings or ():
            if not any(sub in json.dumps(s.payload, ensure_ascii=False) for s in prop_sgs):
                errors.append(f"missing PROPOSITION for '{sub}'")
            if any(sub in ev.description for ev, _ in accepted):
                ambiguous_leaks += 1
                errors.append(f"non-occurrence '{sub}' leaked into EVENT")

        # Check forbidden rows (hidden/formula/blank/invalid/quoted/competing-dates) never appeared anywhere
        all_texts = [json.dumps(s.payload, ensure_ascii=False) for s in sgs]
        for sub in forbidden_substrings or ():
            if any(sub in t for t in all_texts):
                ambiguous_leaks += 1
                errors.append(f"forbidden content leaked into suggestions: '{sub}'")

        # Optional: check merged-date origin CONTEXT citation is pinned and resolved
        if require_context_citation_on:
            target_sgs = [s for s in event_sgs if require_context_citation_on in (s.payload.get("description") or "")]
            if not target_sgs:
                errors.append(f"no EVENT suggestion for context citation check '{require_context_citation_on}'")
            else:
                ctx_cits = list(target_sgs[0].citations.filter(role=SuggestionCitation.Role.CONTEXT, resolved=True))
                if not ctx_cits:
                    errors.append(f"missing resolved CONTEXT citation on '{require_context_citation_on}'")

        # Optional: check exact source["where"] / source_text locators (e.g. sheet name + cell range)
        for desc_sub, where_sub in (expected_where_substrings or {}).items():
            matched_pl = [pl for ev, pl in accepted if desc_sub in ev.description and pl]
            if not matched_pl:
                errors.append(f"no accepted event for locator check '{desc_sub}'")
            else:
                accs = matched_pl[0].get("accounts") or []
                if not any(
                    where_sub in ((a.get("source") or {}).get("where") or "")
                    and where_sub in (a.get("source_text") or "")
                    for a in accs
                ):
                    errors.append(f"locator '{where_sub}' missing on '{desc_sub}': {accs}")

        # Optional: check discovery re-run idempotency (zero duplicate suggestions after acceptance)
        if check_idempotent_rediscovery:
            from caseorg_legal.analysis.services import timeline_discovery

            before_count = GraphSuggestion.objects.filter(
                proceeding=p, rule=timeline_discovery.RULE
            ).count()
            run = ver.extraction_runs.order_by("-generation").first()
            cursor = None
            while True:
                cursor = timeline_discovery.discover(user, p, run, after_block=cursor)
                if cursor is None:
                    break
            after_count = GraphSuggestion.objects.filter(
                proceeding=p, rule=timeline_discovery.RULE
            ).count()
            if after_count != before_count:
                errors.append(f"rediscovery created duplicates: {before_count} -> {after_count}")

        # Optional: check revoking UseGrant removes source visibility from timeline
        if check_grant_revocation and placed_events:
            UseGrant.objects.filter(
                proceeding=p, acquisition__evidence_item=ver.evidence_item
            ).update(status=UseGrant.Status.REVOKED)
            tl_after = timeline.build(p, [])
            leaked_after = [
                it
                for it in tl_after["items"]
                if it.get("type") == "event" and it.get("event_id") and int(it["event_id"]) in placed_ids
            ]
            # An accepted Event with all accounts revoked must not expose any source from the revoked item.
            from caseorg_core.chronology import services as chronology

            view_after = chronology.View(p)
            for ev, _ in placed_events:
                pl_after = chronology.event_payload(ev, [view_after], view_after, strict=True)
                if pl_after and any(
                    a.get("source") and a["source"]["label"] == ver.evidence_item.label for a in pl_after["accounts"]
                ):
                    errors.append(f"revoked source still visible on event:{ev.id}")
            _ = leaked_after

        results.append(
            CaseResult(
                case_id=case_id,
                category=category,
                passed=not errors,
                detail="ok" if not errors else "; ".join(errors),
                events_accepted=len(accepted),
                placed_on_timeline=len(placed_events),
                kept_undated=len(undated_events),
                ambiguous_leaks=ambiguous_leaks,
                unlinked_events=len(unlinked),
            )
        )

    # ---------------- Category 1: Non-ledger spreadsheet layouts ----------------

    _run_case(
        "xlsx-multirow-unsafe",
        "spreadsheet_layout",
        "incident-log.xlsx",
        _xlsx_multirow_and_unsafe(),
        XLSX,
        expected_placed=[("Main breaker inspected", "2026-04-10", None, None)],
        expected_undated_substrings=["Ambiguous numeric date row"],
        expected_propositions_substrings=["Backup turbine overhaul", "Transformer surge claim"],
        forbidden_substrings=[
            "Formula date row",
            "Computed formula text",
            "Unmerged blank date row",
            "Hidden row incident",
            "Hidden sheet incident",
            "HIDDEN_COL_TOKEN",
        ],
        check_grant_revocation=True,
    )

    _run_case(
        "xlsx-deep-preamble",
        "spreadsheet_layout",
        "project-timeline.xlsx",
        _xlsx_deep_preamble(),
        XLSX,
        expected_placed=[
            ("Site foundation poured", "2026-05-01", "2026-05-05", None),
            ("Structural inspection passed", "2026-05-12", None, None),
        ],
    )

    _run_case(
        "xlsx-split-ymd",
        "spreadsheet_layout",
        "ymd-log.xlsx",
        _xlsx_split_ymd(),
        XLSX,
        expected_placed=[
            ("Cooling tower flushed", "2026-04-14", None, None),
            ("배관 점검 완료", "2026-04-15", None, None),
        ],
        forbidden_substrings=["Invalid February 30 row"],
    )

    _run_case(
        "xlsx-split-date-time",
        "spreadsheet_layout",
        "shift-log.xlsx",
        _xlsx_split_date_time(),
        XLSX,
        expected_placed=[("Emergency valve closed", "2026-04-16", None, "14:30")],
    )

    _run_case(
        "xlsx-multi-date-metadata",
        "spreadsheet_layout",
        "ticket-register.xlsx",
        _xlsx_multi_date_metadata(),
        XLSX,
        expected_placed=[("Water sensor tripped in bay 3", "2026-04-12", None, None)],
    )

    _run_case(
        "xlsx-competing-date-cols",
        "ambiguous_exclusion",
        "competing-dates.xlsx",
        _xlsx_competing_date_columns(),
        XLSX,
        expected_placed=[],
        forbidden_substrings=["Competing two-date row"],
    )

    _run_case(
        "xlsx-vertical-kv",
        "spreadsheet_layout",
        "filing-sheet.xlsx",
        _xlsx_vertical_kv(),
        XLSX,
        expected_placed=[
            ("Petition Filed", "2026-04-03", None, None),
            ("Notice Served", "2026-04-08", None, None),
        ],
        expected_undated_substrings=["Ambiguous Stamp"],
        expected_propositions_substrings=["Hearing Planned"],
    )

    _run_case(
        "xlsx-merged-dates",
        "spreadsheet_layout",
        "inspection-days.xlsx",
        _xlsx_merged_dates(),
        XLSX,
        expected_placed=[
            ("Morning leak check", "2026-04-17", None, None),
            ("Afternoon pressure test", "2026-04-17", None, None),
        ],
        forbidden_substrings=["Unmerged trailing blank date"],
        require_context_citation_on="Afternoon pressure test",
    )

    _run_case(
        "csv-incident-log",
        "spreadsheet_layout",
        "site-incidents.csv",
        _csv_incident_log(),
        "text/csv",
        expected_placed=[("Auxiliary pump restarted", "2026-04-11", None, None)],
        expected_undated_substrings=["Ambiguous CSV date check"],
        expected_propositions_substrings=["Drone survey scheduled"],
    )

    _run_case(
        "ods-maintenance",
        "spreadsheet_layout",
        "maintenance.ods",
        _ods_maintenance_schedule(),
        ODS_MEDIA,
        expected_placed=[("Intake seal replaced", "2026-04-13", None, None)],
        expected_propositions_substrings=["Calibration audit postponed"],
        forbidden_substrings=["Formula ODS row"],
    )

    # ---------------- Category 2 & 3: New date wording, vendor formats & ambiguous exclusion ----------------

    _run_case(
        "odt-date-wordings",
        "date_wording",
        "date-memo.odt",
        _odt_date_wordings(),
        ODT_MEDIA,
        expected_placed=[
            ("tested the generator", "2026-04-05", None, None),
            ("compliance bond", "2026-04-10", None, None),
            ("amended protocol", "2026-05-01", None, None),
            ("Site dewatering", "2026-04-10", "2026-04-14", None),
            ("spare seal", "2026-05-18", None, None),
            ("Site clearing", "2026-04-01", "2026-04-10", None),
            ("Quarterly auditing", "2026-04-01", "2026-06-01", None),
        ],
        expected_undated_substrings=["no later than 2026-05-15"],
    )

    _run_case(
        "rtf-procedural-and-ambiguous",
        "ambiguous_exclusion",
        "procedural-minutes.rtf",
        _rtf_procedural_and_ambiguous(),
        RTF_MEDIA,
        expected_placed=[
            # A delivery that never came is an event only with the words that say so in front.
            ("Did not happen: delivery. “The contractor never delivered the spare seal", "2026-04-16", None, None),
            ("Order entered", "2026-05-15", None, None),
        ],
        expected_undated_substrings=[
            "logged a receipt",
            "inspector visited",
            "shipment arrived",
            "drainage work",
            "notice was issued",
            "tenant vacated",
            "Repairs resumed",
            "dossier was closed",
            "pump has operated",
            "Access remained restricted",
        ],
        forbidden_substrings=["invalid filing date"],
    )

    _run_case(
        "md-korean-wordings",
        "date_wording",
        "korean-minutes.md",
        _md_korean_wordings(),
        "text/markdown",
        expected_placed=[
            ("선고", "2026-04-09", None, None),
            ("현장 정밀 점검", "2026-04-10", "2026-04-14", None),
            ("배수 공사", "2026-04-11", "2026-04-20", None),
        ],
        expected_undated_substrings=["합의서를 전달했다"],
    )

    _run_case(
        "emlx-relative-dates",
        "date_wording",
        "valve-sequence.emlx",
        _emlx_relative_dates(),
        EMLX,
        expected_placed=[
            ("Email sender reports sending", "2026-04-17", None, None),
            ("intake manifold", "2026-04-17", None, None),
            ("east circuit", "2026-04-14", None, None),
            ("baseline readings", "2026-04-06", "2026-04-12", None),
            ("현장 사진 보고서", "2026-04-15", None, None),
        ],
        forbidden_substrings=["quoted line must stay excluded"],
        require_context_citation_on="east circuit",
    )

    _run_case(
        "xlsx-native-dates-and-reversed",
        "spreadsheet_layout",
        "native-dates.xlsx",
        _xlsx_native_dates_and_reversed(),
        XLSX,
        expected_placed=[
            ("Native ISO date check", "2026-04-10", None, None),
            ("Native formatted date check", "2026-04-11", None, None),
            ("Native timestamp check", "2026-04-12", None, "14:30"),
        ],
        forbidden_substrings=["Reversed range excluded"],
        expected_where_substrings={
            "Native ISO date check": "'Native Dates'!A2",
            "Native timestamp check": "'Native Dates'!A4",
        },
        check_idempotent_rediscovery=True,
    )

    _run_case(
        "csv-hyphenated-dotted-2digit",
        "date_wording",
        "excel-export.csv",
        _csv_hyphenated_dotted_and_2digit(),
        "text/csv",
        expected_placed=[
            ("Excel hyphenated DMY export", "2026-04-10", None, None),
            ("Excel hyphenated MDY export", "2026-04-12", None, None),
            ("Korean dotted ISO export", "2026-04-13", None, None),
            ("Korean spaced dotted export", "2026-04-14", None, None),
        ],
        expected_undated_substrings=[
            "Two-digit slash ambiguous row",
            "Two-digit dash ambiguous row",
        ],
    )

    _run_case(
        "xlsx-multi-sheet-mixed",
        "spreadsheet_layout",
        "multi-sheet-mixed.xlsx",
        _xlsx_multi_sheet_mixed(),
        XLSX,
        expected_placed=[
            ("Primary sheet valve audit", "2026-04-21", None, None),
            ("Certificate Issued", "2026-04-23", None, None),
        ],
        expected_undated_substrings=["Draft Stamp"],
        forbidden_substrings=["Hidden tab secret event", "Multi-sheet competing date row"],
        expected_where_substrings={
            "Primary sheet valve audit": "Schedule!A2:C2",
            "Certificate Issued": "'Key Dates'!A1:B1",
        },
    )

    _run_case(
        "md-unanchored-and-reversed",
        "ambiguous_exclusion",
        "undated-notes.md",
        _md_unanchored_and_reversed(),
        "text/markdown",
        expected_placed=[],
        expected_undated_substrings=[
            "contractor called",
            "auxiliary pipe burst",
            "구두로 통보했다",
        ],
        forbidden_substrings=["Site trenching"],
    )

    _run_case(
        "emlx-out-of-bounds-relative",
        "ambiguous_exclusion",
        "long-offset.emlx",
        _emlx_out_of_bounds_relative(),
        EMLX,
        expected_placed=[("Email sender reports sending", "2026-04-17", None, None)],
        expected_undated_substrings=["pump tripped 45 days earlier"],
        forbidden_substrings=["2026-01-10"],
    )

    passed = sum(1 for r in results if r.passed)
    failed = len(results) - passed
    ambiguous_leaked = sum(r.ambiguous_leaks for r in results)
    unlinked_total = sum(r.unlinked_events for r in results)
    events_accepted = sum(r.events_accepted for r in results)
    placed_total = sum(r.placed_on_timeline for r in results)
    undated_total = sum(r.kept_undated for r in results)

    return {
        "total_cases": len(results),
        "passed": passed,
        "failed": failed,
        "events_accepted": events_accepted,
        "placed_on_timeline": placed_total,
        "kept_out_of_timeline_undated": undated_total,
        "ambiguous_leaked_to_timeline": ambiguous_leaked,
        "unlinked_accepted_events": unlinked_total,
        "qualified": failed == 0 and ambiguous_leaked == 0 and unlinked_total == 0,
        "cases": [
            {
                "id": r.case_id,
                "category": r.category,
                "passed": r.passed,
                "events_accepted": r.events_accepted,
                "placed_on_timeline": r.placed_on_timeline,
                "kept_undated": r.kept_undated,
                "ambiguous_leaks": r.ambiguous_leaks,
                "unlinked_events": r.unlinked_events,
                "detail": r.detail,
            }
            for r in results
        ],
    }


def _run_standalone() -> dict:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "caseorg_legal_app.settings")
    import django

    django.setup()
    from django.contrib.auth import get_user_model
    from django.db import transaction
    from django.test import override_settings

    from caseorg_core.cases.models import Proceeding

    with tempfile.TemporaryDirectory(prefix="qualify-chronology-") as tmpdir:
        vault = Path(tmpdir) / "vault"
        (vault / "tmp").mkdir(parents=True, exist_ok=True)
        with override_settings(VAULT_DIR=vault):
            with transaction.atomic():
                User = get_user_model()
                user = User.objects.create_user(username="qualify_chronology_bot", password="synthetic-password")
                base = Proceeding.objects.create(
                    code="QCH-ROOT",
                    label="Qualification Root",
                    title="Qualification Root",
                    is_synthetic=True,
                )
                report = run_qualification(user, base)
                transaction.set_rollback(True)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Qualify broadened chronology extraction on synthetic examples.")
    parser.add_argument("--json", action="store_true", help="Emit structured JSON report.")
    args = parser.parse_args()

    report = _run_standalone()
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(
            f"Chronology qualification: {report['passed']}/{report['total_cases']} cases passed | "
            f"accepted={report['events_accepted']} (placed={report['placed_on_timeline']}, "
            f"undated={report['kept_out_of_timeline_undated']}) | "
            f"ambiguous_leaks={report['ambiguous_leaked_to_timeline']} | "
            f"unlinked_events={report['unlinked_accepted_events']} | "
            f"qualified={report['qualified']}"
        )
        for case in report["cases"]:
            mark = "PASS" if case["passed"] else "FAIL"
            print(f"  [{mark}] {case['id']} ({case['category']}): {case['detail']}")
    return 0 if report["qualified"] else 1


if __name__ == "__main__":
    sys.exit(main())
