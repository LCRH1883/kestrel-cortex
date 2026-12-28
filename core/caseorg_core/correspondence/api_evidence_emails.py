"""An inbox of evidence versions. No grant is inherited from a correspondence original."""

from collections import Counter, OrderedDict, defaultdict
from hashlib import sha256
from itertools import groupby
from threading import Lock

from django.db.models import Exists, F, OuterRef
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.decorators import api_view
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import numbering, scope
from caseorg_core.documents.detect import EMLX_MEDIA, UnsupportedFile, unwrap_emlx
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.documents.volumes import VolumeOffline

from .models import EmailMessage, MimePart
from .parsers import eml
from .services import visibility
from .services.ingest import MSG_MEDIA


def _parse(version):
    """Read only the evidence version, including when the original is sealed or revoked."""
    try:
        if version.blob.media_type == MSG_MEDIA:
            from .parsers import msg

            return msg.parse(version.blob.path)
        if version.blob.media_type == EMLX_MEDIA:
            return eml.parse(unwrap_emlx(version.blob.path.read_bytes()))
        return eml.parse(version.blob.path.read_bytes())
    except eml.ParseFailed as exc:
        return eml.Parsed(header_block="", headers=[], parts=[], defects=[], status=exc.status)
    except (OSError, UnsupportedFile, VolumeOffline):
        return eml.Parsed(header_block="", headers=[], parts=[], defects=[], status="failed")


def _body_text(parsed):
    # Preserve runs within a MIME part, separating distinct parts even without trailing newlines.
    sections = (s for s in parsed.sections if s.segment != "header")
    return "\n\n".join("".join(s.text for s in runs) for _, runs in groupby(sections, key=lambda s: s.part_path))


def _attachments(case, message):
    links = list(visibility.child_links(case).filter(
        parent_version_id=message.native_version_id,
    ).select_related("child_item", "child_version"))
    copies = {
        (v.evidence_item.copied_from_id, v.evidence_item.copied_from_version, v.blob_id): v
        for v in scope.all_visible_versions(case).filter(
            evidence_item__area=numbering.EVIDENCE_AREA,
            evidence_item__copied_from_id__in=[link.child_item_id for link in links],
        ).select_related("evidence_item").order_by("number", "pk")
    }
    evidence = {}
    for link in links:
        child = link.child_version
        evidence[link.locator, link.child_item_id] = (
            child if link.child_item.area == numbering.EVIDENCE_AREA else
            copies.get((link.child_item_id, child.number, child.blob_id))
        )
    parts = visibility.linked_parts(case).filter(
        message=message, role__in=[MimePart.Role.ATTACHMENT, MimePart.Role.EMBEDDED_MESSAGE],
    )
    result = []
    for part in parts:
        version = evidence.get((part.path, part.child_item_id))
        result.append({
            "path": part.path, "filename": part.filename, "media_type": part.content_type,
            "label": version.evidence_item.label if version else None,
            "version": version.number if version else None,
        })
    return result


def _versions(case, label=None):
    visible = scope.all_visible_versions(case)
    versions = visible.filter(evidence_item__area=numbering.EVIDENCE_AREA)
    if label is not None:
        versions = versions.filter(evidence_item__label=label)
    # Choose the newest permitted version before checking its type.
    newer = visible.filter(evidence_item_id=OuterRef("evidence_item_id"), number__gt=OuterRef("number"))
    return versions.filter(~Exists(newer), kind=DocumentVersion.Kind.EMAIL).select_related("evidence_item", "blob")


# Only hashed header identifiers for immutable, unindexed files. Always resolve access again
# before consulting the cache. Never cache thread membership, bodies or review decisions.
_header_ids = OrderedDict()
_header_lock = Lock()


def _identifiers(headers):
    return tuple(sha256(ref.encode()).digest() for ref in (
        headers.message_id, headers.in_reply_to, *headers.references,
    ) if ref)


def _thread_refs(version, message, parsed):
    if message:
        return _identifiers(message)
    key = version.blob.sha256
    if parsed is None:
        with _header_lock:
            if key in _header_ids:
                _header_ids.move_to_end(key)
                return _header_ids[key]
        parsed = _parse(version)
    ids = _identifiers(parsed)
    if parsed.status != "failed":
        with _header_lock:
            _header_ids[key] = ids
            if len(_header_ids) > 4096:
                _header_ids.popitem(last=False)
    return ids


def _threads(case, references):
    # Match the correspondence header rules without using global conversation IDs.
    # A hidden or unfiled message must never connect two otherwise unrelated records.
    parents = {key: key for key in references}

    def root(key):
        while key != parents[key]:
            parents[key] = parents[parents[key]]
            key = parents[key]
        return key

    seen = {}
    for key, refs in references.items():
        for ref in refs:
            other = seen.setdefault(ref, key)
            a, b = root(key), root(other)
            if a != b:
                parents[max(a, b)] = min(a, b)
    counts = Counter(root(key) for key in references)
    return {
        key: (sha256(f"{case.pk}:{root(key)}".encode()).hexdigest(), counts[root(key)])
        for key in references
    }


def _matches(terms, row, participants, filenames, version, parsed, headers):
    sent = row["sent_at"]
    fields = [row["label"], row["source_label"] or "", row["title"], row["subject"],
              timezone.localdate(sent).isoformat() if sent else "", row["sent_at_reported"][:10], *filenames,
              headers.message_id, headers.in_reply_to, *headers.references]
    for _, name, address in participants:
        fields.extend([name, address])
    text = " ".join(fields).casefold()
    missing = [term for term in terms if term not in text]
    if not missing:
        return True
    body = _body_text(parsed or _parse(version)).casefold()
    return all(term in body for term in missing)


def _rows(case, label=None, *, query="", include_parsed=False):
    visible = scope.all_visible_versions(case)
    emails = list(_versions(case, label if include_parsed else None))
    if not emails:
        return []

    requested = [v.evidence_item for v in emails if label is None or v.evidence_item.label == label]
    if not requested:
        return []
    flags = scope.flags_for_items(case, requested)
    source_ids = {v.evidence_item.copied_from_id for v in emails if v.evidence_item.copied_from_id}
    sources = {
        (v.evidence_item_id, v.number, v.blob_id): v
        for v in visible.filter(evidence_item_id__in=source_ids, evidence_item__area="correspondence")
        .select_related("evidence_item")
    }
    # Reuse parsed headers only for exact permitted native versions and their own item.
    native_ids = [v.pk for v in emails] + [v.pk for v in sources.values()]
    indexed = EmailMessage.objects.filter(
        native_version_id__in=native_ids, correspondence__evidence_item_id=F("native_version__evidence_item_id"),
    ).only("native_version_id", "message_id", "in_reply_to", "references", "parse_status", "correspondence_id")
    if label is None:
        indexed = indexed.select_related("correspondence").prefetch_related("correspondence__participants")
    messages = {m.native_version_id: m for m in indexed}
    terms = query.casefold().split()
    filenames = defaultdict(dict)
    if messages and (label is None or terms):
        parts = visibility.linked_parts(case).filter(
            message_id__in=[m.pk for m in messages.values()],
            role__in=[MimePart.Role.ATTACHMENT, MimePart.Role.EMBEDDED_MESSAGE],
        )
        for message_id, path, filename in parts.values_list("message_id", "path", "filename"):
            filenames[message_id][path] = filename
    references = {}
    rows = []
    for version in emails:
        item = version.evidence_item
        source = sources.get((item.copied_from_id, item.copied_from_version, version.blob_id))
        native = messages.get(version.pk)
        original = messages.get(source.pk) if source else None
        message = native or original
        # Older evidence copies can already have their own permitted attachment family.
        # An exact MIME path can occur in both families; prefer the original metadata.
        families = [family for family in (native, original) if family is not None]
        names_by_path = {path: name for family in families for path, name in filenames[family.pk].items()}
        requested_row = label is None or item.label == label
        parsed = _parse(version) if requested_row and (label is not None or not message) else None
        references[item.label] = _thread_refs(version, message, parsed)
        if not requested_row:
            continue
        if message:
            corr = message.correspondence
            participants = [(p.role, p.display_name, p.address) for p in corr.participants.all()]
            subject, sent, status = corr.subject, corr.sent_at, message.parse_status
            reported, raw = corr.sent_at_reported, corr.sent_at_raw
        else:
            participants = [(role, name, addr) for role, _, name, addr in parsed.participants]
            subject, sent, status = parsed.subject, parsed.date, parsed.status
            reported, raw = parsed.date_reported, parsed.date_raw
        people = {"from": [], "to": [], "cc": []}
        for role, name, address in participants:
            if role in people:
                people[role].append({"display_name": name, "address": address})
        # A directly filed EML/MSG may never have gone through correspondence intake.
        # Its own embedded filenames are available, but never infer links by filename or hash.
        embedded = []
        if parsed and not message and not item.copied_from_id:
            embedded = [
                {"path": part.path, "filename": part.filename_raw, "media_type": part.content_type,
                 "label": None, "version": None}
                for part in parsed.parts if part.role in {"attachment", "embedded_message"}
            ]
        row = {
            "label": item.label, "title": item.title, "version": version.number,
            # Show the sender's own clock with its offset, as Correspondence does; sent_at only orders rows.
            "subject": subject, "sent_at": sent, "sent_at_reported": reported, "sent_at_raw": raw,
            "from": people["from"], "to": people["to"],
            "attachment_count": len(names_by_path) if families else len(embedded),
            "source_label": source.evidence_item.label if source else None,
            "parse_status": status, "flags": flags.get(item.pk, []),
        }
        if terms:
            names = list(names_by_path.values()) if families else [part["filename"] for part in embedded]
            if not _matches(terms, row, participants, names, version, parsed, message or parsed):
                continue
        if label is not None:
            if include_parsed:
                row["_parsed"] = parsed
            row["cc"] = people["cc"]
            row["body_text"] = _body_text(parsed)
            by_path = {}
            for family in reversed(families):
                for attachment in _attachments(case, family):
                    previous = by_path.get(attachment["path"])
                    # An explicitly selected Evidence copy takes precedence, but a
                    # permitted legacy link remains usable where no copy was selected.
                    if previous is None or (previous["label"] is None and attachment["label"] is not None):
                        by_path[attachment["path"]] = attachment
            row["attachments"] = list(by_path.values()) if families else embedded
            row["attachment_count"] = len(row["attachments"])
            if parsed.status != "parsed":
                row["parse_status"] = parsed.status
        rows.append(row)
    threads = _threads(case, references)
    for row in rows:
        row["thread_id"], row["thread_count"] = threads[row["label"]]
    rows.sort(key=lambda row: (row["sent_at"] is not None, row["sent_at"], row["label"]), reverse=True)
    return rows


@api_view(["GET"])
def evidence_emails(request, code):
    rows = _rows(get_object_or_404(Proceeding, code=code), query=request.query_params.get("q", ""))
    return Response({"count": len(rows), "results": rows})


@api_view(["GET"])
def evidence_email(request, code, label):
    rows = _rows(get_object_or_404(Proceeding, code=code), label)
    if not rows:
        raise Http404("No such evidence email")
    return Response(rows[0])
