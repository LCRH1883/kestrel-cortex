"""Side-by-side timeline API: merged pages, density, search, saved views and clock corrections.

Every column resolves through documents.scope for the proceeding in the URL, exactly like a single
chat. One chat that is unknown or not visible here makes the whole request 404 without saying which.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.exceptions import APIException
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope

from .api import _int, _source, _visible_chat_versions, latest_source
from .models import ChatSource, ChatTimelineView, ClockCorrection, TranslationLayer
from .parsers import dates
from .services import case_scope, dedup, people, transcript_search, visible
from .services import timeline as tl
from .services import private_timeline as pt
from .services import timeline_transcripts
from .services import timeline_translations as tt

MAX_COLUMNS = 8
LIMIT_DEFAULT, LIMIT_MAX = 300, 1000
SEARCH_DEFAULT, SEARCH_MAX = 100, 200
MAX_OFFSET = 7 * 24 * 3600
NOT_HERE = "One or more chats are not in this proceeding"


class BadRequest(APIException):
    status_code = 400
    default_code = "bad_request"


# ------------------------------------------------------------------ columns


def _labels(raw: str) -> list[str]:
    labels = [s.strip() for s in (raw or "").split(",") if s.strip()]
    if not labels:
        raise BadRequest("Choose at least one chat (sources).")
    if len(labels) > MAX_COLUMNS:
        raise BadRequest(f"Show at most {MAX_COLUMNS} chats side by side.")
    if len(set(labels)) != len(labels):
        raise BadRequest("Each chat can appear only once.")
    return labels


def _columns(proceeding: Proceeding, labels: list[str], user=None, reveal=frozenset(), scope=None,
             opened=frozenset()) -> list[tl.Column]:
    """Filed chats by evidence label; private imports (review:<id>) only for their owner. ``reveal``: ids of the
    private imports' Confidential / Ignored sections shown message by message instead of folded. ``scope``: the case
    scope; ``opened``: keys of its out-of-scope folds shown message by message."""
    columns = []
    for i, label in enumerate(labels):
        try:
            if pt.is_private(label):
                columns.append(pt.column(proceeding, user, i, label, reveal, scope, opened))
            else:
                columns.append(tl.Column(i, latest_source(proceeding, label), scope, opened))
        except Http404:
            raise Http404(NOT_HERE) from None
    return columns


FOLD_KEY_RE = re.compile(r"^\d{0,16}_\d{0,16}$")


def _resolve(code: str, request: Request) -> tuple[Proceeding, list[tl.Column]]:
    proceeding = get_object_or_404(Proceeding, code=code)
    qp = request.query_params
    raw = qp.get("reveal") or ""
    reveal = frozenset(int(x) for x in raw.split(",") if x.strip().isdecimal() and len(x.strip()) <= 12)
    opened = frozenset(k for k in (qp.get("scope_open") or "").split(",") if FOLD_KEY_RE.match(k))
    scope = case_scope.for_case(proceeding)
    return proceeding, _columns(proceeding, _labels(qp.get("sources", "")), request.user, reveal, scope or None, opened)


def _scope_of(columns: list) -> object:
    return columns[0].scope if columns else None


def _filed(columns: list) -> list[tl.Column]:
    return [c for c in columns if not getattr(c, "private", False)]


def _column_payload(proceeding: Proceeding, c: tl.Column) -> dict:
    if getattr(c, "private", False):
        return pt.column_payload(c)
    s = c.source
    version = s.version
    reading = getattr(s.current_run, "chat_settings", None)
    zone = reading.reading_timezone if reading else s.timezone
    confirmed = bool(reading and reading.profile_spec.get("utc_times")) or (zone == s.timezone and s.timezone_confirmed)
    return {
        "col": c.col, "label": version.evidence_item.label, "version": version.number, "title": s.title,
        "platform": s.platform, "platform_label": s.get_platform_display(), "status": s.status,
        "generation": s.current_run.generation if s.current_run_id else None,
        "timezone": zone, "timezone_confirmed": confirmed,
        "offset_seconds": s.clock_offset_seconds, **tl.column_stats(c),
        "flags": scope.flags_for(proceeding, version.evidence_item),
    }


def _limit(raw, default: int, most: int) -> int:
    return max(1, min(_int(raw, default), most))


def _instant(raw: str) -> datetime:
    try:
        at = datetime.fromisoformat(raw.strip().replace(" ", "+"))
    except ValueError as exc:
        raise BadRequest("around must be an ISO date and time") from exc
    return at.replace(tzinfo=UTC) if at.tzinfo is None else at.astimezone(UTC)


# ------------------------------------------------------------------ timeline


def _page(columns: list[tl.Column], qp, limit: int) -> tl.Page:
    given = [k for k in ("around", "around_msg", "after", "before") if qp.get(k)]
    if len(given) > 1:
        raise BadRequest("Use only one of around, around_msg, after or before.")
    mode = given[0] if given else None
    if mode == "around":
        return tl.page_around(columns, (_instant(qp["around"]), -1, 0), limit)
    if mode == "around_msg":
        m = tl.MSG_ID_RE.match(qp["around_msg"])
        if not m or int(m.group(1)) >= len(columns):
            raise BadRequest("around_msg must be <column>:<seq>")
        key = tl.message_key(columns[int(m.group(1))], int(m.group(2)))
        if key is None:
            raise Http404("No such message with a time in this timeline")
        return tl.page_around(columns, key, limit)
    try:
        if mode == "after":
            return tl.page_after(columns, tl.decode_cursor(qp["after"], len(columns)), limit)
        if mode == "before":
            return tl.page_before(columns, tl.decode_cursor(qp["before"], len(columns)), limit)
    except tl.BadCursor as exc:
        raise BadRequest(str(exc)) from exc
    return tl.page_after(columns, None, limit)


@api_view(["GET"])
def chat_timeline(request: Request, code: str) -> Response:
    """?sources=EV-1,EV-2&limit= and one of around=<ISO>, around_msg=<col>:<seq>, after=<cursor>, before=<cursor>.

    ``layers=12,,7`` (one translation layer id per column, empty = none) adds ``translation`` to each message of
    those columns: the layer's text for it, beside the original. A layer that is not of that column's chat in this
    proceeding is not found, and that column comes back without a translation (services/timeline_translations).
    In such a column a message that sent a voice note also carries ``transcripts``: the checked transcript of each
    file with that layer's translation of it, never as message text (services/timeline_transcripts)."""
    proceeding, columns = _resolve(code, request)
    qp = request.query_params
    filed = _filed(columns)
    try:
        chosen = tt.parse(qp.get("layers"), len(columns))
        layers = tt.chosen(proceeding, filed, [chosen[c.col] for c in filed])
    except tt.BadLayers as exc:
        raise BadRequest(str(exc)) from exc
    offered = tt.offered(proceeding, filed)
    page = _page(columns, qp, _limit(qp.get("limit"), LIMIT_DEFAULT, LIMIT_MAX))
    rows = page.rows
    names = people.names_for((c.source.id for c in filed), visible.source_ids(proceeding), proceeding=proceeding)
    copies = dedup.mark(columns, rows)
    translated = tt.for_rows(filed, layers, rows)
    voice = timeline_transcripts.for_rows(filed, layers, rows)

    def shown(c, m):
        return m.name if c.source is None else people.shown(names[c.source.id], m.sender, m.phone)

    scope = _scope_of(columns)

    def folds_at(at):
        return scope.fold_at(at) if scope else None

    return Response({
        "columns": [{**_column_payload(proceeding, c),
                     "translation": tt.layer_payload(layers[c.col]) if c.col in layers else None,
                     "translation_layers": [tt.layer_payload(x) for x in offered.get(c.col, [])]} for c in columns],
        "messages": [{**tl.message_payload(k, m, shown(columns[k[1]], m), copies.get((k[1], k[2]))),
                      "translation": translated.get((k[1], k[2])), "transcripts": voice.get((k[1], k[2]), []),
                      **({"fold": f.key} if (f := folds_at(k[0])) else {})}
                     for k, m in rows],
        # Out-of-scope stretches of the case that hold messages of these chats (folded unless opened).
        "folds": tl.fold_counts(columns, scope),
        "before_cursor": tl.encode_cursor(rows[0][0]) if rows else None,
        "after_cursor": tl.encode_cursor(rows[-1][0]) if rows else None,
        "has_before": page.has_before, "has_after": page.has_after, "anchor": page.anchor,
    })


@api_view(["GET"])
def chat_density(request: Request, code: str) -> Response:
    """?sources=&tz=<IANA>&bucket=day|hour: message counts per bucket of local time, per column."""
    proceeding, columns = _resolve(code, request)
    tz_name = request.query_params.get("tz") or "UTC"
    bucket = request.query_params.get("bucket") or "day"
    if bucket not in ("day", "hour"):
        raise BadRequest("bucket must be day or hour")
    try:
        tz = dates.zone(tz_name)
    except dates.BadTimestamp as exc:
        raise BadRequest(str(exc)) from exc
    return Response({"tz": tz_name, "bucket": bucket,
                     "columns": [_column_payload(proceeding, c) for c in columns],
                     "buckets": tl.density(columns, tz, bucket)})


@api_view(["GET"])
def chat_timeline_search(request: Request, code: str) -> Response:
    """?sources=&q=&limit=: matching timed messages across the columns, in stream order; and ``transcript_hits``,
    the voice notes whose transcript contains the words (services/transcript_search)."""
    proceeding, columns = _resolve(code, request)
    q = (request.query_params.get("q") or "").strip()
    if len(q) < 2:
        raise BadRequest("Search for at least 2 characters.")
    hits, total = tl.search(columns, q, _limit(request.query_params.get("limit"), SEARCH_DEFAULT, SEARCH_MAX),
                            visible.source_ids(proceeding), proceeding=proceeding)
    # Words in the transcripts of those chats' voice notes: their own list, never among the message hits.
    return Response({"hits": hits, "total": total,
                     "transcript_hits": transcript_search.in_columns(proceeding, _filed(columns), q)})


# ------------------------------------------------------------------ saved views


class ViewForm(serializers.Serializer):
    title = serializers.CharField(max_length=200)
    columns = serializers.ListField(child=serializers.CharField(max_length=50), min_length=1,
                                    max_length=MAX_COLUMNS)
    grouping = serializers.ChoiceField(choices=ChatTimelineView.Grouping.choices, required=False)
    gap_minutes = serializers.IntegerField(min_value=10, max_value=43200, required=False)
    display_tz = serializers.CharField(max_length=64, required=False, allow_blank=True)
    translations = serializers.DictField(child=serializers.IntegerField(min_value=1), required=False)

    def validate(self, data):
        """Each translation is of a chat among the columns, and a layer of that chat in this proceeding."""
        if "translations" not in data:
            return data
        if len(data["translations"]) > MAX_COLUMNS:
            raise serializers.ValidationError({"translations": "More translations than columns."})
        view = self.context.get("view")
        columns = data.get("columns", view.columns if view else [])
        proceeding = self.context["proceeding"]
        for label, layer_id in data["translations"].items():
            if label not in columns:
                raise serializers.ValidationError({"translations": f"{label} is not one of the columns."})
            try:
                source = latest_source(proceeding, label)
            except Http404:
                raise serializers.ValidationError({"translations": NOT_HERE}) from None
            if not visible.layers(proceeding).filter(id=layer_id, source=source,
                                                   status=TranslationLayer.Status.ACTIVE).exists():
                raise serializers.ValidationError(
                    {"translations": f"Translation {layer_id} is not a translation of {label} in this case."})
        return data

    def validate_columns(self, value):
        if len(set(value)) != len(value):
            raise serializers.ValidationError("Each chat can appear only once.")
        proceeding = self.context["proceeding"]
        if len(_visible_labels(proceeding, value)) != len(value):
            raise serializers.ValidationError(NOT_HERE)
        return value

    def validate_display_tz(self, value):
        if value:
            try:
                dates.zone(value)
            except dates.BadTimestamp as exc:
                raise serializers.ValidationError(str(exc)) from exc
        return value


def _visible_labels(proceeding: Proceeding, labels: list[str]) -> set[str]:
    return set(ChatSource.objects.filter(version__in=_visible_chat_versions(proceeding),
                                         version__evidence_item__label__in=labels)
               .values_list("version__evidence_item__label", flat=True))


def _active_layers(proceeding: Proceeding, views: list[ChatTimelineView]) -> set[int]:
    ids = {i for v in views for i in (v.translations or {}).values()}
    return set(visible.layers(proceeding).filter(id__in=ids, status=TranslationLayer.Status.ACTIVE)
               .values_list("id", flat=True)) if ids else set()


def _view_payload(view: ChatTimelineView, visible: set[str], layers: set[int]) -> dict:
    """Only the columns still visible here, and only translations of those columns whose layer is still in use (the
    timeline itself checks again that each layer is of its column's chat)."""
    shown = [label for label in view.columns if label in visible]
    chosen = {label: i for label, i in (view.translations or {}).items() if label in shown and i in layers}
    return {"id": view.id, "title": view.title, "columns": shown, "hidden_columns": len(view.columns) - len(shown),
            "grouping": view.grouping, "gap_minutes": view.gap_minutes, "display_tz": view.display_tz,
            "translations": chosen, "created_at": view.created_at, "updated_at": view.updated_at}


def _one_view(proceeding: Proceeding, view: ChatTimelineView) -> dict:
    return _view_payload(view, _visible_labels(proceeding, view.columns), _active_layers(proceeding, [view]))


@api_view(["GET", "POST"])
@parser_classes([JSONParser])
def timeline_views(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "POST":
        form = ViewForm(data=request.data, context={"proceeding": proceeding})
        form.is_valid(raise_exception=True)
        view = ChatTimelineView.objects.create(proceeding=proceeding, created_by=request.user, **form.validated_data)
        return Response(_one_view(proceeding, view), status=201)
    views = list(ChatTimelineView.objects.filter(proceeding=proceeding))
    visible = _visible_labels(proceeding, sorted({label for v in views for label in v.columns}))
    layers = _active_layers(proceeding, views)
    return Response({"views": [_view_payload(v, visible, layers) for v in views]})


@api_view(["GET", "PATCH", "DELETE"])
@parser_classes([JSONParser])
def timeline_view(request: Request, code: str, view_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    view = get_object_or_404(ChatTimelineView, id=view_id, proceeding=proceeding)
    if request.method == "DELETE":
        view.delete()
        return Response(status=204)
    if request.method == "PATCH":
        form = ViewForm(data=request.data, partial=True, context={"proceeding": proceeding, "view": view})
        form.is_valid(raise_exception=True)
        for field, value in form.validated_data.items():
            setattr(view, field, value)
        view.save()
    return Response(_one_view(proceeding, view))


# ------------------------------------------------------------------ clock correction


class ClockForm(serializers.Serializer):
    offset_seconds = serializers.IntegerField(min_value=-MAX_OFFSET, max_value=MAX_OFFSET)
    reason = serializers.CharField(max_length=2000)


def _clock_payload(source: ChatSource) -> dict:
    history = ClockCorrection.objects.filter(source=source).select_related("created_by")
    return {"offset_seconds": source.clock_offset_seconds, "history": [
        {"offset_seconds": h.offset_seconds, "previous_offset_seconds": h.previous_offset_seconds,
         "reason": h.reason, "created_by": h.created_by.username if h.created_by else None,
         "created_at": h.created_at} for h in history]}


@api_view(["GET", "POST"])
@parser_classes([JSONParser])
def chat_clock(request: Request, code: str, label: str) -> Response:
    """The chat's clock offset and its log; POST {offset_seconds, reason} records a new correction.

    Only the offset changes: no parse, message or original is touched."""
    _, source = _source(code, label, request)
    if request.method == "POST":
        form = ClockForm(data=request.data)
        form.is_valid(raise_exception=True)
        with transaction.atomic():
            source = ChatSource.objects.select_for_update().get(id=source.id)
            previous = source.clock_offset_seconds
            source.clock_offset_seconds = form.validated_data["offset_seconds"]
            source.save(update_fields=["clock_offset_seconds", "updated_at"])
            ClockCorrection.objects.create(source=source, offset_seconds=source.clock_offset_seconds,
                                           previous_offset_seconds=previous, reason=form.validated_data["reason"],
                                           created_by=request.user)
    return Response(_clock_payload(source))
