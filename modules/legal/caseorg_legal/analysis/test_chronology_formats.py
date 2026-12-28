"""Events found in CSV, OpenDocument, RTF and saved email files."""

import io
import zipfile

from caseorg_core.documents.models import DocumentVersion, UseGrant
from caseorg_core.extraction.models import ExtractionRun
from caseorg_core.extraction.tests import client, ingest, process, user  # noqa: F401
from caseorg_core.extraction.vendor_formats import ODS_MEDIA, ODT_MEDIA, RTF_MEDIA

from .models import GraphSuggestion
from .services import timeline_discovery as discovery
from .test_evidence_matching import receipt_case  # noqa: F401
from .test_chronology_shared import _discover_all

EMLX_MEDIA = "message/x-emlx"


def _build_ods_schedule() -> bytes:
    content = """<?xml version="1.0" encoding="UTF-8"?>
<office:document-content
    xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
    xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"
    xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"
    office:version="1.2">
  <office:body><office:spreadsheet>
    <table:table table:name="Milestones">
      <table:table-row>
        <table:table-cell office:value-type="string"><text:p>Date</text:p></table:table-cell>
        <table:table-cell office:value-type="string"><text:p>Action</text:p></table:table-cell>
        <table:table-cell office:value-type="string"><text:p>Status</text:p></table:table-cell>
        <table:table-cell office:value-type="string"><text:p>Calc</text:p></table:table-cell>
      </table:table-row>
      <table:table-row>
        <table:table-cell office:value-type="string"><text:p>2026-04-11</text:p></table:table-cell>
        <table:table-cell office:value-type="string"><text:p>Valve Replacement Completed</text:p></table:table-cell>
        <table:table-cell office:value-type="string"><text:p>Verified</text:p></table:table-cell>
        <table:table-cell office:value-type="float" table:formula="of:=SUM([.A1:.A2])" office:value="42"><text:p>42</text:p></table:table-cell>
      </table:table-row>
      <table:table-row>
        <table:table-cell office:value-type="string"><text:p>2026-04-15</text:p></table:table-cell>
        <table:table-cell office:value-type="string"><text:p>Pressure Audit Scheduled</text:p></table:table-cell>
        <table:table-cell office:value-type="string"><text:p>Pending</text:p></table:table-cell>
        <table:table-cell office:value-type="string"><text:p>Note</text:p></table:table-cell>
      </table:table-row>
      <table:table-row>
        <table:table-cell office:value-type="string" table:formula="of:=DATE(2026;4;19)"><text:p>2026-04-19</text:p></table:table-cell>
        <table:table-cell office:value-type="string"><text:p>Formula Only ODS Milestone</text:p></table:table-cell>
        <table:table-cell office:value-type="string"><text:p>Verified</text:p></table:table-cell>
        <table:table-cell office:value-type="string"><text:p>Note</text:p></table:table-cell>
      </table:table-row>
    </table:table>
  </office:spreadsheet></office:body>
</office:document-content>"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("mimetype", ODS_MEDIA, compress_type=zipfile.ZIP_STORED)
        zf.writestr("content.xml", content)
    return buf.getvalue()


def _build_odt_memorandum() -> bytes:
    content = """<?xml version="1.0" encoding="UTF-8"?>
<office:document-content
    xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
    xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"
    xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"
    office:version="1.2">
  <office:body><office:text>
    <text:h text:outline-level="1">Inspection Memorandum</text:h>
    <text:p>Date: 2026-04-14</text:p>
    <text:p>The synthetic inspector recorded a pressure drop on 2026-04-10.</text:p>
    <text:p>The same day the technician photographed the intake valve.</text:p>
    <table:table table:name="Schedule">
      <table:table-row>
        <table:table-cell><text:p>Event</text:p></table:table-cell>
        <table:table-cell><text:p>Date</text:p></table:table-cell>
      </table:table-row>
      <table:table-row>
        <table:table-cell><text:p>Pump Housing Replaced</text:p></table:table-cell>
        <table:table-cell><text:p>2026-04-12</text:p></table:table-cell>
      </table:table-row>
    </table:table>
  </office:text></office:body>
</office:document-content>"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("mimetype", ODT_MEDIA, compress_type=zipfile.ZIP_STORED)
        zf.writestr("content.xml", content)
    return buf.getvalue()


def _build_rtf_notice() -> bytes:
    return (
        r"{\rtf1\ansi\deff0 "
        r"Synthetic Site Notice.\par "
        r"The synthetic contractor delivered the spare transformer on 2026-04-16.\par "
        r"The vendor never delivered the backup generator on 2026-04-17.\par "
        r"}"
    ).encode("ascii")


def _build_emlx_message() -> bytes:
    rfc822 = (
        "From: Ops Lead <ops@synthetic.example.invalid>\r\n"
        "To: Counsel Desk <desk@synthetic.example.invalid>\r\n"
        "Date: Tue, 14 Apr 2026 09:30:00 +0900\r\n"
        "Subject: Synthetic Boiler Update\r\n"
        "Message-ID: <boiler-20260414@synthetic.example.invalid>\r\n"
        "Content-Type: text/plain; charset=utf-8\r\n"
        "\r\n"
        "The synthetic boiler tripped offline 3 days earlier.\r\n"
        "The previous week the contractor flushed the main pipe.\r\n"
        "The same day operations logged the outage ticket.\r\n"
        "\r\n"
        "On Mon, 13 Apr 2026, Vendor wrote:\r\n"
        "> The vendor allegedly replaced the seal on 2026-03-01.\r\n"
        "\r\n"
        "-- \r\n"
        "Signed 2026-01-15 Ops Lead\r\n"
    ).encode("utf-8")
    plist = b'<?xml version="1.0" encoding="UTF-8"?><plist version="1.0"><dict></dict></plist>'
    return f"{len(rfc822)}\n".encode("ascii") + rfc822 + b"\n" + plist


def test_csv_chronology_discovery_and_denial_handling(user, receipt_case):
    csv_bytes = (
        "Incident Date,Event Summary,Status\n"
        "2026-04-02,Cooling Pump Shut Down,Confirmed\n"
        "2026-04-03,Backup Pump Replacement,Cancelled\n"
        "2026-04-04,OK,Done\n"
    ).encode("utf-8")
    version = ingest(user, csv_bytes, "incidents.csv")
    run = process(version)
    assert version.kind == DocumentVersion.Kind.CSV

    _discover_all(user, receipt_case, run)
    proposals = list(GraphSuggestion.objects.filter(proceeding=receipt_case, rule=discovery.RULE).order_by("pk"))
    events = [p for p in proposals if p.kind == GraphSuggestion.Kind.EVENT]
    propositions = [p for p in proposals if p.kind == GraphSuggestion.Kind.PROPOSITION]

    assert len(events) == 1
    assert events[0].payload["date"]["date_start"] == "2026-04-02"
    assert "Cooling Pump Shut Down" in events[0].payload["description"]
    assert events[0].citations.get().anchor.segments[0]["block_key"] == "s1:r2"
    assert discovery.available(events[0], user)

    assert len(propositions) == 1
    assert "Backup Pump Replacement" in propositions[0].payload["text"]
    assert discovery.available(propositions[0], user)


def test_ods_chronology_discovery_and_formula_exclusion(user, receipt_case):
    version = ingest(user, _build_ods_schedule(), "milestones.ods")
    run = process(version)
    assert version.kind == DocumentVersion.Kind.OTHER
    assert version.blob.media_type == ODS_MEDIA

    _discover_all(user, receipt_case, run)
    proposals = list(GraphSuggestion.objects.filter(proceeding=receipt_case, rule=discovery.RULE).order_by("pk"))
    events = [p for p in proposals if p.kind == GraphSuggestion.Kind.EVENT]
    propositions = [p for p in proposals if p.kind == GraphSuggestion.Kind.PROPOSITION]

    assert len(events) == 1
    assert events[0].payload["date"]["date_start"] == "2026-04-11"
    assert "Valve Replacement Completed" in events[0].payload["description"]
    assert "42" not in events[0].payload["description"]
    assert events[0].citations.get().anchor.segments[0]["block_key"] == "s1:r2"
    assert discovery.available(events[0], user)

    # Formula-date row excluded; pending row becomes PROPOSITION.
    assert len(propositions) == 1
    assert "Pressure Audit Scheduled" in propositions[0].payload["text"]
    assert "Formula Only ODS Milestone" not in " ".join(str(p.payload) for p in proposals)

    UseGrant.objects.filter(proceeding=receipt_case, acquisition__blob=version.blob).update(status="revoked")
    assert not discovery.available(events[0], user)


def test_odt_chronology_discovery_paragraphs_tables_and_doc_date_anchor(user, receipt_case):
    version = ingest(user, _build_odt_memorandum(), "inspection-memo.odt")
    run = process(version)
    assert version.kind == DocumentVersion.Kind.OTHER
    assert version.blob.media_type == ODT_MEDIA

    _discover_all(user, receipt_case, run)
    events = list(GraphSuggestion.objects.filter(
        proceeding=receipt_case, rule=discovery.RULE, kind=GraphSuggestion.Kind.EVENT,
    ).order_by("pk"))
    dates = {e.payload["date"]["date_start"]: e for e in events}
    # Paragraph explicit date, document-date-anchored "The same day", and table row date.
    assert "2026-04-10" in dates
    assert "2026-04-14" in dates
    assert "2026-04-12" in dates
    assert "intake valve" in dates["2026-04-14"].payload["description"]
    assert dates["2026-04-14"].citations.count() == 2
    assert "Pump Housing Replaced" in dates["2026-04-12"].payload["description"]
    assert all(discovery.available(e, user) for e in events)

    UseGrant.objects.filter(proceeding=receipt_case, acquisition__blob=version.blob).update(status="revoked")
    assert not any(discovery.available(e, user) for e in events)


def test_rtf_chronology_discovery_and_denial_handling(user, receipt_case):
    version = ingest(user, _build_rtf_notice(), "site-notice.rtf")
    run = process(version)
    assert version.kind == DocumentVersion.Kind.OTHER
    assert version.blob.media_type == RTF_MEDIA

    _discover_all(user, receipt_case, run)
    proposals = list(GraphSuggestion.objects.filter(proceeding=receipt_case, rule=discovery.RULE).order_by("pk"))
    events = [p for p in proposals if p.kind == GraphSuggestion.Kind.EVENT]
    propositions = [p for p in proposals if p.kind == GraphSuggestion.Kind.PROPOSITION]

    delivered, missed = events
    assert delivered.payload["date"]["date_start"] == "2026-04-16"
    assert "spare transformer" in delivered.payload["description"]
    # A delivery that never came is offered, and it says first that it did not happen.
    assert missed.payload["date"]["date_start"] == "2026-04-17"
    assert missed.payload["description"].startswith("Did not happen: delivery. ")
    assert "backup generator" in missed.payload["description"]
    assert all(discovery.available(event, user) for event in events)
    assert propositions == []


def test_emlx_chronology_discovery_excludes_quotes_and_signatures(user, receipt_case):
    version = ingest(user, _build_emlx_message(), "boiler-update.emlx")
    assert version.kind == DocumentVersion.Kind.EMAIL
    assert version.blob.media_type == EMLX_MEDIA
    process(version)
    run = version.extraction_runs.order_by("-generation").first()
    assert run.status == ExtractionRun.Status.READY
    assert run.profile == "email-v1"

    _discover_all(user, receipt_case, run)
    events = list(GraphSuggestion.objects.filter(
        proceeding=receipt_case, rule=discovery.RULE, kind=GraphSuggestion.Kind.EVENT,
    ).order_by("pk"))
    descriptions = [e.payload["description"] for e in events]

    # Sent-date metadata event + 3 body relative-date events.
    assert any("Email sender reports sending the message" in d for d in descriptions)
    earlier = next(e for e in events if "boiler tripped offline" in e.payload["description"])
    assert earlier.payload["date"]["date_start"] == "2026-04-11"
    assert earlier.citations.count() == 2

    prev_week = next(e for e in events if "flushed the main pipe" in e.payload["description"])
    assert prev_week.payload["date"]["date_start"] == "2026-04-06"
    assert prev_week.payload["date"]["date_end"] == "2026-04-12"
    assert prev_week.payload["date"]["range_meaning"] == "between"

    same_day = next(e for e in events if "logged the outage ticket" in e.payload["description"])
    assert same_day.payload["date"]["date_start"] == "2026-04-14"

    # Quoted reply (2026-03-01) and signature (2026-01-15) must never be cited as narrative events.
    all_text = " ".join(descriptions)
    assert "2026-03-01" not in all_text
    assert "2026-01-15" not in all_text
    assert all(discovery.available(e, user) for e in events)

    UseGrant.objects.filter(proceeding=receipt_case, acquisition__blob=version.blob).update(status="revoked")
    assert not any(discovery.available(e, user) for e in events)
