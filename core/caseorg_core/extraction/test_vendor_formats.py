"""Vendor format detection, safe extraction (.emlx, .ods, .odt, .rtf), and fail-closed diagnostics."""

import hashlib
import io
import uuid
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command

from caseorg_core.cases.models import Proceeding
from caseorg_core.correspondence.models import EmailMessage
from caseorg_core.correspondence.services.ingest import MailOptions, import_mail_file
from caseorg_core.documents import detect as detect_mod
from caseorg_core.documents.detect import (
    EMLX_MEDIA,
    ODS_MEDIA,
    ODT_MEDIA,
    RTF_MEDIA,
    UnsupportedFile,
    detect,
    unwrap_emlx,
)
from caseorg_core.documents.intake import import_file
from caseorg_core.documents.models import DocumentVersion

from . import jobs, rtf, vendor_formats
from .models import ExtractionRun, SourceBlock
from .pdf import StepFailed

PASSWORD = "a-long-test-password"

ODF_NS = (
    'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
    'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
    'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
    'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"'
)


@pytest.fixture
def user(db, monkeypatch):
    monkeypatch.setenv("DEMO_USERNAME", "tester")
    monkeypatch.setenv("DEMO_PASSWORD", PASSWORD)
    call_command("seed_demo", "--no-files")
    return get_user_model().objects.get(username="tester")


def _ingest(user, data: bytes, name: str, code: str = "C1") -> DocumentVersion:
    res = import_file(
        user=user,
        stream=io.BytesIO(data),
        filename=name,
        proceeding=Proceeding.objects.get(code=code),
        request_id=uuid.uuid4().hex,
        synthetic=True,
    )
    return res.version


def _process(version: DocumentVersion) -> ExtractionRun:
    run = version.extraction_runs.order_by("-generation").first()
    assert run is not None and run.status == ExtractionRun.Status.PENDING, getattr(run, "error", "no run")
    jobs.run_extraction(run.id)
    run.refresh_from_db()
    return run


def _build_odf(mimetype: str, content_xml: str | bytes, extra: dict[str, bytes] | None = None) -> bytes:
    buf = io.BytesIO()
    with ZipFile(buf, "w", ZIP_DEFLATED) as z:
        z.writestr("mimetype", mimetype.encode("ascii"), compress_type=ZIP_STORED)
        z.writestr("content.xml", content_xml if isinstance(content_xml, bytes) else content_xml.encode("utf-8"))
        for member, payload in (extra or {}).items():
            z.writestr(member, payload)
    return buf.getvalue()


def _sample_emlx(*, with_plist: bool = True) -> tuple[bytes, bytes]:
    rfc822 = (
        "From: Northgate Ops <ops@northgate.example.invalid>\r\n"
        "To: Intake Desk <desk@northgate.example.invalid>\r\n"
        "Date: Tue, 14 Apr 2026 09:30:00 +0900\r\n"
        "Message-ID: <emlx-test-1@northgate.example.invalid>\r\n"
        "Subject: =?utf-8?B?7LKt6rWsIOuCtOyaqQ==?= Quarterly Check\r\n"
        "MIME-Version: 1.0\r\n"
        "Content-Type: text/plain; charset=utf-8\r\n"
        "\r\n"
        "Hello team,\r\n"
        "Please verify the April ledger totals (정산 확인).\r\n"
    ).encode("utf-8")
    plist = (
        b'<?xml version="1.0" encoding="UTF-8"?>\n'
        b'<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
        b'"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
        b'<plist version="1.0"><dict><key>flags</key><integer>8590195713</integer></dict></plist>\n'
    )
    raw = f"{len(rfc822)}\n".encode("ascii") + rfc822 + (plist if with_plist else b"")
    return raw, rfc822


def _sample_ods() -> bytes:
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<office:document-content {ODF_NS} office:version="1.2">
  <office:automatic-styles>
    <style:style style:name="taHidden" style:family="table">
      <style:table-properties table:display="false"/>
    </style:style>
  </office:automatic-styles>
  <office:body>
    <office:spreadsheet>
      <table:table table:name="Ledger">
        <table:table-column table:number-columns-repeated="3"/>
        <table:table-column table:visibility="collapse"/>
        <table:table-row>
          <table:table-cell office:value-type="string"><text:p>Item</text:p></table:table-cell>
          <table:table-cell office:value-type="string"><text:p>Qty</text:p></table:table-cell>
          <table:table-cell office:value-type="string"><text:p>Total</text:p></table:table-cell>
          <table:table-cell office:value-type="string"><text:p>HiddenCol</text:p></table:table-cell>
        </table:table-row>
        <table:table-row>
          <table:table-cell office:value-type="string"><text:p>Widget</text:p></table:table-cell>
          <table:table-cell table:number-columns-repeated="2" office:value-type="float" office:value="5"><text:p>5</text:p></table:table-cell>
          <table:table-cell office:value-type="string"><text:p>SecretColVal</text:p></table:table-cell>
        </table:table-row>
        <table:table-row>
          <table:table-cell office:value-type="string"><text:p>Calc</text:p></table:table-cell>
          <table:table-cell office:value-type="float" office:value="10"><text:p>10</text:p></table:table-cell>
          <table:table-cell office:value-type="float" office:value="15" table:formula="of:=SUM([.B2:.B3])"><text:p>15</text:p></table:table-cell>
        </table:table-row>
        <table:table-row table:visibility="collapse">
          <table:table-cell office:value-type="string"><text:p>SecretRow</text:p></table:table-cell>
        </table:table-row>
      </table:table>
      <table:table table:name="Summary">
        <table:table-row table:number-rows-repeated="2">
          <table:table-cell office:value-type="string"><text:p>Repeated Note</text:p></table:table-cell>
        </table:table-row>
      </table:table>
      <table:table table:name="PrivateSheet" table:style-name="taHidden">
        <table:table-row>
          <table:table-cell office:value-type="string"><text:p>HiddenSheetData</text:p></table:table-cell>
        </table:table-row>
      </table:table>
    </office:spreadsheet>
  </office:body>
</office:document-content>"""
    return _build_odf(ODS_MEDIA, xml)


def _sample_odt() -> bytes:
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<office:document-content {ODF_NS} office:version="1.2">
  <office:body>
    <office:text>
      <text:h text:outline-level="1">1. Overview</text:h>
      <text:p>First paragraph with <text:span>inline</text:span><text:s text:c="2"/>text.</text:p>
      <text:h text:outline-level="2">1.1 Korean Summary (계약 검토)</text:h>
      <text:p>검토 결과 모든 항목이 일치합니다.</text:p>
      <table:table table:name="Schedule">
        <table:table-row>
          <table:table-cell><text:p>Milestone</text:p></table:table-cell>
          <table:table-cell><text:p>Date</text:p></table:table-cell>
        </table:table-row>
        <table:table-row>
          <table:table-cell><text:p>Delivery</text:p></table:table-cell>
          <table:table-cell><text:p>2026-05-01</text:p></table:table-cell>
        </table:table-row>
      </table:table>
    </office:text>
  </office:body>
</office:document-content>"""
    return _build_odf(ODT_MEDIA, xml)


# ---------------------------------------------------------------- .emlx


@pytest.mark.django_db
def test_emlx_detect_ingest_and_extract(user, tmp_path):
    raw, inner = _sample_emlx(with_plist=True)
    path = tmp_path / "12345.emlx"
    path.write_bytes(raw)

    assert detect(path, path.name) == (DocumentVersion.Kind.EMAIL, EMLX_MEDIA)
    assert unwrap_emlx(raw) == inner

    # Mail-file import path
    proceeding = Proceeding.objects.get(code="C1")
    out = import_mail_file(
        user=user,
        stream=io.BytesIO(raw),
        filename="12345.emlx",
        request_id=uuid.uuid4().hex,
        options=MailOptions(proceeding=proceeding, synthetic=True),
    )
    msg = EmailMessage.objects.get(correspondence__evidence_item__label=out.label)
    assert msg.parse_status == "parsed"
    assert msg.native_version.kind == DocumentVersion.Kind.EMAIL
    assert msg.native_version.blob.media_type == EMLX_MEDIA
    assert msg.native_version.blob.path.read_bytes() == raw
    assert "Quarterly Check" in msg.correspondence.subject
    assert "청구 내용" in msg.correspondence.subject
    assert msg.raw_header_block.startswith("From: Northgate Ops")
    assert [h[0] for h in msg.headers][:2] == ["From", "To"]
    mail_run = msg.native_version.extraction_runs.filter(status=ExtractionRun.Status.READY).order_by("-generation").first()
    assert mail_run is not None
    mail_text = "\n".join(SourceBlock.objects.filter(run=mail_run).values_list("text", flat=True))
    assert "April ledger totals" in mail_text
    assert "정산 확인" in mail_text
    assert "<plist" not in mail_text
    assert "8590195713" not in mail_text

    # Generic intake + background extraction job path
    raw2, _ = _sample_emlx(with_plist=False)
    version = _ingest(user, raw2, "67890.emlx")
    assert version.kind == DocumentVersion.Kind.EMAIL
    assert version.blob.media_type == EMLX_MEDIA
    run = _process(version)
    assert run.status == ExtractionRun.Status.READY
    text_run = version.extraction_runs.filter(
        profile="email-v1", status=ExtractionRun.Status.READY,
    ).order_by("-generation").first()
    assert text_run is not None
    blocks = "\n".join(SourceBlock.objects.filter(run=text_run).values_list("text", flat=True))
    assert "April ledger totals" in blocks
    assert "정산 확인" in blocks
    assert not blocks.startswith(str(len(inner)))


@pytest.mark.parametrize("bad_payload", [
    b"not-a-number\nFrom: a@example.invalid\n\nHi\n",
    b"500\nFrom: a@example.invalid\n\nToo short\n",
    b"20\nJust plain text data\n",
    b"35\nFrom: a@example.invalid\n\nBody text\nGARBAGE TRAILER NOT PLIST",
])
def test_emlx_rejects_malformed_inputs(tmp_path, bad_payload):
    path = tmp_path / "broken.emlx"
    path.write_bytes(bad_payload)
    with pytest.raises(UnsupportedFile):
        detect(path, path.name)


# ---------------------------------------------------------------- .ods


@pytest.mark.django_db
def test_ods_ingest_and_extract_preserves_formulas_and_excludes_hidden(user, tmp_path):
    raw = _sample_ods()
    path = tmp_path / "ledger.ods"
    path.write_bytes(raw)
    assert detect(path, path.name) == (DocumentVersion.Kind.OTHER, ODS_MEDIA)

    version = _ingest(user, raw, "ledger.ods")
    assert version.kind == DocumentVersion.Kind.OTHER
    assert version.blob.media_type == ODS_MEDIA
    run = _process(version)
    assert run.status == ExtractionRun.Status.READY
    assert run.profile == "ods-v2"

    blocks = list(SourceBlock.objects.filter(run=run).order_by("order"))
    assert all(b.block_type == "sheet_row" for b in blocks)
    assert [(b.block_key, b.text) for b in blocks] == [
        ("s1:r1", "Item\tQty\tTotal\t"),
        ("s1:r2", "Widget\t5\t5\t"),
        ("s1:r3", "Calc\t10\tof:=SUM([.B2:.B3])"),
        ("s2:r1", "Repeated Note"),
        ("s2:r2", "Repeated Note"),
    ]
    formula_block = blocks[2]
    assert formula_block.geometry["sheet"] == 1
    assert formula_block.geometry["row"] == 3
    assert formula_block.geometry["attributes"]["C"] == {
        "type": "f",
        "formula": "of:=SUM([.B2:.B3])",
        "cached": "15",
        "cache_state": "unverified",
    }
    full_text = "\n".join(b.text for b in blocks)
    for hidden_val in ("HiddenCol", "SecretColVal", "SecretRow", "HiddenSheetData"):
        assert hidden_val not in full_text
    assert run.details["hidden_sheets"] == 1
    assert run.details["hidden_rows"] == 1
    assert run.details["hidden_columns"] == 1
    assert run.details["formulas"] == 1


def test_ods_rejects_repeat_bomb_macros_and_xxe(tmp_path):
    # Column repeat bomb on non-empty cell
    col_bomb = _build_odf(
        ODS_MEDIA,
        f'<office:document-content {ODF_NS}><office:body><office:spreadsheet>'
        f'<table:table table:name="Bomb"><table:table-row>'
        f'<table:table-cell table:number-columns-repeated="5000"><text:p>X</text:p></table:table-cell>'
        f'</table:table-row></table:table></office:spreadsheet></office:body></office:document-content>',
    )
    p = tmp_path / "bomb.ods"
    p.write_bytes(col_bomb)
    with pytest.raises(StepFailed, match="row or column limit"):
        vendor_formats.extract(p, hashlib.sha256(col_bomb).hexdigest(), tmp_path, media_type=ODS_MEDIA)

    # Row repeat bomb on non-empty row
    row_bomb = _build_odf(
        ODS_MEDIA,
        f'<office:document-content {ODF_NS}><office:body><office:spreadsheet>'
        f'<table:table table:name="Bomb"><table:table-row table:number-rows-repeated="50000">'
        f'<table:table-cell><text:p>Y</text:p></table:table-cell>'
        f'</table:table-row></table:table></office:spreadsheet></office:body></office:document-content>',
    )
    p.write_bytes(row_bomb)
    with pytest.raises(StepFailed, match="row or column limit"):
        vendor_formats.extract(p, hashlib.sha256(row_bomb).hexdigest(), tmp_path, media_type=ODS_MEDIA)

    # Macro directories rejected
    for macro_path in ("Basic/Standard/Module1.xml", "Scripts/python/run.py"):
        macro_ods = _build_odf(ODS_MEDIA, f'<office:document-content {ODF_NS}/>', extra={macro_path: b"macro"})
        p.write_bytes(macro_ods)
        with pytest.raises(UnsupportedFile, match="macro"):
            detect(p, "macro.ods")

    # XXE / DTD rejected
    xxe_ods = _build_odf(
        ODS_MEDIA,
        f'<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
        f'<office:document-content {ODF_NS}><office:body><office:spreadsheet/></office:body></office:document-content>',
    )
    p.write_bytes(xxe_ods)
    with pytest.raises(UnsupportedFile, match="DTD|entity"):
        detect(p, "xxe.ods")


# ---------------------------------------------------------------- .odt


@pytest.mark.django_db
def test_odt_ingest_and_extract_structure_and_security(user, tmp_path):
    raw = _sample_odt()
    path = tmp_path / "memo.odt"
    path.write_bytes(raw)
    assert detect(path, path.name) == (DocumentVersion.Kind.OTHER, ODT_MEDIA)

    version = _ingest(user, raw, "memo.odt")
    run = _process(version)
    assert run.status == ExtractionRun.Status.READY
    assert run.profile == "odt-v2"

    blocks = list(SourceBlock.objects.filter(run=run).order_by("order"))
    assert [(b.block_type, b.text, b.heading_path) for b in blocks] == [
        ("heading", "1. Overview", []),
        ("paragraph", "First paragraph with inline  text.", ["1. Overview"]),
        ("heading", "1.1 Korean Summary (계약 검토)", ["1. Overview"]),
        ("paragraph", "검토 결과 모든 항목이 일치합니다.", ["1. Overview", "1.1 Korean Summary (계약 검토)"]),
        ("table", "Milestone\tDate\nDelivery\t2026-05-01", ["1. Overview", "1.1 Korean Summary (계약 검토)"]),
    ]

    # Macro rejection on .odt
    macro_odt = _build_odf(ODT_MEDIA, f'<office:document-content {ODF_NS}/>', extra={"Basic/script.xml": b"x"})
    bad = tmp_path / "macro.odt"
    bad.write_bytes(macro_odt)
    with pytest.raises(UnsupportedFile, match="macro"):
        detect(bad, bad.name)


# ---------------------------------------------------------------- .rtf


@pytest.mark.django_db
def test_rtf_ingest_and_extract_unicode_codepages_and_skips(user, tmp_path):
    # CP1252 hex (\'e9 = é), Unicode escapes (\u54620? = 한, negative signed 16-bit \u-20992? = 글),
    # \uc2 fallback skip, skipped destinations, \bin payload with braces, \tab and \line.
    cp1252_rtf = (
        rb"{\rtf1\ansi\ansicpg1252\deff0"
        rb"{\fonttbl{\f0 Arial;}}"
        rb"{\colortbl;\red0\green0\blue0;}"
        rb"{\stylesheet{\s0 Normal;}}"
        rb"{\info{\title Secret Metadata}}"
        rb"{\*\generator FakeWriter 1.0}"
        rb"{\header Header Noise}{\footer Footer Noise}"
        rb"{\pict\pngblip \bin4 {ab}0123456789abcdef}"
        rb"{\object\objemb Hidden Object}"
        rb"Caf\'e9 report\tab Q2\line Second line\par"
        rb"\uc1 Korean: \u54620?\u-20992? and \uc2\u9731?? done!\par}"
    )
    path = tmp_path / "notes.rtf"
    path.write_bytes(cp1252_rtf)
    assert detect(path, path.name) == (DocumentVersion.Kind.OTHER, RTF_MEDIA)

    version = _ingest(user, cp1252_rtf, "notes.rtf")
    run = _process(version)
    assert run.status == ExtractionRun.Status.READY
    assert run.profile == "rtf-v2"

    blocks = list(SourceBlock.objects.filter(run=run).order_by("order"))
    assert [b.block_type for b in blocks] == ["paragraph", "paragraph"]
    assert blocks[0].text == "Café report\tQ2\nSecond line"
    assert blocks[1].text == "Korean: 한글 and \u2603 done!"
    full = "\n".join(b.text for b in blocks)
    for noise in ("Arial", "Secret Metadata", "FakeWriter", "Header Noise", "Footer Noise", "Hidden Object", "012345"):
        assert noise not in full

    # CP949 multi-byte hex escapes for "한글"
    cp949_hex = "".join(f"\\'{byte:02x}" for byte in "한글".encode("cp949")).encode("ascii")
    cp949_rtf = rb"{\rtf1\ansi\ansicpg949 " + cp949_hex + rb" test\par}"
    paragraphs, enc = rtf.parse_paragraphs(cp949_rtf)
    assert enc == "cp949"
    assert paragraphs == ["한글 test"]


def test_rtf_rejects_invalid_header_and_oversized_file(tmp_path, monkeypatch):
    bad = tmp_path / "fake.rtf"
    bad.write_bytes(b"Plain text pretending to be RTF")
    with pytest.raises(UnsupportedFile, match="valid RTF"):
        detect(bad, bad.name)

    big = tmp_path / "big.rtf"
    big.write_bytes(b"{\\rtf1 " + b"A" * 200 + b"}")
    monkeypatch.setattr(detect_mod, "MAX_RTF_BYTES", 100)
    with pytest.raises(UnsupportedFile, match="import limit"):
        detect(big, big.name)


@pytest.mark.django_db
def test_truncated_rtf_does_not_publish_a_partial_reading(user):
    original = rb"{\rtf1\ansi Payment accepted.\par Unless"
    version = _ingest(user, original, "truncated.rtf")
    run = _process(version)
    assert run.status == ExtractionRun.Status.NEEDS_REVIEW
    assert not SourceBlock.objects.filter(run=run).exists()
    assert version.blob.sha256 == hashlib.sha256(original).hexdigest()


# ---------------------------------------------------------------- fail-closed diagnostics


@pytest.mark.parametrize("filename,payload,expected_hint", [
    ("legacy.xls", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64, ".xlsx"),
    ("legacy.doc", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64, ".docx"),
    ("disguised.doc", rb"{\rtf1\ansi disguised}", ".docx"),
    ("archive.pst", b"!BDN" + b"\x00" * 64, ".mbox"),
    ("macmail.olm", _build_odf("application/octet-stream", "<a/>"), ".mbox"),
    ("filing.hwp", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64, ".pdf"),
    ("old.hwp", b"HWP Document File V3.00" + b"\x00" * 32, ".pdf"),
    ("modern.hwpx", _build_odf("application/hwp+zip", "<a/>"), ".pdf"),
    ("draft.pages", _build_odf("application/octet-stream", "<a/>"), ".docx"),
    ("budget.numbers", _build_odf("application/octet-stream", "<a/>"), ".xlsx"),
])
def test_fail_closed_vendor_diagnostics(tmp_path, filename, payload, expected_hint):
    path = tmp_path / filename
    path.write_bytes(payload)
    with pytest.raises(UnsupportedFile) as exc_info:
        detect(path, filename)
    assert expected_hint in str(exc_info.value)
