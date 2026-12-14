"""Inspect PDF grid lines in a standalone interpreter. Keep models and page text out of IPC."""

import hashlib
import json
import sys
from pathlib import Path

import pdfplumber
from pdfplumber import table, utils


def _ruled_tables(page, crop):
    """Apply pdfplumber's default line strategy with limits before expensive grid operations."""
    left, top, right, bottom = page.cropbox
    width, height = right - left, bottom - top
    area = page.crop((left + crop[0] * width, top + crop[1] * height,
                      left + crop[2] * width, top + crop[3] * height), strict=False)
    if len(area.edges) > 6000:
        raise ValueError("Page too complex")
    # A ruled grid drawn one rectangle per cell can have thousands of duplicate edges.
    # Budget the intersections after joining these segments, before building cells.
    edges = [e for e in utils.filter_edges(area.edges, min_length=0.5) if e["orientation"] in ("h", "v")]
    edges = table.merge_edges(edges, snap_x_tolerance=3, snap_y_tolerance=3,
                              join_x_tolerance=3, join_y_tolerance=3)
    edges = utils.filter_edges(edges, min_length=3)
    vertical = sum(e["orientation"] == "v" for e in edges)
    if vertical * (len(edges) - vertical) > 25000:
        raise ValueError("Too many potential intersections")
    intersections = table.edges_to_intersections(edges)
    if len(intersections) > 3000:
        raise ValueError("Too many intersections")
    boxes = table.intersections_to_cells(intersections)

    def normalized(box):
        x0, y0, x1, y1 = box
        return (max(crop[0], (x0 - left) / width), max(crop[1], (y0 - top) / height),
                min(crop[2], (x1 - left) / width), min(crop[3], (y1 - top) / height))

    for group in table.cells_to_tables(boxes):
        yield [normalized(box) for box in group]


def grids(path, pages, crop, manual):
    with pdfplumber.open(path, pages=pages) as document:
        for page in document.pages:
            groups = [] if manual else list(_ruled_tables(page, crop))
            yield page.page_number, list(page.cropbox), page.rotation, groups
            page.close()


def _matches(path, sha256):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == sha256


def _worker():
    path, sha256, pages, crop, manual = json.load(sys.stdin.buffer)
    path = Path(path)
    if not _matches(path, sha256):
        return "before"
    result = list(grids(path, pages, crop, manual))
    if not _matches(path, sha256):
        return "after"
    return result


if __name__ == "__main__":
    # Only fixed error codes leave the parser. PDF errors can contain document content.
    try:
        result = _worker()
    except FileNotFoundError:
        result = "missing"
    except OSError:
        result = "io"
    except Exception:
        result = "failed"
    sys.stdout.buffer.write(json.dumps(result, allow_nan=False).encode())
