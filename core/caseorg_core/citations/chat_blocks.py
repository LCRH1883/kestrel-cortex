"""Resolve chat passages within their pinned reading by stable message block key."""

from caseorg_core.extraction.models import SourceBlock


def blocks_by_key(anchor):
    keys = {segment.get("block_key") for segment in anchor.segments or []
            if isinstance(segment, dict) and isinstance(segment.get("block_key"), str)}
    return {block.block_key: block for block in SourceBlock.objects.filter(
        run_id=anchor.run_id, run__version_id=anchor.version_id, block_key__in=keys,
        block_type="chat_message", page__isnull=True,
    )}


def local_segments(segments, blocks):
    local = []
    for segment in segments or []:
        key = segment.get("block_key")
        block = blocks.get(key) if isinstance(key, str) else None
        local.append({**segment, "block_id": block.pk if block else None})
    return local


def without_local_ids(segments):
    return [{field: value for field, value in segment.items() if field != "block_id"}
            if isinstance(segment, dict) else segment for segment in segments or []]
