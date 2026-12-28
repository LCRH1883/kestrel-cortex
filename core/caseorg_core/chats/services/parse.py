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
import tempfile
from pathlib import Path

from django.db import transaction
from django.utils import timezone

from caseorg_core.documents import intake, vault
from caseorg_core.documents.models import DocumentVersion, FamilyLink
from caseorg_core.extraction.models import ExtractionRun, Rendition, SourceBlock
from caseorg_core.extraction.pdf import normalize_for_search
from caseorg_core.platform import files

from ..models import ChatMessage, ChatParseSettings, ChatParticipant, ChatSource
from ..parsers import dates, engine, profiles
from ..parsers import spec as specs
from . import languages, media_index
from . import profiles as user_profiles
from .sources import ChatFileError, ChatFile, open_chat_file

log = logging.getLogger(__name__)

SNIFF_THRESHOLD = 0.15
REVIEW_CODES = {"no_messages", "count_mismatch", "date_order_ambiguous", "unparsed_time", "teams_source_unresolved"}
BATCH = 2000
IMPORT_STATS = ("purview", "companions")  # Keep import results across readings.


class NotRecognised(Exception):
    pass


def sniff(data: bytes) -> tuple[str, dict[str, float]]:
    scores = {key: engine.structure_score(data, spec) for key, spec in profiles.BUILT_IN.items()}
    best = max(scores, key=scores.get)
    if scores[best] < SNIFF_THRESHOLD:
        # A single pasted list can occupy the first 400 lines. Look for another
        # complete header in the bounded byte sample. Keep the measured scores
        # and do not lower the threshold for ordinary prose or quoted logs.
        sample = engine.sample_head(data)
        matches = []
        for key, score in scores.items():
            if not score:
                continue
            result = engine.parse(sample, profiles.get(key), engine.Options(limit=4))
            if not result.unrecognised and sum(
                1 for m in result.messages if m.sender and m.local is not None
            ) >= 2:
                matches.append(key)
        if len(matches) != 1:
            raise NotRecognised("The chat layout was not recognised by any format profile")
        best = matches[0]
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


def load(source: ChatSource, reading=None) -> ChatFile:
    version = source.version
    member = reading.member_name if reading else source.member_name
    chat = open_chat_file(version.blob.path, member, companions(version))
    if reading and reading.member_sha256 != chat.member_sha256:
        raise ChatFileError("The transcript does not match this reading.")
    return chat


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
        spec, profile_version = user_profiles.resolve(key)
        result = engine.parse(chat.data, spec, options_for(source, chat))
        # One snapshot of the settings this parse used; the source row may change while it runs.
        payload = _settings_payload(source, chat, key, spec, result)
        jsonl = _write_jsonl(work / "chat.jsonl", version, payload, result)
        proc = version.evidence_item.proceeding
        temp = vault.receive_path(jsonl, proceeding=proc)
        blob, _ = vault.commit(temp, "application/x-ndjson", proceeding=proc)
        _publish(run, source, chat, key, spec, result, blob, payload, profile_version)
        media_index.queue(source)  # list the export's files and link them to this reading
        languages.queue(source)  # which language each message is in, beside the messages
        return "ready"
    except (ChatFileError, NotRecognised, dates.BadTimestamp, KeyError) as exc:
        _fail(run, source, "parse", str(exc))
        return "failed"
    except Exception as exc:  # noqa: BLE001 - recorded for the user, then swallowed
        log.exception("Chat parse for run %s failed", run.id)
        _fail(run, source, "unexpected", f"Unexpected error ({type(exc).__name__}); see worker log for run {run.id}")
        return "failed"
    finally:
        files.remove_tree(work)


def _settings_payload(source: ChatSource, chat: ChatFile, key: str, spec: dict, result: engine.ParseResult) -> dict:
    return {
        "parser_version": engine.PARSER_VERSION,
        "profile_key": key,
        "spec_sha256": profiles.spec_sha256(spec),
        "timezone": "UTC" if spec.get("utc_times") else source.timezone or "UTC",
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
                "raw_sha256": m.raw_sha256, **({"id": m.external_id} if m.external_id else {}),
                **({"reply_to": m.reply_to} if m.reply_to else {}),
                **({"sender_handle": m.handle} if m.handle else {}),
                **({"sender_id": m.user_id} if m.user_id else {}),
            }, ensure_ascii=False, sort_keys=True) + "\n")
    return path


def _participants(result: engine.ParseResult, self_name: str) -> dict[tuple[str, str], dict]:
    out: dict[tuple[str, str], dict] = {}
    for m in result.messages:
        if m.kind == "system" or not m.sender:
            continue
        p = out.setdefault((m.sender, m.phone), {"count": 0, "first": None, "last": None, "handle": m.handle})
        p["count"] += 1
        p["handle"] = p["handle"] or m.handle
        if m.sent_at:
            p["first"] = min(p["first"], m.sent_at) if p["first"] else m.sent_at
            p["last"] = max(p["last"], m.sent_at) if p["last"] else m.sent_at
        p["self"] = (m.direction == "sent") or (bool(self_name) and m.sender == self_name)
    return out


def _publish(run, source, chat, key, spec, result: engine.ParseResult, blob, payload: dict,
             profile_version=None) -> None:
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
                               first_at=v["first"], last_at=v["last"], handle=v["handle"])
            for k, v in _participants(result, payload["self_name"]).items()
        }
        ChatParticipant.objects.bulk_create(people.values())
        seq_of = {m.external_id: m.seq for m in result.messages if m.external_id}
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
                    external_id=m.external_id, reply_to_seq=seq_of.get(m.reply_to) if m.reply_to else None,
                )
                for m, b in zip(chunk, blocks, strict=True)
            ])
        ChatParseSettings.objects.create(
            run=run, source=source, profile_spec=spec, profile_version=profile_version,
            settings_sha256=hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest(),
            **{k: v for k, v in payload.items() if k != "date_order_set"},
        )
        warnings = chat.warnings + result.warnings
        if not spec.get("utc_times") and not (source.timezone_confirmed and source.timezone == payload["timezone"]):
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

        # Match search and citations, which use the newest reading with text.
        # Keep an empty attempt available by generation without displacing messages.
        current = source.current_run
        publish = current is None or (not empty, run.generation) > (
            current.status == ExtractionRun.Status.READY, current.generation,
        )
        if publish:
            times = [m.sent_at for m in result.messages if m.sent_at]
            source.current_run = run
            source.message_count = len(result.messages)
            source.coverage_start = min(times) if times else None
            source.coverage_end = max(times) if times else None
            source.warnings = warnings
            source.platform = spec.get("platform", source.platform)
            if spec.get("utc_times"):
                # The export states its times in UTC (Teams via Purview): nothing to assume or confirm.
                source.timezone, source.timezone_confirmed = "UTC", True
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
                **{k: v for k, v in (source.stats or {}).items() if k in IMPORT_STATS},
                "date_order": payload["date_order"],
                "date_reason": result.date_decision.reason if result.date_decision else "",
                "encoding": result.encoding, "lines": result.line_count, "unrecognised": result.unrecognised,
                "participants": len(people), "meta": {k: v for k, v in result.meta.items() if k != "counterparts"},
                "counterparts": result.meta.get("counterparts", {}),
                "other_text_members": chat.other_text_members[:20],
                "media_referenced": sum(len(m.media_refs) for m in result.messages),
                "media_missing": sum(1 for m in result.messages for r in m.media_refs if r.get("present") is False),
            }
        _reading_status(source)
        source.save(update_fields=None if publish else ["status", "warnings", "updated_at"])


def tz_unconfirmed_warning(tz: str) -> dict:
    return {"code": "tz_unconfirmed", "message": f"Times are read as {tz or 'UTC'}; "
            "confirm the timezone of the phone or account that exported this chat"}


def _reading_status(source: ChatSource) -> None:
    """Under the source lock, report the latest attempt, whichever worker finished last."""
    latest = ExtractionRun.objects.filter(version_id=source.version_id).only("status", "error").latest("generation")
    transient = {"failed", "last_parse_failed", "last_parse_empty"}
    warnings = [w for w in source.warnings or [] if w.get("code") not in transient]
    if latest.status in (ExtractionRun.Status.PENDING, ExtractionRun.Status.RUNNING):
        source.status = ChatSource.Status.PENDING
    elif latest.status == ExtractionRun.Status.FAILED and source.current_run_id is None:
        source.status = ChatSource.Status.FAILED
        warnings = [{"code": "failed", "message": latest.error}]
    else:
        review = any(w.get("code") in REVIEW_CODES for w in warnings)
        source.status = ChatSource.Status.NEEDS_REVIEW if review else ChatSource.Status.READY
        if latest.status == ExtractionRun.Status.FAILED:
            warnings.append({"code": "last_parse_failed", "message": f"The newest re-read failed: {latest.error}"[:300],
                             "run": latest.pk})
        elif latest.status == ExtractionRun.Status.NEEDS_REVIEW and latest.pk != source.current_run_id:
            warnings.append({"code": "last_parse_empty", "run": latest.pk,
                             "message": "The latest reading found no messages. Check the format in Settings."})
    source.warnings = warnings


def _fail(run: ExtractionRun, source: ChatSource, step: str, message: str) -> None:
    with transaction.atomic():
        if not ExtractionRun.objects.filter(id=run.id, status=ExtractionRun.Status.RUNNING).update(
            status=ExtractionRun.Status.FAILED, failed_step=step, error=message[:300], finished_at=timezone.now(),
        ):
            return
        source = ChatSource.objects.select_for_update().get(id=source.id)
        _reading_status(source)
        source.save(update_fields=["status", "warnings", "updated_at"])


PREVIEW_FULL_BYTES = 4 * 1024 * 1024  # read the whole file when it is this small, so counts are real


def preview(source: ChatSource, overrides: dict | None = None, limit: int = 200, spec: dict | None = None,
            full: bool = False) -> dict:
    """Parse with (possibly changed) settings, or with rules being edited (``spec``), saving nothing.

    With ``full``, small files are read whole, so the count check, coverage, time order and senders describe the whole
    file; larger ones are read up to ``limit`` messages and say so (``whole_file``).
    """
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
    if spec is not None:
        rules, label = specs.clean(spec), "Rules being edited"
    else:
        if not key:
            key, scores = sniff(chat.data)
        rules, _ = user_profiles.resolve(key)
        label = rules.get("label", key)
    whole = full and len(chat.data) <= PREVIEW_FULL_BYTES
    result = engine.parse(chat.data, rules, options_for(probe, chat, limit=None if whole else limit))
    senders: dict[str, int] = {}
    for m in result.messages:
        if m.sender:
            senders[m.sender] = senders.get(m.sender, 0) + 1
    times = [m.local for m in result.messages if m.local]
    lines, _ = engine.split_lines(chat.data) if result.unrecognised_lines else ([], {})
    text = {ln.no: ln.text for ln in lines}
    shown = result.messages[:limit]
    return {
        "profile_key": key, "profile_label": label, "scores": scores, "encoding": result.encoding,
        "date_order": result.date_decision.order if result.date_decision else "",
        "date_ambiguous": bool(result.date_decision and result.date_decision.ambiguous),
        "date_reason": result.date_decision.reason if result.date_decision else "",
        "warnings": chat.warnings + result.warnings, "meta": result.meta, "senders": senders,
        "report": {
            "whole_file": whole, "lines": result.line_count, "nonblank": result.nonblank,
            "unrecognised": result.unrecognised,
            "coverage": round(1 - result.unrecognised / result.nonblank, 4) if result.nonblank else 0,
            "unrecognised_lines": [{"no": n, "text": text.get(n, "")[:300]} for n in result.unrecognised_lines[:20]],
            "found": len(result.messages), "stated": result.meta.get("stated_count"),
            "first_local": min(times).isoformat() if times else None,
            "last_local": max(times).isoformat() if times else None,
            "backwards": result.backwards, "backwards_seqs": result.backwards_seqs,
        },
        "messages": [
            {"seq": m.seq, "sent_raw": m.sent_raw, "sent_at": m.sent_at.isoformat() if m.sent_at else None,
             "sent_local": m.local.isoformat() if m.local else None, "sender": m.sender, "direction": m.direction,
             "kind": m.kind, "body": m.body[:2000], "lines": [m.line_start, m.line_end]}
            for m in shown
        ],
    }
