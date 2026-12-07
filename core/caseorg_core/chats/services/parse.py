"""Turning a stored chat export into one extraction generation.

``run_chat`` is called by extraction.jobs for versions of kind ``chat``. It reads the original
(never changing it), picks the format profile, parses with the source's settings, and publishes in
one transaction: a SourceBlock and a ChatMessage per message, the participants, a frozen copy of the
settings used, and the normalised CHAT_JSONL working copy as a vault rendition.
"""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
import tempfile
from pathlib import Path

from django.db import transaction
from django.utils import timezone

from caseorg_core.documents import intake, vault
from caseorg_core.documents.models import DocumentVersion, FamilyLink
from caseorg_core.extraction.models import ExtractionRun, Rendition, SourceBlock
from caseorg_core.extraction.pdf import normalize_for_search

from ..models import ChatMessage, ChatParseSettings, ChatParticipant, ChatSource
from ..parsers import dates, engine, profiles
from .sources import ChatFileError, ChatFile, open_chat_file

log = logging.getLogger(__name__)

SNIFF_THRESHOLD = 0.15
REVIEW_CODES = {"no_messages", "count_mismatch", "date_order_ambiguous", "unparsed_time"}
BATCH = 2000


class NotRecognised(Exception):
    pass


def sniff(data: bytes) -> tuple[str, dict[str, float]]:
    scores = {key: engine.structure_score(data, spec) for key, spec in profiles.BUILT_IN.items()}
    best = max(scores, key=scores.get)
    if scores[best] < SNIFF_THRESHOLD:
        raise NotRecognised("The chat layout was not recognised by any format profile")
    return best, scores


def source_for(version: DocumentVersion) -> ChatSource:
    source = ChatSource.objects.filter(version=version).first()
    if source is None:
        source, _ = ChatSource.objects.get_or_create(
            version=version, defaults={"title": version.evidence_item.title, "created_by": version.created_by},
        )
    return source


def companions(version: DocumentVersion) -> list[str] | None:
    names = list(FamilyLink.objects.filter(parent_version=version).values_list("filename", flat=True))
    return names or None


def load(source: ChatSource) -> ChatFile:
    version = source.version
    return open_chat_file(version.blob.path, source.member_name, companions(version))


def options_for(source: ChatSource, chat: ChatFile, limit: int | None = None) -> engine.Options:
    return engine.Options(timezone=source.timezone or "UTC", date_order=source.date_order,
                          self_name=source.self_name, media_names=chat.media_names, limit=limit)


def run_chat(run: ExtractionRun) -> str:
    version = run.version
    source = source_for(version)
    work = Path(tempfile.mkdtemp(prefix=f"chat-{run.id}-", dir=vault.tmp_dir()))
    try:
        chat = load(source)
        key = source.profile_key or sniff(chat.data)[0]
        spec = profiles.get(key)
        result = engine.parse(chat.data, spec, options_for(source, chat))
        # One snapshot of the settings this parse used; the source row may change while it runs.
        payload = _settings_payload(source, chat, key, spec, result)
        jsonl = _write_jsonl(work / "chat.jsonl", version, payload, result)
        temp = vault.receive_path(jsonl)
        blob, _ = vault.commit(temp, "application/x-ndjson")
        _publish(run, source, chat, key, spec, result, blob, payload)
        return "ready"
    except (ChatFileError, NotRecognised, dates.BadTimestamp, KeyError) as exc:
        _fail(run, source, "parse", str(exc))
        return "failed"
    except Exception as exc:  # noqa: BLE001 - recorded for the user, then swallowed
        log.exception("Chat parse for run %s failed", run.id)
        _fail(run, source, "unexpected", f"Unexpected error ({type(exc).__name__}); see worker log for run {run.id}")
        return "failed"
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _settings_payload(source: ChatSource, chat: ChatFile, key: str, spec: dict, result: engine.ParseResult) -> dict:
    return {
        "parser_version": engine.PARSER_VERSION,
        "profile_key": key,
        "spec_sha256": profiles.spec_sha256(spec),
        "timezone": source.timezone or "UTC",
        "date_order": result.date_decision.order if result.date_decision else "",
        "date_order_set": bool(source.date_order),
        "self_name": source.self_name,
        "member_name": chat.member_name,
        "member_sha256": chat.member_sha256,
        "encoding": result.encoding,
    }


def _write_jsonl(path: Path, version, payload: dict, result) -> Path:
    header = {
        "format": "cortex-chat-jsonl", "format_version": 1,
        "original_sha256": version.blob.sha256, "original_name": version.original_name, **payload,
        "messages": len(result.messages), "meta": result.meta,
    }
    with open(path, "w", encoding="utf-8") as out:
        out.write(json.dumps(header, ensure_ascii=False, sort_keys=True) + "\n")
        for m in result.messages:
            out.write(json.dumps({
                "seq": m.seq, "sent_at": m.sent_at.isoformat() if m.sent_at else None,
                "sent_local": m.local.isoformat() if m.local else None, "sent_raw": m.sent_raw,
                "precision": m.precision, "tz_status": m.tz_status, "sender": m.sender, "phone": m.phone,
                "direction": m.direction, "kind": m.kind, "body": m.body, "edited": m.edited,
                "media": m.media_refs, "lines": [m.line_start, m.line_end], "bytes": [m.byte_start, m.byte_end],
                "raw_sha256": m.raw_sha256,
            }, ensure_ascii=False, sort_keys=True) + "\n")
    return path


def _participants(result: engine.ParseResult, self_name: str) -> dict[tuple[str, str], dict]:
    out: dict[tuple[str, str], dict] = {}
    for m in result.messages:
        if m.kind == "system" or not m.sender:
            continue
        p = out.setdefault((m.sender, m.phone), {"count": 0, "first": None, "last": None})
        p["count"] += 1
        if m.sent_at:
            p["first"] = min(p["first"], m.sent_at) if p["first"] else m.sent_at
            p["last"] = max(p["last"], m.sent_at) if p["last"] else m.sent_at
        p["self"] = (m.direction == "sent") or (bool(self_name) and m.sender == self_name)
    return out


def _publish(run, source, chat, key, spec, result: engine.ParseResult, blob, payload: dict) -> None:
    with transaction.atomic():
        run = ExtractionRun.objects.select_for_update().get(id=run.id)
        if run.status != ExtractionRun.Status.RUNNING:
            return
        source = ChatSource.objects.select_for_update().get(id=source.id)
        run.blocks.all().delete()
        ChatParticipant.objects.filter(run=run).delete()
        Rendition.objects.create(
            source_version=run.version, blob=blob, kind=Rendition.Kind.CHAT_JSONL,
            pipeline_version=engine.PARSER_VERSION, options={"profile_key": key}, tool_versions={}, produced_by=run,
        )
        people = {
            k: ChatParticipant(run=run, name=k[0], phone=k[1], is_self=v.get("self", False), message_count=v["count"],
                               first_at=v["first"], last_at=v["last"])
            for k, v in _participants(result, payload["self_name"]).items()
        }
        ChatParticipant.objects.bulk_create(people.values())
        for start in range(0, len(result.messages), BATCH):
            chunk = result.messages[start:start + BATCH]
            blocks = SourceBlock.objects.bulk_create([
                SourceBlock(
                    run=run, order=m.seq, page=None, origin=SourceBlock.Origin.EMBEDDED, text=m.body,
                    search_text=normalize_for_search(f"{m.sender}\n{m.body}" if m.sender else m.body),
                    block_key=f"m{m.seq}", block_type="chat_message",
                    heading_path=[m.sender or "System", m.sent_raw], line_start=m.line_start, line_end=m.line_end,
                )
                for m in chunk
            ])
            ChatMessage.objects.bulk_create([
                ChatMessage(
                    run=run, block=b, seq=m.seq, sent_at=m.sent_at,
                    sent_local=m.local.isoformat() if m.local else "", sent_raw=m.sent_raw[:120],
                    precision=m.precision, tz_status=m.tz_status, sender=m.sender[:200], phone=m.phone[:40],
                    participant=people.get((m.sender, m.phone)), direction=m.direction, kind=m.kind, body_text=m.body,
                    edited=m.edited, media_refs=m.media_refs, line_start=m.line_start, line_end=m.line_end,
                    byte_start=m.byte_start, byte_end=m.byte_end, raw_sha256=m.raw_sha256,
                )
                for m, b in zip(chunk, blocks, strict=True)
            ])
        ChatParseSettings.objects.create(
            run=run, source=source, profile_spec=spec,
            settings_sha256=hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest(),
            **{k: v for k, v in payload.items() if k != "date_order_set"},
        )
        warnings = chat.warnings + result.warnings
        if not (source.timezone_confirmed and source.timezone == payload["timezone"]):
            warnings.append(tz_unconfirmed_warning(payload["timezone"]))
        review = [w for w in warnings if w["code"] in REVIEW_CODES]
        # The run is READY (searchable) whenever messages were found; anything the user should check
        # lives on ChatSource.status / warnings. Only a parse that found nothing needs review.
        empty = not result.messages
        run.status = ExtractionRun.Status.NEEDS_REVIEW if empty else ExtractionRun.Status.READY
        run.failed_step = "parse" if empty else ""
        run.error = (review[0]["message"] if empty and review else "")[:300]
        run.details = {
            "chat": True, "encoding": result.encoding, "lines": result.line_count, "messages": len(result.messages),
            "unrecognised": result.unrecognised, "profile_key": key, "member": chat.member_name,
        }
        run.tool_versions = {"pipeline": engine.PARSER_VERSION, "profile": key}
        run.finished_at = timezone.now()
        run.save()

        current = source.current_run
        if current is None or current.generation <= run.generation:
            times = [m.sent_at for m in result.messages if m.sent_at]
            source.current_run = run
            source.status = ChatSource.Status.NEEDS_REVIEW if review else ChatSource.Status.READY
            source.message_count = len(result.messages)
            source.coverage_start = min(times) if times else None
            source.coverage_end = max(times) if times else None
            source.warnings = warnings
            source.platform = spec.get("platform", source.platform)
            if not source.profile_key:
                source.profile_key = key
            if not source.member_name and chat.member_name:
                source.member_name = chat.member_name
            # Name the chat from the export only while its title is still the one made from the file name;
            # a title the user typed (at import or later) is kept.
            if not source.title or source.title == intake.title_from_filename(source.version.original_name):
                title = result.meta.get("title")
                source.title = (f"{spec['label']} · {title}" if title else source.version.evidence_item.title)[:300]
            source.stats = {
                "date_order": payload["date_order"],
                "date_reason": result.date_decision.reason if result.date_decision else "",
                "encoding": result.encoding, "lines": result.line_count, "unrecognised": result.unrecognised,
                "participants": len(people), "meta": {k: v for k, v in result.meta.items() if k != "counterparts"},
                "counterparts": result.meta.get("counterparts", {}),
                "other_text_members": chat.other_text_members[:20],
                "media_referenced": sum(len(m.media_refs) for m in result.messages),
                "media_missing": sum(1 for m in result.messages for r in m.media_refs if r.get("present") is False),
            }
            source.save()


def tz_unconfirmed_warning(tz: str) -> dict:
    return {"code": "tz_unconfirmed", "message": f"Times are read as {tz or 'UTC'}; "
            "confirm the timezone of the phone or account that exported this chat"}


def _fail(run: ExtractionRun, source: ChatSource, step: str, message: str) -> None:
    with transaction.atomic():
        ExtractionRun.objects.filter(id=run.id, status=ExtractionRun.Status.RUNNING).update(
            status=ExtractionRun.Status.FAILED, failed_step=step, error=message[:300], finished_at=timezone.now(),
        )
        source = ChatSource.objects.select_for_update().get(id=source.id)
        if source.current_run_id is None:
            source.status = ChatSource.Status.FAILED
            source.warnings = [{"code": "failed", "message": message[:300]}]
        else:
            # An earlier parse is still current: keep showing it, and say the newer one failed.
            warnings = [w for w in source.warnings or [] if w.get("code") != "last_parse_failed"]
            warnings.append({"code": "last_parse_failed", "message": f"The newest re-read failed: {message}"[:300],
                             "run": run.id})
            source.warnings = warnings
            review = any(w.get("code") in REVIEW_CODES for w in warnings)
            queued = ExtractionRun.objects.filter(
                version_id=source.version_id, status__in=(ExtractionRun.Status.PENDING, ExtractionRun.Status.RUNNING),
            ).exclude(id=run.id).exists()
            if not queued:
                source.status = ChatSource.Status.NEEDS_REVIEW if review else ChatSource.Status.READY
        source.save(update_fields=["status", "warnings", "updated_at"])


def preview(source: ChatSource, overrides: dict | None = None, limit: int = 200) -> dict:
    """Parse a sample with (possibly changed) settings without saving anything."""
    overrides = overrides or {}
    probe = ChatSource(
        version=source.version, timezone=overrides.get("timezone", source.timezone),
        date_order=overrides.get("date_order", source.date_order),
        self_name=overrides.get("self_name", source.self_name),
        member_name=overrides.get("member_name", source.member_name),
        profile_key=overrides.get("profile_key", source.profile_key),
    )
    chat = load(probe)
    key, scores = probe.profile_key, {}
    if not key:
        key, scores = sniff(chat.data)
    result = engine.parse(chat.data, profiles.get(key), options_for(probe, chat, limit=limit))
    senders: dict[str, int] = {}
    for m in result.messages:
        if m.sender:
            senders[m.sender] = senders.get(m.sender, 0) + 1
    return {
        "profile_key": key, "scores": scores, "encoding": result.encoding,
        "date_order": result.date_decision.order if result.date_decision else "",
        "date_ambiguous": bool(result.date_decision and result.date_decision.ambiguous),
        "date_reason": result.date_decision.reason if result.date_decision else "",
        "warnings": chat.warnings + result.warnings, "meta": result.meta, "senders": senders,
        "messages": [
            {"seq": m.seq, "sent_raw": m.sent_raw, "sent_at": m.sent_at.isoformat() if m.sent_at else None,
             "sent_local": m.local.isoformat() if m.local else None, "sender": m.sender, "direction": m.direction,
             "kind": m.kind, "body": m.body[:2000], "lines": [m.line_start, m.line_end]}
            for m in result.messages
        ],
    }
