"""Render a frozen analysis snapshot into printable and offline files.

``render(data)`` takes ``SnapshotData`` (web/src/features/analysis/exports/types.ts) and returns
``[(name, media_type, bytes)]``:

- ``<kind>.pdf``: fpdf2 + DejaVuSans; landscape for matrices, diagrams and proof charts; stamped on every page;
  tables repeat their headings; legend, source index (S1… with paper locations in the chosen edition only) and
  authority index; page numbers. Diagram text never prints below 9 pt: a diagram goes on one A4 landscape page
  if it fits at 9 pt, else on one A3 landscape page, else in parts on A4 landscape pages ("Diagram n, part k of
  m"): bands of whole columns, a column taller than a page in sections, and a link to another part ending in a
  dashed stub label that names the far item and its part ("→ N12, part 3").
- ``<kind>.html``: the same content as one standalone printable page (inline CSS and inline SVG; no script, no
  external asset).
- ``diagram-<n>.svg``: one per relationship diagram or proof step, laid out by ``export_svg``, always whole and at
  full size (as is the HTML's inline copy).
- ``snapshot.json``: canonical JSON of ``data``.
- ``export.zip``: everything above + ``manifest.json`` (sha256/bytes) + ``verify_pack.py``.

Everything written comes from ``data`` plus fixed headings: nothing is looked up again. The bytes depend only on
``data`` (dates come from ``frozen_at``; the only producer/creator text is "Case Organizer"; ZIP entries are sorted
with fixed timestamps). Private-only material (gaps, review prompts, key events, worksheets) is never written for
a shareable audience even if it were present.
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile

from caseorg_legal.binders.export import VERIFY_PACK_PY

# Moved to modules of their own; still imported from here.
from .export_render_text import (  # noqa: F401
    KIND_LABELS,
    LANDSCAPE_KINDS,
    _dash,
    _diagram_specs,
    _diagram_title,
    _frozen,
    _frozen_text,
    _is_private,
    _kind_label,
    _matrix_rows,
    _meta_lines,
    _paper,
    _proof_rows,
    _refs,
    _source_cell,
    _stamp,
    _step_title,
    _version_location,
)
from .export_render_page import (  # noqa: F401
    PRODUCER,
    PT,
    _ExportPDF,
    _pdf_cover,
)
from .export_render_diagram import (  # noqa: F401
    A3_LANDSCAPE,
    A4_LANDSCAPE,
    MIN_DIAGRAM_PT,
    PARTS_KEY,
    PARTS_MORE,
    SMALL_NOTE,
    S_MAX,
    S_MIN,
    _part_line,
    _pdf_diagram,
    _pdf_scene,
    _pdf_shape,
    _shape_key,
)
from .export_render_pdf import (  # noqa: F401
    _pdf_body,
    _pdf_indexes,
    _proof_tables_pdf,
    render_pdf,
)
from .export_render_html import (  # noqa: F401
    HTML_CSS,
    _h,
    _html_table,
    _inline_svg,
    _svg_bytes,
    render_html,
)

MANIFEST_FORMAT = "case-organizer.analysis-export-manifest/1"
PRIVATE_ONLY_KINDS = {"key_events", "worksheet"}

MEDIA = {
    "pdf": "application/pdf",
    "html": "text/html; charset=utf-8",
    "svg": "image/svg+xml",
    "json": "application/json",
    "zip": "application/zip",
}

ALL_FORMATS = ("pdf", "html", "svg", "json", "zip")
SVG_KINDS = {"relationship", "proof"}


def formats_for(kind: str) -> tuple[str, ...]:
    """The file formats ``kind`` produces: an SVG only for relationship diagrams and proof charts."""
    return tuple(f for f in ALL_FORMATS if f != "svg" or kind in SVG_KINDS)


class RenderError(ValueError):
    """The snapshot data cannot be rendered for its audience (e.g. a private-only kind marked shareable)."""


# ---------------------------------------------------------------- JSON and ZIP


def canonical_json(data: dict) -> bytes:
    return (json.dumps(data, sort_keys=True, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def build_zip(files: dict[str, bytes], data: dict) -> bytes:
    """Deterministic ZIP: sorted entries, fixed timestamps, manifest.json and verify_pack.py included."""
    members = dict(files)
    members["verify_pack.py"] = VERIFY_PACK_PY.encode("utf-8")
    manifest = {
        "format": MANIFEST_FORMAT,
        "kind": data.get("kind"),
        "audience": data.get("audience"),
        "stamp": _stamp(data),
        "frozen_at": data.get("frozen_at"),
        "inputs_sha256": (data.get("revisions") or {}).get("inputs_sha256", ""),
        "files": {name: {"sha256": _sha(b), "bytes": len(b)} for name, b in sorted(members.items())},
    }
    members["manifest.json"] = (json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode(
        "utf-8")
    ts = _frozen(data)
    zip_dt = (max(1980, ts.year), ts.month, ts.day, ts.hour, ts.minute, ts.second)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name in sorted(members):
            info = zipfile.ZipInfo(filename=name, date_time=zip_dt)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o755 if name.endswith(".py") else 0o644) << 16
            info.create_system = 3
            zf.writestr(info, members[name])
    return buf.getvalue()


# ---------------------------------------------------------------- entry point


def render(data: dict, formats: list[str] | tuple[str, ...] | None = None) -> list[tuple[str, str, bytes]]:
    """Render every file for ``data``; ``formats`` limits the loose files (the ZIP always holds all of them)."""
    kind = data.get("kind")
    if kind not in KIND_LABELS:
        raise RenderError("Unknown export kind.")
    if data.get("audience") == "shareable" and kind in PRIVATE_ONLY_KINDS:
        raise RenderError("This kind of export is private work product and cannot be shareable.")
    wanted = set(formats or ALL_FORMATS)

    specs = _diagram_specs(data)
    stamp = _stamp(data)
    files: dict[str, tuple[str, bytes]] = {
        f"{kind}.pdf": (MEDIA["pdf"], render_pdf(data, specs)),
        f"{kind}.html": (MEDIA["html"], render_html(data, specs)),
        "snapshot.json": (MEDIA["json"], canonical_json(data)),
    }
    for sp in specs:
        files[sp["name"]] = (MEDIA["svg"], _svg_bytes(sp, stamp))

    fmt_of = {"pdf": "pdf", "html": "html", "svg": "svg", "json": "json"}
    out = [
        (name, media, content)
        for name, (media, content) in sorted(files.items())
        if fmt_of[name.rsplit(".", 1)[1]] in wanted
    ]
    if "zip" in wanted:
        out.append(("export.zip", MEDIA["zip"], build_zip({n: c for n, (_, c) in files.items()}, data)))
    return sorted(out, key=lambda f: f[0])
