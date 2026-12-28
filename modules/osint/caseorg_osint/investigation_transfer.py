"""Owner-only migration between trusted installations. Never execute SQL or unpack arbitrary paths."""
from base64 import b64decode, b64encode
from datetime import date
import json
from pathlib import Path
import re
import shutil
import tarfile
import tempfile

from django.apps import apps
from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection, models, transaction

from caseorg_core.workspaces.models import Matter
from . import models as records
from .backup_archive import _add, restore_original
from .documents import scope
from .reports import preview_token
from .review.policy import open_investigations
from .workspace_lock import reading_vault

# Explicit, dependency-ordered allowlist. Never transfer accounts, global templates, queues or erasures.
ORDER = """
Investigation ResearchEntry EvidenceReference Acquisition SourcePage VisualReading ReadingFingerprint
SourceAnchor SourceAssessment PublicDataset PublicRecordRow Entity EntityMatch EntityAttribute AttributeCitation
Relationship RelationshipCitation TimelineEvent TimelineEventCitation PlaceObservation PlaceCitation
Finding FindingCitation ReportRevision ResearchCitation WorkItem WorkItemCitation Hypothesis HypothesisFinding
HypothesisSource TextRecognition Transcription TranscriptLine TranscriptionJob LineReview SavedSearch
SearchHit FindingReview EvidenceFlag PageWatch
""".split()
TABLES = {name: apps.get_model("osint", name) for name in ORDER}
FORMAT = "osint-investigation-v1.jsonl"


class TransferError(ValueError):
    pass


def _rows(model, inv, user):
    if model is records.Investigation:
        return open_investigations(user).filter(pk=inv.pk)
    if model is records.Acquisition:
        return scope.originals(inv, user)
    if model is records.SourceAnchor:
        return scope.source_anchors(inv, user)
    # Every dependent table has an ownership path through its first foreign key.
    path = []
    parent = model
    while parent is not records.Investigation:
        key = next(f for f in parent._meta.fields if f.is_relation and f.related_model in TABLES.values())
        path.append(key.name)
        parent = key.related_model
    return model.objects.filter(**{"__".join(path): inv})


def _fields(model):
    return [f for f in model._meta.fields if not f.primary_key or f.is_relation]


def _encode(row, user):
    values = {}
    for field in _fields(type(row)):
        value = field.value_from_object(row)
        if field.is_relation and field.related_model is type(user):
            if value != user.pk:
                raise TransferError("This investigation contains another analyst’s records.")
            value = "owner"
        elif isinstance(field, models.BinaryField) and value is not None:
            value = b64encode(value).decode("ascii")
        elif isinstance(value, date):
            value = value.isoformat()
        values[field.attname] = value
    return json.dumps([type(row).__name__, row.pk, values], cls=DjangoJSONEncoder, ensure_ascii=False).encode() + b"\n"


def export_investigation(user, key, out):
    outermost = not connection.in_atomic_block
    with reading_vault(), transaction.atomic(), tempfile.TemporaryFile() as index:
        # A background reading or a simultaneous edit must not split a snapshot across revisions.
        if outermost:
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        inv = open_investigations(user).select_for_update().get(pk=key)
        sources = scope.originals(inv, user).select_for_update(of=("self",)).order_by("pk")
        files = {s.sha256: s for s in sources}
        if len(sources) != records.Acquisition.objects.filter(investigation=inv).count():
            raise TransferError("Restore or resolve inaccessible and trashed originals before transfer.")
        for model in TABLES.values():
            for row in _rows(model, inv, user).order_by("pk").iterator(chunk_size=100):
                index.write(_encode(row, user))
        length = index.tell()
        index.seek(0)
        with tarfile.open(fileobj=out, mode="w|") as archive:
            _add(archive, FORMAT, index, length)
            for digest, source in files.items():
                with scope.verified_stream(source) as stream:
                    _add(archive, digest, stream, source.size)


def _remap_report(values, ids):
    manifest = values["manifest"]
    for source in manifest["sources"]:
        source["anchor_id"] = ids["SourceAnchor"][source["anchor_id"]]
        source["original_id"] = ids["Acquisition"][source["original_id"]]
    for finding in manifest["findings"]:
        finding["id"] = ids["Finding"][finding["id"]]
    values["preview_token"] = preview_token(manifest)


def _insert(name, key, values, ids, user, matter):
    model = TABLES[name]
    if type(key) is not int or key <= 0 or key in ids[name] or (name == "Investigation" and ids[name]):
        raise TransferError("Unexpected or duplicate transfer record.")
    if set(values) != {f.attname for f in _fields(model)}:
        raise TransferError("Transfer requires matching OSINT versions.")
    for field in _fields(model):
        value = values[field.attname]
        if field.is_relation:
            if field.related_model is Matter:
                value = matter.pk
            elif field.related_model is type(user):
                value = user.pk
            elif value is not None:
                value = ids[field.related_model.__name__][value]
        elif isinstance(field, models.BinaryField) and value is not None:
            value = b64decode(value, validate=True)
        elif isinstance(field, models.DateField):
            value = field.to_python(value)
        values[field.attname] = value
    if name == "Acquisition":
        if not re.fullmatch("[0-9a-f]{64}", values["sha256"]) or not values["read_allowed"] or values["trashed_at"]:
            raise TransferError("Invalid or inaccessible original.")
    if name == "Investigation" and values["trashed_at"]:
        raise TransferError("A trashed investigation cannot be imported.")
    if name == "PageWatch":
        values["active"] = False
    if name in ("TranscriptionJob", "TextRecognition") and values["state"] == "running":
        values["state"] = "stopped"
    if name == "SearchHit" and values["transcript_line"] is not None:
        values["transcript_line"] = ids["TranscriptLine"][values["transcript_line"]]
    if name == "SavedSearch":
        for cursor in ("baseline", "checked_through"):
            values[cursor] = max((new for old, new in ids["Acquisition"].items() if old <= values[cursor]), default=0)
    if name == "Finding" and values["archive_change_key"]:
        # Comparison idempotency keys are local to the source installation.
        values["archive_change_key"] = None
    if name == "ReportRevision":
        _remap_report(values, ids)
    row = model(**values)
    # Preserve original timestamps, including the capture and revision history.
    row.save_base(raw=True, force_insert=True)
    ids[name][key] = row.pk
    return row


def _load(archive, user, matter):
    header = archive.next()
    if header is None or not header.isreg() or header.name != FORMAT:
        raise TransferError("Choose a single-investigation transfer.")
    ids = {name: {} for name in ORDER}
    inv = None
    for line in archive.extractfile(header):
        name, key, fields = json.loads(line)
        row = _insert(name, key, fields, ids, user, matter)
        if name == "Investigation":
            inv = row
    if inv is None:
        raise TransferError("No investigation in this file.")
    expected = {s.sha256: s.size for s in scope.originals(inv, user)}
    while (entry := archive.next()) is not None:
        if not entry.isreg() or expected.pop(entry.name, None) != entry.size:
            raise TransferError("Unexpected original in this transfer.")
        restore_original(str(matter.pk), entry.name, entry.size, archive.extractfile(entry))
    if expected:
        raise TransferError("Missing original in this transfer.")
    checked, catalogs = set(), {}
    for anchor in scope.source_anchors(inv, user).values_list("pk", flat=True).iterator(chunk_size=100):
        scope.verify_anchor(anchor, inv, user, verified_originals=checked, archive_catalogs=catalogs)
    return inv


def import_investigation(user, source):
    matter = Matter()
    folder = Path(settings.OSINT_VAULT_DIR) / str(matter.pk)
    folder.mkdir(parents=True, exist_ok=False)
    try:
        with transaction.atomic(), tarfile.open(fileobj=source, mode="r|") as archive:
            matter.save(force_insert=True)
            return _load(archive, user, matter)
    except Exception:
        # Only the new, exclusively created vault can be discarded on rollback.
        if not Matter.objects.filter(pk=matter.pk).exists():
            shutil.rmtree(folder)
        raise
