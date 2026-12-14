"""Listing the files of a chat export (queue task, run after a chat is read, or asked for by hand).

Each file gets one ``ChatMediaFile`` row: where it sits, its size, what its content is and its sha256, computed
while the member is streamed. Nothing is unpacked. Running it again adds only what is missing, so a retried or
interrupted run replays; a long export is worked through in several queue tasks, each within the queue's time
limit. When the list is complete the files are linked to the messages that sent them (``media_links``).
"""

from __future__ import annotations

import logging
import time

from django.db import transaction
from django.utils import timezone
from django_q.tasks import async_task

from ..models import ChatMediaFile, ChatMediaIndex, ChatSource
from . import media_files, media_links
from .media_files import MediaError, MemberRefused

log = logging.getLogger(__name__)

BUDGET_S = 300  # no new file after this long in one task; the rest goes to a follow-up task
MAX_SKIPPED = 500
TASK = "caseorg_core.chats.services.media_index.run"
clock = time.monotonic
Status = ChatMediaIndex.Status


def queue(source: ChatSource) -> None:
    """Queue the listing once the surrounding transaction commits."""
    source_id = source.id
    ChatMediaIndex.objects.get_or_create(source=source)
    transaction.on_commit(lambda: _enqueue(source_id))


def _enqueue(source_id: int) -> None:
    async_task(TASK, source_id, task_name=f"chat-media-{source_id}-{int(time.time())}")


def run(source_id: int, budget_s: float = BUDGET_S) -> str:
    source = ChatSource.objects.select_related("version__blob").get(id=source_id)
    index, _ = ChatMediaIndex.objects.get_or_create(source=source)
    _set(index, status=Status.RUNNING, detail="", started_at=timezone.now(), finished_at=None)
    try:
        if media_files.is_zip(source):
            more = _index_zip(source, index, clock() + budget_s)
        else:
            more = _index_folder(source, index)
    except MediaError as exc:
        _set(index, status=Status.REFUSED, detail=str(exc)[:300], finished_at=timezone.now())
        return "refused"
    except Exception as exc:  # noqa: BLE001 - recorded for the user, then swallowed
        log.exception("Media listing for chat %s failed", source_id)
        _set(index, status=Status.FAILED, finished_at=timezone.now(),
             detail=f"Unexpected error ({type(exc).__name__}); see the worker log for chat {source_id}")
        return "failed"
    if more:
        _set(index, status=Status.PENDING)
        _enqueue(source_id)
        return "continuing"
    media_links.relink(source)
    _set(index, status=Status.DONE, finished_at=timezone.now())
    return "done"


def _set(index: ChatMediaIndex, **fields) -> None:
    for k, v in fields.items():
        setattr(index, k, v)
    index.save(update_fields=[*fields, "updated_at"])


def _index_zip(source: ChatSource, index: ChatMediaIndex, deadline: float) -> bool:
    """True when the time ran out and files are left for a follow-up task."""
    if not source.member_name:
        raise MediaError("The chat has not been read yet; its files are listed once it is")
    with media_files.open_zip(source) as z:
        infos, skipped = media_files.members(z, source.member_name)
        known = set(ChatMediaFile.objects.filter(source=source).values_list("path_sha256", flat=True))
        _set(index, entries=len(infos) + len(skipped), skipped=skipped[:MAX_SKIPPED])
        for info in infos:
            key = media_files.path_key(info.filename)
            if key in known:
                continue
            if clock() > deadline:
                _set(index, skipped=skipped[:MAX_SKIPPED])
                return True
            try:
                facts = media_files.read_member(z, info)
            except MemberRefused as exc:
                skipped.append({"path": info.filename[:500], "reason": str(exc)})
                continue
            ChatMediaFile.objects.get_or_create(source=source, path_sha256=key, defaults={
                "path": info.filename, "name": media_files.base_name(info.filename), "size": facts.size,
                "kind": facts.kind, "media_type": facts.media_type, "sha256": facts.sha256,
            })
        _set(index, skipped=skipped[:MAX_SKIPPED])
    return False


def _index_folder(source: ChatSource, index: ChatMediaIndex) -> bool:
    """An export folder: every file beside the chat is already an item of its own, so it is listed as added."""
    links = list(media_files.companion_links(source))
    for link in links:
        path = link.locator
        facts = media_files.blob_facts(link.child_version.blob, link.filename or path)
        ChatMediaFile.objects.get_or_create(source=source, path_sha256=media_files.path_key(path), defaults={
            "path": path, "name": (link.filename or path)[:255], "size": facts.size, "kind": facts.kind,
            "media_type": facts.media_type, "sha256": facts.sha256, "added_item": link.child_item,
        })
    _set(index, entries=len(links), skipped=[])
    return False
