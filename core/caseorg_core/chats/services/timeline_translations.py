"""Translation layers in the side-by-side timeline (plan §8): under each message of a column, the text its chosen
layer has for it.

A layer is only ever looked up among the layers of that column's own chat in the proceeding asked for, and the
column's chat was itself resolved through documents.scope. A layer of another chat, of another proceeding or of a
chat this proceeding can't see is therefore not found, and the column is answered as if no layer had been chosen.
The original message is always in the answer; the translation is an addition beside it. Nothing here writes.
"""

from __future__ import annotations

from ..models import ChatMessage, TranslationLayer
from . import translations, visible
from .timeline import Column, Key


class BadLayers(ValueError):
    pass


def parse(raw: str | None, columns: int) -> list[int | None]:
    """``layers=12,,7``: one layer id per column in column order; empty or 0 = no translation in that column."""
    parts = [p.strip() for p in (raw or "").split(",")] if raw else []
    if len(parts) > columns:
        raise BadLayers("layers names more columns than sources.")
    if any(p and not (p.isascii() and p.isdecimal() and len(p) <= 12) for p in parts):
        raise BadLayers("layers must be layer numbers separated by commas.")
    ids = [int(p) if p else None for p in parts]
    return [i or None for i in ids] + [None] * (columns - len(ids))


def offered(proceeding, columns: list[Column]) -> dict[int, list[TranslationLayer]]:
    """Per column, the layers of its chat that can be shown (in use, this proceeding)."""
    by_source = {c.source.id: c.col for c in columns}
    out: dict[int, list[TranslationLayer]] = {c.col: [] for c in columns}
    layers = (visible.layers(proceeding).filter(source_id__in=by_source,
                                              status=TranslationLayer.Status.ACTIVE)
              .select_related("ai_profile").prefetch_related("jobs").order_by("target_language", "id"))
    for layer in layers:
        out[by_source[layer.source_id]].append(layer)
    return out


def chosen(proceeding, columns: list[Column], ids: list[int | None]) -> dict[int, TranslationLayer]:
    """The layer shown in each column: only one that belongs to that column's chat in this proceeding."""
    out: dict[int, TranslationLayer] = {}
    for c, layer_id in zip(columns, ids, strict=True):
        if layer_id is None:
            continue
        layer = (visible.layers(proceeding).filter(id=layer_id, source=c.source)
                 .prefetch_related("jobs").first())
        if layer is not None:
            out[c.col] = layer
    return out


def layer_payload(layer: TranslationLayer) -> dict:
    imported = translations.origin(layer)
    return {"id": layer.id, "target_language": layer.target_language, "method": layer.method,
            "method_label": translations.method_label(layer, imported),
            "imported_from": None if imported is None else imported["name"]}


def for_rows(columns: list[Column], layers: dict[int, TranslationLayer],
             rows: list[tuple[Key, ChatMessage]]) -> dict[tuple[int, int], dict]:
    """{(col, seq): the chosen layer's translation of that message} for the messages of one page."""
    out: dict[tuple[int, int], dict] = {}
    for c in columns:
        layer = layers.get(c.col)
        if layer is None or c.run_id is None:
            continue
        pairs = [(m.seq, m.raw_sha256) for key, m in rows if key[1] == c.col]
        label = layer_payload(layer)["method_label"] if pairs else ""
        for seq, t in translations.match(layer, c.run_id, pairs).items():
            file = translations.source_file(t)
            out[(c.col, seq)] = {
                "id": t.id, "layer": layer.id, "target_language": layer.target_language, "text": t.text,
                "status": t.status, "status_label": t.get_status_display(),
                "method_label": translations.row_method_label(label, t),
                "note": f"{translations.IMPORT_PREFIX}{file['name']} ({file['evidence']})" if file else "",
            }
    return out
