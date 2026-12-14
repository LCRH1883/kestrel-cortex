"""Voice-note transcripts in the side-by-side timeline: under a message that sent a voice note (or a video), the
checked transcript of that file and its translation in the layer shown in that column.

Only for a column that shows a translation layer, and only what somebody checked: an unchecked or rejected
transcript is not here, and neither is a rejected translation. A transcript is its own entry beside the message
(``transcripts``), never part of the message's text or of its translation. The column's chat was resolved through
documents.scope and its layer only among that chat's layers in the proceeding asked for
(services/timeline_translations.py), so nothing of another chat or case is found. Nothing here writes.
"""

from __future__ import annotations

from ..models import ChatMessage, ChatTranslation, TranslationLayer
from . import timeline_translations, transcript_translations, transcripts, translations
from .timeline import Column, Key


def _translation(row, layer: TranslationLayer, label: str) -> dict | None:
    if row is None or row.status == ChatTranslation.Status.REJECTED:
        return None
    return {"id": row.id, "layer": layer.id, "target_language": layer.target_language, "text": row.text,
            "status": row.status, "status_label": row.get_status_display(),
            "method_label": translations.row_method_label(label, row), "note": "",
            "stale": transcript_translations.outdated(row)}


def for_rows(columns: list[Column], layers: dict[int, TranslationLayer],
             rows: list[tuple[Key, ChatMessage]]) -> dict[tuple[int, int], list[dict]]:
    """{(col, seq): the checked transcripts of the files that message sent, each with the chosen layer's
    translation or None} for the messages of one page."""
    out: dict[tuple[int, int], list[dict]] = {}
    for c in columns:
        layer = layers.get(c.col)
        if layer is None or c.run_id is None:
            continue
        seqs = {m.seq for key, m in rows if key[1] == c.col and m.media_refs}
        if not seqs:
            continue
        files = dict(transcripts.files(layer.proceeding, c.source, include_video=True).values_list("id", "name"))
        at = {media: seq for media, seq in transcripts.message_numbers(c.source, files, c.run_id).items() if seq in seqs}
        checked = transcript_translations.eligible(layer.proceeding, c.source, at) if at else []
        if not checked:
            continue
        made = transcript_translations.rows_for(layer, [t.id for t in checked])
        label = timeline_translations.layer_payload(layer)["method_label"]
        for t in checked:
            out.setdefault((c.col, at[t.media_id]), []).append({
                "id": t.id, "media": t.media_id, "name": files[t.media_id], "text": t.text, "language": t.language,
                "language_set": bool(t.asked_language),
                "model": t.model_name, "status": t.status, "status_label": t.get_status_display(),
                "corrected": t.text != t.machine_text,
                "decided_by": t.decided_by.get_username() if t.decided_by_id else None,
                "translation": _translation(made.get(t.id), layer, label),
            })
    return out
