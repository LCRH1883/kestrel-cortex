"""Keep chat passage block references local while accepting existing sync records."""

from caseorg_core.documents.models import DocumentVersion
from caseorg_core.sync import applier

from . import chat_blocks
from .models import Anchor


def receive(pk, values):
    anchor = Anchor(**values)
    if anchor.kind != Anchor.Kind.TEXT or not anchor.version_id or anchor.version.kind != DocumentVersion.Kind.CHAT:
        return False
    segments = anchor.segments
    if not isinstance(segments, list) or not all(isinstance(segment, dict) for segment in segments):
        raise applier.Alarm(["segments"])
    local = chat_blocks.local_segments(segments, chat_blocks.blocks_by_key(anchor))
    if pk is not None:
        current = Anchor.objects.values_list("segments", flat=True).get(pk=pk)
        if chat_blocks.without_local_ids(current) == chat_blocks.without_local_ids(segments):
            # The location is unchanged. Fill local IDs on replay after older imports or late blocks.
            if local != current and all(segment["block_id"] is not None for segment in local):
                Anchor.objects.filter(pk=pk).update(segments=local)
            values.pop("segments", None)
            return True
    values["segments"] = local
    return True
