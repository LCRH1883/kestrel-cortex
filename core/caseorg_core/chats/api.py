"""Chat export API. Every read resolves the export through documents.scope for the proceeding in the URL.

Imports store the original first (documents.intake) and queue the parse; the response carries a
quick preview of the first messages so the import dialog can show what was understood. Settings
changes never edit a parse: they queue a new generation.
"""

from __future__ import annotations

import re
import uuid
from datetime import timedelta

from django.db import transaction
from django.db.models import Count, Max, Min, Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.merge_models import with_merged
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope
from caseorg_core.documents.detect import UnsupportedFile
from caseorg_core.documents.intake import ImportMeta
from caseorg_core.documents.models import Acquisition, DocumentVersion, FamilyLink
from caseorg_core.documents.vault import UploadTooLarge
from caseorg_core.sync.labels import NoLabelBlock
from caseorg_core.extraction.models import ExtractionRun, Rendition

from .models import ChatMessage, ChatParticipant, ChatSource, DateOrder
from .parsers import dates, engine
from .parsers import spec as specs
from .services import case_scope
from .services import dedup, imports, languages, media_links, parse, people, visible
from .services import profiles as user_profiles
from .services.sources import ChatFileError

REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
MAX_FILES = 50
PAGE_MAX = 500
ORIGINAL_MAX_LINES = 400
# Settings that change what a parse produces; others (title, timezone_confirmed) are saved only.
REPARSE_FIELDS = {"timezone", "date_order", "self_name", "profile_key", "member_name"}
SETTINGS_FIELDS = ("timezone", "timezone_confirmed", "date_order", "self_name", "profile_key", "member_name", "title")


# ------------------------------------------------------------------ input


class ChatSettingsForm(serializers.Serializer):
    timezone = serializers.CharField(required=False, allow_blank=True, max_length=64)
    timezone_confirmed = serializers.BooleanField(required=False)
    date_order = serializers.ChoiceField(choices=DateOrder.choices, required=False, allow_blank=True)
    self_name = serializers.CharField(required=False, allow_blank=True, max_length=200)
    profile_key = serializers.CharField(required=False, allow_blank=True, max_length=60)
    member_name = serializers.CharField(required=False, allow_blank=True, max_length=65535)
    title = serializers.CharField(required=False, allow_blank=True, max_length=300)

    def validate_timezone(self, value):
        if value:
            try:
                dates.zone(value)
            except dates.BadTimestamp as exc:
                raise serializers.ValidationError(str(exc)) from exc
        return value

    def validate_profile_key(self, value):
        if value and not user_profiles.exists(value):
            raise serializers.ValidationError("Unknown format profile")
        return value


class SettingsPatch(ChatSettingsForm):
    reread = serializers.BooleanField(required=False, default=False, help_text="Re-read even if nothing changed "
                                      "(e.g. after saving a new version of the format profile in use)")


class PreviewForm(ChatSettingsForm):
    spec = serializers.JSONField(required=False)
    full = serializers.BooleanField(required=False, default=False)


class ChatImportForm(ChatSettingsForm):
    proceeding = serializers.CharField(required=False, allow_blank=True, max_length=50)
    method = serializers.ChoiceField(choices=Acquisition.Method.choices, required=False)
    received_from = serializers.CharField(required=False, allow_blank=True, max_length=200)
    received_on = serializers.DateField(required=False, allow_null=True)
    path = serializers.CharField(required=False, allow_blank=True, max_length=2000)
    request_id = serializers.CharField(required=False, allow_blank=True, max_length=64)


def _meta(data: dict) -> ImportMeta:
    return ImportMeta(title=data.get("title", ""), method=data.get("method") or Acquisition.Method.OTHER,
                      received_from=data.get("received_from", ""), received_on=data.get("received_on"))


def _chat_settings(data: dict) -> imports.ChatSettings:
    return imports.ChatSettings(
        timezone=data.get("timezone") or "UTC", timezone_confirmed=bool(data.get("timezone_confirmed")),
        date_order=data.get("date_order", ""), self_name=data.get("self_name", ""),
        profile_key=data.get("profile_key", ""), title=data.get("title", ""),
    )


def _proceeding_or_none(code: str) -> Proceeding | None:
    code = (code or "").strip()
    return get_object_or_404(Proceeding, code=code) if code else None


def _import_payload(out: imports.ChatImport) -> dict:
    result, source = out.result, out.source
    if source is None:
        # A replayed request id naming another import: no chat, no preview, and the label only
        # when that item is visible where this import was aimed.
        return {"status": "replayed", "label": result.version.evidence_item.label if out.label_visible else None,
                "chat": False, "detail": "This request id was already used for a different import."}
    payload = {
        "status": "replayed" if result.replayed else "imported",
        "label": result.version.evidence_item.label,
        "version": result.version.number,
        "title": source.title,
        "source_id": source.id,
        "duplicate_of": result.duplicate_of,
        "duplicate_elsewhere": result.duplicate_elsewhere,
        "companions_queued": out.companions_queued,
        "skipped": out.skipped,
    }
    try:
        payload["preview"] = parse.preview(source, limit=50)
    except (ChatFileError, parse.NotRecognised, dates.BadTimestamp) as exc:
        payload["preview_error"] = str(exc)
    return payload


# ------------------------------------------------------------------ imports


@api_view(["POST"])
@parser_classes([MultiPartParser])
def import_chat_files(request: Request) -> Response:
    """multipart: files[], request_ids[] (one per file), proceeding ("" = Inbox), method, received_from,
    timezone, timezone_confirmed, date_order, self_name, profile_key."""
    form = ChatImportForm(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    files = request.FILES.getlist("files") or request.FILES.getlist("file")
    if not files:
        return Response({"detail": "Choose at least one file."}, status=400)
    if len(files) > MAX_FILES:
        return Response({"detail": f"Import at most {MAX_FILES} files at a time."}, status=400)
    request_ids = request.data.getlist("request_ids") or request.data.getlist("request_id")
    if request_ids and len(request_ids) != len(files):
        return Response({"detail": "Send one request_id per file."}, status=400)
    if any(not REQUEST_ID_RE.match(r) for r in request_ids):
        return Response({"detail": "request_id must be 8-64 letters, digits, - or _."}, status=400)
    proceeding = _proceeding_or_none(data.get("proceeding", ""))
    results = []
    for i, upload in enumerate(files):
        rid = request_ids[i] if request_ids else uuid.uuid4().hex
        try:
            out = imports.import_stream(user=request.user, stream=upload, filename=upload.name,
                                        proceeding=proceeding, request_id=rid, meta=_meta(data),
                                        chat=_chat_settings(data))
            results.append({"filename": upload.name, "request_id": rid, **_import_payload(out)})
        except (UnsupportedFile, UploadTooLarge, NoLabelBlock) as exc:
            results.append({"filename": upload.name, "request_id": rid, "status": "error", "errors": [str(exc)]})
    return Response({"proceeding": proceeding.code if proceeding else None, "results": results})


@api_view(["POST"])
@parser_classes([JSONParser])
def import_chat_path(request: Request) -> Response:
    """JSON: path (a .txt/.zip file or an export folder inside an import folder) + the import fields."""
    form = ChatImportForm(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    if not data.get("path"):
        return Response({"detail": "Choose a file or folder."}, status=400)
    rid = data.get("request_id") or uuid.uuid4().hex
    if not REQUEST_ID_RE.match(rid):
        return Response({"detail": "request_id must be 8-64 letters, digits, - or _."}, status=400)
    proceeding = _proceeding_or_none(data.get("proceeding", ""))
    try:
        out = imports.import_path(user=request.user, raw_path=data["path"], proceeding=proceeding, request_id=rid,
                                  meta=_meta(data), chat=_chat_settings(data))
    except imports.ImportPathError as exc:
        return Response({"detail": str(exc)}, status=400)
    except (UnsupportedFile, UploadTooLarge) as exc:
        return Response({"detail": str(exc)}, status=400)
    except NoLabelBlock as exc:
        return Response({"detail": str(exc)}, status=409)
    return Response({"proceeding": proceeding.code if proceeding else None, "request_id": rid,
                     **_import_payload(out)})


@api_view(["GET"])
def import_folder(request: Request) -> Response:
    try:
        return Response(imports.list_dir(request.query_params.get("path", "")))
    except imports.ImportPathError as exc:
        return Response({"detail": str(exc)}, status=400)


# ------------------------------------------------------------------ scoped reads


_visible_chat_versions = visible.chat_versions


def _source_for_version(version: DocumentVersion | None) -> ChatSource:
    source = ChatSource.objects.select_related("version__blob", "version__evidence_item", "current_run").filter(
        version=version).first() if version else None
    if source is None:
        raise Http404("No such chat in this proceeding")
    return source


def latest_source(proceeding: Proceeding, label: str) -> ChatSource:
    """The newest chat version of ``label`` visible in ``proceeding``; 404 when none (same answer either way)."""
    item = scope.item_or_404(proceeding, label)
    version = (scope.visible_versions(proceeding, item).filter(kind=DocumentVersion.Kind.CHAT)
               .order_by("-number").first())
    return _source_for_version(version)


def _positive_id(raw: str, what: str) -> int:
    """Reject invalid pinned readings instead of silently switching the request to the current one."""
    if len(raw) > 18 or not raw.isascii() or not raw.isdecimal() or int(raw) < 1:
        raise Http404(f"No such {what}")
    return int(raw)


def _source(code: str, label: str, request: Request) -> tuple[Proceeding, ChatSource]:
    proceeding = get_object_or_404(Proceeding, code=code)
    v = request.query_params.get("v")
    if v:
        return proceeding, _source_for_version(scope.version_or_404(proceeding, label, _positive_id(v, "version")))
    return proceeding, latest_source(proceeding, label)


def _run(source: ChatSource, request: Request) -> ExtractionRun | None:
    gen = request.query_params.get("gen")
    if gen:
        run = source.version.extraction_runs.filter(
            generation=_positive_id(gen, "parse"), status__in=(ExtractionRun.Status.READY, ExtractionRun.Status.NEEDS_REVIEW),
        ).first()
        if run is None:
            raise Http404("No such parse")
        return run
    return source.current_run


def _summary(source: ChatSource) -> dict:
    version = source.version
    return {
        "label": version.evidence_item.label, "version": version.number, "title": source.title,
        "platform": source.platform, "platform_label": source.get_platform_display(), "status": source.status,
        "status_label": source.get_status_display(), "message_count": source.message_count,
        "coverage_start": source.coverage_start, "coverage_end": source.coverage_end,
        "timezone": source.timezone, "timezone_confirmed": source.timezone_confirmed,
        "offset_seconds": source.clock_offset_seconds, "warnings": len(source.warnings or []),
    }


@api_view(["GET"])
def chat_list(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    sources = (ChatSource.objects.filter(version__in=_visible_chat_versions(proceeding))
               .select_related("version__evidence_item").order_by("coverage_start", "id"))
    return Response({"sources": [_summary(s) for s in sources]})


def _detail(proceeding: Proceeding, source: ChatSource, run: ExtractionRun | None) -> dict:
    version = source.version
    blob = version.blob
    runs = list(version.extraction_runs.order_by("-generation").values("id", "generation", "status", "error",
                                                                        "finished_at"))
    participants = []
    if run is not None:
        participants = [
            {"id": p.id, "name": p.name, "phone": p.phone, "handle": p.handle, "is_self": p.is_self,
             "message_count": p.message_count, "first_at": p.first_at, "last_at": p.last_at}
            for p in ChatParticipant.objects.filter(run=run)
        ]
    working = Rendition.objects.filter(produced_by=run, kind=Rendition.Kind.CHAT_JSONL).select_related("blob").first() \
        if run else None
    settings_used = getattr(run, "chat_settings", None) if run else None
    summary = _summary(source)
    historical = run is not None and run.id != source.current_run_id
    if historical:
        summary.update(ChatMessage.objects.filter(run=run).aggregate(
            message_count=Count("id"), coverage_start=Min("sent_at"), coverage_end=Max("sent_at")))
    return {
        **summary,
        "item_title": version.evidence_item.title,
        "profile_key": source.profile_key, "date_order": source.date_order, "self_name": source.self_name,
        "member_name": source.member_name, "warnings": source.warnings, "stats": source.stats,
        "flags": scope.flags_for(proceeding, version.evidence_item),
        "original": {"name": version.original_name, "sha256": blob.sha256, "size": blob.size,
                     "media_type": blob.media_type},
        "working_copy": {"sha256": working.blob.sha256, "size": working.blob.size} if working else None,
        "parse": None if run is None else {
            "id": run.id, "generation": run.generation, "status": run.status, "error": run.error,
            "finished_at": run.finished_at, "current": not historical,
            "stats": {k: v for k, v in (run.details or {}).items() if k in ("lines", "unrecognised")},
            "settings": None if settings_used is None else {
                "parser_version": settings_used.parser_version, "profile_key": settings_used.profile_key,
                "timezone": settings_used.reading_timezone, "date_order": settings_used.date_order,
                "self_name": settings_used.self_name, "member_name": settings_used.member_name,
                "encoding": settings_used.encoding, "spec_sha256": settings_used.spec_sha256,
                "profile_version": settings_used.profile_version.number if settings_used.profile_version_id else None,
            },
        },
        "parses": runs,
        "pending": any(r["status"] in (ExtractionRun.Status.PENDING, ExtractionRun.Status.RUNNING) for r in runs),
        "participants": participants,
        "also_in": dedup.also_in(proceeding, source, run),
        "attachments_linked": FamilyLink.objects.filter(
            parent_version=version, child_version__in=scope.all_visible_versions(proceeding)).count(),
        "profiles": user_profiles.catalog(),
    }


@api_view(["GET"])
def chat_detail(request: Request, code: str, label: str) -> Response:
    proceeding, source = _source(code, label, request)
    return Response(_detail(proceeding, source, _run(source, request)))


def _message(m: ChatMessage, names: people.Names | None = None, langs: dict | None = None) -> dict:
    return {
        "languages": (langs or {}).get(m.seq, []),
        "seq": m.seq, "block_id": m.block_id, "sent_at": m.sent_at, "sent_local": m.sent_local or None,
        "sent_raw": m.sent_raw, "precision": m.precision, "tz_status": m.tz_status, "sender": m.sender,
        "name": people.shown(names or {}, m.sender, m.phone),
        "phone": m.phone, "direction": m.direction, "kind": m.kind, "body": m.body_text, "edited": m.edited,
        "media": m.media_refs, "lines": [m.line_start, m.line_end], "bytes": [m.byte_start, m.byte_end],
        "raw_sha256": m.raw_sha256, "reply_to_seq": m.reply_to_seq,
        "media_note": media_links.note_for(m.kind, m.body_text),
    }


def _int(value, default=None):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


@api_view(["GET"])
def chat_messages(request: Request, code: str, label: str) -> Response:
    """Keyset pages by seq: ?after=<seq> | ?before=<seq> | ?around=<seq>, &limit, &q, &sender, &kind, &language
    (a code such as ko, ``mul`` for mixed, ``unknown``: what the language detector said, services/languages)."""
    proceeding, source = _source(code, label, request)
    run = _run(source, request)
    if run is None:
        return Response({"messages": [], "total": 0, "has_before": False, "has_after": False, "generation": None})
    qp = request.query_params
    limit = max(1, min(_int(qp.get("limit"), 200), PAGE_MAX))
    qs = ChatMessage.objects.filter(run=run)
    # Case scope (services/case_scope): out-of-scope messages are shown marked, and never found by a search.
    narrowed = case_scope.for_case(proceeding)
    offset = timedelta(seconds=source.clock_offset_seconds)
    if qp.get("q"):
        q = qp["q"].strip()
        qs = qs.filter(Q(body_text__icontains=q) | Q(sender__icontains=q))
        if narrowed:
            qs = qs.exclude(narrowed.out_q(offset=offset))
    if qp.get("sender"):
        qs = qs.filter(sender=qp["sender"])
    if qp.get("person"):
        # A sender belongs to one parse. A case person can cover several sender identities.
        keys = qp["person"].split(",")
        if any(not re.fullmatch(r"[ps][1-9][0-9]{0,17}", key) for key in keys):
            return Response({"detail": "Choose people or senders from this chat."}, status=400)
        ids = {int(key[1:]) for key in keys if key.startswith("s")}
        parties = {int(key[1:]) for key in keys if key.startswith("p")}
        if parties:
            parties = with_merged(parties)
            links = people.parties_for([source.id], visible.source_ids(proceeding), proceeding)[source.id]
            ids.update(p.id for p in ChatParticipant.objects.filter(run=run)
                       if links.get((p.name, p.phone), {}).get("party") in parties)
        qs = qs.filter(participant_id__in=ids)
    if qp.get("kind"):
        qs = qs.filter(kind__in=qp["kind"].split(","))
    if qp.get("language"):
        language = languages.filter_code(qp["language"])
        if language is None:
            return Response({"detail": "Give the language as a code such as en or ko, mul or unknown."}, status=400)
        qs = qs.filter(seq__in=languages.seqs_in(run.id, language))
    total = qs.count()
    after, before, around = _int(qp.get("after")), _int(qp.get("before")), _int(qp.get("around"))
    if around is not None:
        half = limit // 2
        older = list(qs.filter(seq__lt=around).order_by("-seq")[:half])[::-1]
        newer = list(qs.filter(seq__gte=around).order_by("seq")[: limit - len(older)])
        rows = older + newer
    elif before is not None:
        rows = list(qs.filter(seq__lt=before).order_by("-seq")[:limit])[::-1]
    else:
        rows = list(qs.filter(seq__gt=after or 0).order_by("seq")[:limit])
    first = rows[0].seq if rows else None
    last = rows[-1].seq if rows else None
    names = people.names_for([source.id], visible.source_ids(proceeding), proceeding=proceeding)[source.id]
    return Response({
        "generation": run.generation, "total": total,
        "has_before": bool(rows) and qs.filter(seq__lt=first).exists(),
        "has_after": bool(rows) and qs.filter(seq__gt=last).exists(),
        "messages": [{**_message(m, names, languages.by_seq(run.id, [m.seq for m in rows])),
                      **({"scope": {"key": f.key, "status": f.status, "name": f.scope.name if f.scope else ""}}
                         if narrowed and m.sent_at and (f := narrowed.fold_at(m.sent_at + offset)) else {})}
                     for m in rows],
    })


@api_view(["GET"])
def chat_original(request: Request, code: str, label: str) -> Response:
    """Lines of the original chat file exactly as stored (?from=&to=, 1-based inclusive)."""
    _, source = _source(code, label, request)
    start = max(1, _int(request.query_params.get("from"), 1))
    end = _int(request.query_params.get("to"), start + 49)
    end = max(start, min(end, start + ORIGINAL_MAX_LINES - 1))
    try:
        run = _run(source, request)
        reading = getattr(run, "chat_settings", None)
        if run and not reading:
            raise ChatFileError("Original lines are unavailable because this reading has no saved settings.")
        chat = parse.load(source, reading)
    except ChatFileError as exc:
        return Response({"detail": str(exc)}, status=400)
    lines, facts = engine.split_lines(chat.data)
    return Response({
        "original_sha256": source.version.blob.sha256, "member_name": chat.member_name,
        "member_sha256": chat.member_sha256, "encoding": facts.get("encoding"), "line_count": len(lines),
        "lines": [{"no": ln.no, "text": ln.text, "bytes": [ln.start, ln.end]} for ln in lines[start - 1:end]],
    })


@api_view(["PATCH"])
@parser_classes([JSONParser])
def chat_settings(request: Request, code: str, label: str) -> Response:
    proceeding, source = _source(code, label, request)
    form = SettingsPatch(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    with transaction.atomic():
        # Lock and re-read: a parse may have published (current_run, status, stats) since _source().
        source = ChatSource.objects.select_for_update().get(id=source.id)
        changed: set[str] = set()
        for field in SETTINGS_FIELDS:
            if field in data and getattr(source, field) != data[field]:
                setattr(source, field, data[field])
                changed.add(field)
        if "timezone_confirmed" in changed and not (REPARSE_FIELDS & changed):
            # Confirming the timezone changes no parsed value; only the reminder goes (or comes back).
            warnings = [w for w in source.warnings or [] if w.get("code") != "tz_unconfirmed"]
            if not source.timezone_confirmed and source.current_run_id:
                warnings.append(parse.tz_unconfirmed_warning(source.timezone))
            source.warnings = warnings
            changed.add("warnings")
        if changed:
            source.save(update_fields=[*sorted(changed), "updated_at"])
        if REPARSE_FIELDS & changed or data["reread"]:
            imports.reparse(source)
    source.refresh_from_db()
    return Response(_detail(proceeding, source, source.current_run))


@api_view(["POST"])
@parser_classes([JSONParser])
def chat_preview(request: Request, code: str, label: str) -> Response:
    """Settings as for PATCH settings; ``spec`` previews rules being edited; ``full`` reads a small file whole."""
    _, source = _source(code, label, request)
    form = PreviewForm(data=request.data)
    form.is_valid(raise_exception=True)
    data = dict(form.validated_data)
    spec, full = data.pop("spec", None), data.pop("full", False)
    try:
        return Response(parse.preview(source, data, spec=spec, full=full))
    except specs.SpecError as exc:
        return Response({"detail": "Some rules need fixing.", "errors": exc.errors}, status=400)
    except (ChatFileError, parse.NotRecognised, dates.BadTimestamp, KeyError) as exc:
        return Response({"detail": str(exc).strip("'\"")}, status=400)
