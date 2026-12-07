"""Mail file intake: store the original first, then parse from the vault bytes.

    import_mail_file()   one uploaded .eml / .mbox / .msg (any other file is stored as ordinary evidence)
    process_email()      parse a stored email version into Correspondence rows, children and text
    process_mailbox()    split a stored MBOX archive into archive-derived messages

Everything is idempotent: the parent request_id replays the original
acquisition, and every child request_id is derived from its parent
acquisition plus locator. A second, independent acquisition of the same
message gets its own child acquisitions (with its own grants) but reuses the
existing family links.
"""

import logging
import os
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from django.db import transaction
from django.utils import timezone

from caseorg_core.cases.models import Party, Proceeding
from caseorg_core.documents import vault
from caseorg_core.documents.intake import ImportMeta, import_file
from caseorg_core.documents.models import Acquisition, DocumentVersion, EvidenceItem, FamilyLink
from caseorg_core.extraction.models import ExtractionRun, SourceBlock
from caseorg_core.extraction.pdf import normalize_for_search

from ..models import Correspondence, CorrespondenceParticipant, EmailMessage, MimePart, SourceMessageOccurrence
from ..parsers import eml, mbox
from . import family, pdf_render, threading

log = logging.getLogger(__name__)

Kind = DocumentVersion.Kind
CHILD_ROLES = {
    "attachment": FamilyLink.Role.ATTACHMENT,
    "inline": FamilyLink.Role.INLINE,
    "embedded_message": FamilyLink.Role.EMBEDDED_MESSAGE,
}
TEXT_PROFILE = "email-v1"
MSG_MEDIA = "application/vnd.ms-outlook"


@dataclass
class MailOptions:
    proceeding: Proceeding | None = None
    received_from: str = ""
    custodian: str = ""
    method: str = Acquisition.Method.OTHER
    batch_request_id: str = ""
    synthetic: bool = False


@dataclass
class MailOutcome:
    filename: str
    request_id: str
    label: str = ""
    kind: str = ""
    replayed: bool = False
    parse_status: str = ""
    parse_message: str = ""
    messages: list[str] = field(default_factory=list)  # labels of archive-derived messages
    children: list[str] = field(default_factory=list)  # labels of attachments / attached messages
    errors: list[str] = field(default_factory=list)


def import_mail_file(*, user, stream, filename: str, request_id: str, options: MailOptions,
                     attach_to: EvidenceItem | None = None) -> MailOutcome:
    result = import_file(
        user=user, stream=stream, filename=filename, proceeding=options.proceeding, request_id=request_id,
        meta=ImportMeta(method=options.method, received_from=options.received_from),
        attach_to=attach_to, synthetic=options.synthetic,
    )
    item = result.acquisition.evidence_item
    out = MailOutcome(filename=filename, request_id=request_id, label=item.label, kind=result.version.kind,
                      replayed=result.replayed)
    if result.version.kind == Kind.EMAIL:
        msg = process_email(user=user, acquisition=result.acquisition, version=result.version, options=options,
                            outcome=out)
        out.parse_status, out.parse_message = msg.parse_status, msg.parse_message
    elif result.version.kind == Kind.MAILBOX:
        process_mailbox(user=user, acquisition=result.acquisition, version=result.version, options=options,
                        outcome=out)
    else:
        out.parse_message = "Not an email file; stored as ordinary evidence."
    return out


# ---------------------------------------------------------------- email


def process_email(*, user, acquisition: Acquisition, version: DocumentVersion, options: MailOptions,
                  outcome: MailOutcome | None = None, depth: int = 0, occurrence: dict | None = None,
                  budget: list[int] | None = None) -> EmailMessage:
    """Parse (once) and make sure this acquisition's children exist. Safe to call again."""
    budget = budget if budget is not None else [0]
    occurrence = occurrence or {"native": True, "derivation": SourceMessageOccurrence.Derivation.NATIVE}
    try:
        with transaction.atomic():
            item = EvidenceItem.objects.select_for_update().get(pk=version.evidence_item_id)
            SourceMessageOccurrence.objects.get_or_create(
                acquisition=acquisition,
                defaults={**occurrence, "retrieval_method": "file_import",
                          "batch_request_id": options.batch_request_id[:64]},
            )
            msg = EmailMessage.objects.filter(correspondence__evidence_item=item).select_related(
                "correspondence").first()
            data = None
            parsed = None
            if msg is None:
                data = version.blob.path.read_bytes()
                msg, parsed = _parse_and_store(item, version, data, options)
            if msg.parse_status in {EmailMessage.ParseStatus.PARSED, EmailMessage.ParseStatus.PARTIAL}:
                if parsed is None:
                    parsed = parse_stored(msg)
                _ensure_children(user=user, acquisition=acquisition, msg=msg, parsed=parsed, options=options,
                                 outcome=outcome, depth=depth, budget=budget)
            return msg
    except Exception as exc:  # noqa: BLE001 - original stays stored; record the failure visibly
        log.exception("Email processing failed for version %s", version.pk)
        if outcome is not None:
            outcome.errors.append(f"{version.evidence_item.label}: processing failed ({type(exc).__name__})")
        with transaction.atomic():
            item = version.evidence_item
            existing = EmailMessage.objects.filter(correspondence__evidence_item=item).first()
            if existing:
                return existing
            return _stub(item, version, EmailMessage.ParseStatus.FAILED,
                         f"Processing stopped ({type(exc).__name__}); the original is stored. Retry the import.",
                         options)


def _parse_and_store(item, version, data: bytes, options: MailOptions) -> tuple[EmailMessage, eml.Parsed | None]:
    if version.blob.media_type == MSG_MEDIA:
        from ..parsers import msg as msg_parser

        try:
            parsed = msg_parser.parse(version.blob.path)
        except eml.ParseFailed as exc:
            return _stub(item, version, exc.status, exc.message, options), None
    else:
        try:
            parsed = eml.parse(data)
        except eml.ParseFailed as exc:
            return _stub(item, version, exc.status, exc.message, options), None

    corr = Correspondence.objects.create(
        evidence_item=item,
        type=Correspondence.Type.EMAIL,
        subject=parsed.subject,
        sent_at=parsed.date,
        sent_at_reported=parsed.date_reported,
        sent_at_raw=parsed.date_raw,
        date_precision=parsed.date_precision,
        tz_offset_minutes=parsed.tz_offset_minutes,
        received_at=parsed.received_at,
        custodian=options.custodian[:200],
        direction=_direction(parsed, options.custodian),
    )
    msg = EmailMessage.objects.create(
        correspondence=corr,
        native_version=version,
        message_id_raw=parsed.message_id_raw,
        message_id=parsed.message_id,
        in_reply_to=parsed.in_reply_to,
        references=parsed.references,
        raw_header_block=parsed.header_block,
        headers=parsed.headers,
        defects=parsed.defects,
        parser_version=getattr(parsed, "parser_version", "") or eml.PARSER_VERSION,
        parse_status=parsed.status,
        parse_message=parsed.status_message[:300],
    )
    _store_participants(corr, parsed)
    rows: dict[str, MimePart] = {}
    for part in parsed.parts:
        rows[part.path] = MimePart.objects.create(
            message=msg,
            parent=rows.get(part.parent_path) if part.parent_path else None,
            path=part.path,
            order=part.order,
            content_type=part.content_type[:200],
            content_type_detected=_sniff(part),
            disposition=part.disposition,
            filename_raw=part.filename_raw,
            filename=family.sanitize_filename(part.filename_raw, part.content_type, part.path)
            if part.role in CHILD_ROLES else "",
            content_id=part.content_id,
            charset=part.charset,
            transfer_encoding=part.transfer_encoding,
            size=part.size,
            sha256=part.sha256,
            role=part.role,
            note=part.note[:300],
        )
    if parsed.status != EmailMessage.ParseStatus.BLOCKED:
        _store_text(version, parsed, custodian=options.custodian[:200])
    stem = version.original_name.rsplit("/", 1)[-1].rsplit(".", 1)[0].replace("_", " ").strip()
    if parsed.subject and item.title in {"", stem, version.original_name}:
        EvidenceItem.objects.filter(pk=item.pk).update(title=f"Email: {parsed.subject}"[:300])
    threading.link_message(msg)
    return msg, parsed


def _stub(item, version, status: str, message: str, options: MailOptions) -> EmailMessage:
    corr, _ = Correspondence.objects.get_or_create(
        evidence_item=item, defaults={"subject": "", "custodian": options.custodian[:200]}
    )
    msg = EmailMessage.objects.create(
        correspondence=corr, native_version=version, parser_version=eml.PARSER_VERSION,
        parse_status=status, parse_message=message[:300], raw_header_block="",
    )
    return msg


def _store_participants(corr: Correspondence, parsed) -> None:
    parties = {p.name.casefold(): p for p in Party.objects.all()}
    CorrespondenceParticipant.objects.bulk_create(
        CorrespondenceParticipant(
            correspondence=corr, role=role, position=pos, display_name=name, address=address,
            party=parties.get(name.casefold()) if name else None,
        )
        for role, pos, name, address in parsed.participants
    )


def _direction(parsed, custodian: str) -> str:
    who = (custodian or "").casefold()
    if "@" not in who:
        return ""
    senders = {a.casefold() for r, _, _, a in parsed.participants if r in {"from", "sender"}}
    recipients = {a.casefold() for r, _, _, a in parsed.participants if r in {"to", "cc", "bcc"}}
    sent = any(a and a in who for a in senders)
    got = any(a and a in who for a in recipients)
    if sent and got:
        return Correspondence.Direction.INTERNAL
    if sent:
        return Correspondence.Direction.OUTGOING
    if got:
        return Correspondence.Direction.INCOMING
    return ""


def _sniff(part) -> str:
    if not part.payload:
        return ""
    try:
        import magic

        return magic.from_buffer(part.payload[:8192], mime=True)[:200]
    except Exception:  # noqa: BLE001
        return ""


def _store_text(version: DocumentVersion, parsed, *, custodian: str = "") -> ExtractionRun:
    """Publish fixed PDF page blocks + header/body/quote/signature sections as one READY generation."""
    from django.db.models import Max

    now = timezone.now()
    last = version.extraction_runs.aggregate(m=Max("generation"))["m"] or 0
    run = ExtractionRun.objects.create(
        version=version, generation=last + 1, profile=TEXT_PROFILE, status=ExtractionRun.Status.READY,
        tool_versions={"parser": getattr(parsed, "parser_version", "") or eml.PARSER_VERSION},
        started_at=now, finished_at=now, languages="",
    )
    pages = []
    try:
        _, pages = pdf_render.build_email_pdf(run, version, parsed, custodian=custodian)
    except Exception:  # noqa: BLE001 - text sections stay searchable even if PDF rendering fails
        log.exception("Fixed PDF rendering failed for email version %s", version.pk)

    page_blocks = [
        SourceBlock(
            run=run,
            order=p.page,
            page=p.page,
            block_type="page",
            origin=p.origin,
            text=p.text,
            search_text="",  # display & anchors only; search reads the semantic sections below
            words=p.words,
            page_width=p.width,
            page_height=p.height,
            rotation=p.rotation,
            geometry={**p.geometry, "segment": "page"},
        )
        for p in pages
    ]
    page_norms = [(p.page, normalize_for_search(p.text)) for p in pages]
    offset = len(page_blocks)
    section_blocks = [
        SourceBlock(
            run=run,
            order=offset + i,
            page=None,
            block_type=s.segment[:20],
            page_hint=pdf_render._page_hint_for(s.text, page_norms) if page_norms else None,
            origin=SourceBlock.Origin.EMBEDDED,
            text=s.text,
            search_text=normalize_for_search(s.text),
            geometry={"segment": s.segment, "part": s.part_path, "start": s.start, "end": s.end,
                      "offsets": "code points into the decoded part text, CRLF normalized to LF"},
        )
        for i, s in enumerate(parsed.sections, start=1)
    ]
    SourceBlock.objects.bulk_create(page_blocks + section_blocks)
    return run


def _ensure_children(*, user, acquisition, msg: EmailMessage, parsed, options, outcome, depth, budget) -> None:
    version = msg.native_version
    item = version.evidence_item
    rows = {p.path: p for p in msg.parts.all()}
    for part in parsed.parts:
        if part.role not in CHILD_ROLES or part.payload is None:
            continue
        budget[0] += 1
        if budget[0] > eml.MAX_PARTS * 4:
            if outcome is not None:
                outcome.errors.append(f"{item.label}: too many attachments in this import; the rest were skipped")
            break
        row = rows.get(part.path)
        filename = row.filename if row else family.sanitize_filename(part.filename_raw, part.content_type, part.path)
        attach_to = family.existing_child(version, part.path)
        embedded = part.role == "embedded_message"
        result = family.import_child(
            user=user, data=part.payload, filename=filename, parent_acquisition=acquisition,
            proceeding=options.proceeding,
            request_id=family.derive_request_id("mp", acquisition.id, part.path),
            attach_to=attach_to, synthetic=item.is_synthetic,
            fallback_kind=Kind.EMAIL if embedded else Kind.OTHER,
        )
        family.link_child(parent_version=version, result=result, role=CHILD_ROLES[part.role], locator=part.path,
                          filename=filename)
        child_item = result.acquisition.evidence_item
        if row and row.child_item_id is None:
            row.child_item = child_item
            row.save(update_fields=["child_item"])
        if outcome is not None and child_item.label not in outcome.children:
            outcome.children.append(child_item.label)
        if embedded and result.version.kind == Kind.EMAIL:
            if depth + 1 > eml.MAX_DEPTH:
                if row:
                    MimePart.objects.filter(pk=row.pk).update(
                        note=f"Attached message stored; not parsed (more than {eml.MAX_DEPTH} levels deep)")
                continue
            process_email(
                user=user, acquisition=result.acquisition, version=result.version, options=options,
                outcome=outcome, depth=depth + 1, budget=budget,
                occurrence={
                    "native": False,
                    "archive_acquisition": acquisition,
                    "archive_locator": f"mime:{part.path}",
                    "derivation": SourceMessageOccurrence.Derivation.ARCHIVE_MEMBER if part.exact
                    else SourceMessageOccurrence.Derivation.RECONSTRUCTED,
                    "parser_warnings": [part.note] if part.note else [],
                },
            )


def parse_stored(msg: EmailMessage):
    """Re-parse a stored native version (for rendering and part bytes). Never writes anything."""
    version = msg.native_version
    if version.blob.media_type == MSG_MEDIA:
        from ..parsers import msg as msg_parser

        return msg_parser.parse(version.blob.path)
    return eml.parse(version.blob.path.read_bytes())


# ---------------------------------------------------------------- mbox


def process_mailbox(*, user, acquisition: Acquisition, version: DocumentVersion, options: MailOptions,
                    outcome: MailOutcome) -> None:
    """Each message becomes its own archive-derived item; the archive stays the parent acquisition."""
    stage = Path(tempfile.mkdtemp(prefix="mbox-", dir=vault.tmp_dir()))
    try:
        copy = stage / "archive.mbox"
        shutil.copyfile(version.blob.path, copy)
        os.chmod(copy, 0o444)
        stem = version.original_name.rsplit(".", 1)[0][:120] or "mailbox"
        for entry in mbox.iterate(copy):
            if entry.error:
                outcome.errors.append(entry.error)
                continue
            locator = f"mbox:{entry.index}"
            filename = f"{stem} #{entry.index + 1}.eml"
            try:
                result = family.import_child(
                    user=user, data=entry.data, filename=filename, parent_acquisition=acquisition,
                    proceeding=options.proceeding,
                    request_id=family.derive_request_id("mb", acquisition.id, locator),
                    attach_to=family.existing_child(version, locator), synthetic=version.evidence_item.is_synthetic,
                    fallback_kind=Kind.EMAIL,
                )
                family.link_child(parent_version=version, result=result, role=FamilyLink.Role.ARCHIVE_MEMBER,
                                  locator=locator, filename=filename)
                outcome.messages.append(result.acquisition.evidence_item.label)
                process_email(
                    user=user, acquisition=result.acquisition, version=result.version, options=options,
                    outcome=outcome,
                    occurrence={
                        "native": False,
                        "archive_acquisition": acquisition,
                        "archive_locator": f"mbox:index={entry.index};offset={entry.offset}",
                        "derivation": SourceMessageOccurrence.Derivation.ARCHIVE_MEMBER,
                        "parser_warnings": [f"From_ line: {entry.from_line[:150]}"] if entry.from_line else [],
                    },
                )
            except Exception as exc:  # noqa: BLE001 - one bad member never stops the archive
                log.exception("MBOX member %s failed", entry.index)
                outcome.errors.append(f"Message {entry.index + 1}: not imported ({type(exc).__name__})")
        n = len(outcome.messages)
        outcome.parse_status = "partial" if outcome.errors else "parsed"
        outcome.parse_message = f"{n} message(s) extracted from the archive" + (
            f"; {len(outcome.errors)} problem(s)" if outcome.errors else "")
    finally:
        shutil.rmtree(stage, ignore_errors=True)
