"""Translate bounded worker results into the displayed page's text and positions."""

import math

from .pdf_review_runtime import ReviewUnavailable

MAX_REGIONS = 500
MAX_WORDS = 5000
MAX_TEXT = 60_000


def _number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("Expected a finite number")
    return value


def _rows(value, limit):
    if not isinstance(value, list) or len(value) > limit:
        raise ValueError("Invalid or oversized result list")
    return value


def _position(value):
    value = _number(value)
    if not -0.01 <= value <= 1.01:
        raise ValueError("Position is outside the displayed page")
    return max(0, min(1, value))


def _box(value):
    left, top, right, bottom = map(_position, _rows(value, 4))
    if left >= right or top >= bottom:
        raise ValueError("Empty box")
    return [left, top, right, bottom]


def _contains(box, word, epsilon=0.0):
    x, y = (word[2] + word[4]) / 2, (word[3] + word[5]) / 2
    return box[0] - epsilon <= x < box[2] + epsilon and box[1] - epsilon <= y < box[3] + epsilon


def _area(box):
    return (box[2] - box[0]) * (box[3] - box[1])


def _cell(cell):
    row, col, rows, cols = (cell[key] for key in ("row", "column", "row_span", "column_span"))
    if any(type(x) is not int for x in (row, col, rows, cols)) or not (
        0 <= row < row + rows <= 128 and 0 <= col < col + cols <= 128
    ):
        raise ValueError("Invalid table span")
    return {"box": _box(cell["box"]), "row": row, "column": col, "row_span": rows, "column_span": cols}


def _layout(block, result):
    regions = []
    words = _rows(block.words, MAX_WORDS)
    previous = 0
    for start, end, *box in words:
        if (type(start) is not int or type(end) is not int or not previous <= start < end <= len(block.text)
                or block.text[previous:start].strip()):
            raise ValueError("Invalid reading word offsets")
        _box(box)
        previous = end
    if not words or block.text[previous:].strip():
        raise ReviewUnavailable("There is no complete text layer to reorder. Try alternate OCR.")
    for entry in _rows(result["regions"], MAX_REGIONS):
        label = entry["label"]
        if not isinstance(label, str) or not label.isascii() or not label.replace("_", "").isalnum() or len(label) > 32:
            raise ValueError("Invalid region type")
        cells = sorted((_cell(cell) for cell in _rows(entry.get("cells", []), MAX_REGIONS)),
                       key=lambda cell: (cell["row"], cell["column"]))
        regions.append({"label": label, "box": _box(entry["box"]), "cells": cells, "words": []})
    if not regions:
        raise ReviewUnavailable("The layout model did not find any regions.")
    unmatched = []
    for word in words:
        matches = [region for region in regions if region["label"] != "picture" and _contains(region["box"], word, .008)]
        if matches:
            region = min(matches, key=lambda row: _area(row["box"]))
            region["words"].append(word)
        else:
            unmatched.append(word)

    pieces = []
    mapped = []
    offset = 0

    def append(group, separation):
        nonlocal offset
        if not group:
            return ""
        previous = group[0][0]
        if pieces:
            pieces.append(separation)
            offset += len(separation)
        first_piece = len(pieces)
        first = True
        for start, end, *coords in group:
            if not first:
                separator = "\n" if "\n" in block.text[previous:start] else " "
                pieces.append(separator)
                offset += len(separator)
            token = block.text[start:end]
            pieces.append(token)
            mapped.append([offset, offset + len(token), *coords])
            offset += len(token)
            previous = end
            first = False
        return "".join(pieces[first_piece:])

    missing_cells = 0
    for region in regions:
        group = region.pop("words")
        if not region["cells"]:
            append(group, "\n\n")
            continue
        buckets = [[] for _ in region["cells"]]
        outside = []
        for word in group:
            candidates = [i for i, cell in enumerate(region["cells"]) if _contains(cell["box"], word)]
            if len(candidates) == 1:
                buckets[candidates[0]].append(word)
            else:
                outside.append(word)
        separator = "\n\n"
        for cell, contents in zip(region["cells"], buckets, strict=True):
            cell["text"] = append(contents, separator)
            if contents:
                separator = "\n"
        missing_cells += len(outside)
        append(outside, separator)
    append(unmatched, "\n\n")
    missing = len(unmatched) + missing_cells
    return {"text": "".join(pieces), "words": mapped, "regions": regions, "unmatched": missing,
            "promotable": missing == 0}


def _ocr(result):
    lines = []
    words = []
    pieces = []
    offset = 0
    for entry in _rows(result["lines"], MAX_REGIONS):
        text = entry["text"]
        if not isinstance(text, str) or not text.strip() or not text.isprintable() or len(text) > 1000:
            raise ValueError("Unusable OCR text")
        polygon = [list(map(_position, _rows(point, 2))) for point in _rows(entry["polygon"], 4)]
        if len(polygon) != 4 or any(len(point) != 2 for point in polygon):
            raise ValueError("Expected four polygon corners")
        xs, ys = zip(*polygon, strict=True)
        box = _box([min(xs), min(ys), max(xs), max(ys)])
        score = _number(entry["confidence"])
        if not 0 <= score <= 1:
            raise ValueError("Invalid OCR confidence")
        end = offset + len(text)
        words.append([offset, end, *box])
        lines.append({"start": offset, "end": end, "score": score, "polygon": polygon,
                      "uncertain": score < (.95 if any(ch.isnumeric() for ch in text) else .85)})
        pieces.append(text)
        offset = end + 1
    if not lines:
        raise ReviewUnavailable("Alternate OCR did not find readable text on this page.")
    return {"text": "\n".join(pieces), "words": words, "lines": lines, "promotable": True}


def translate(engine, block, result):
    try:
        if not (block.page_width and block.page_height and len(block.text) <= MAX_TEXT):
            raise ValueError("No bounded page geometry")
        # Both engines normalize to the displayed crop after intrinsic PDF rotation.
        width, height = _number(result["width"]), _number(result["height"])
        if not (abs(width - block.page_width) < 2 and abs(height - block.page_height) < 2):
            raise ReviewUnavailable("The engine page geometry does not match the displayed PDF.")
        mapped = _layout(block, result) if engine == "layout" else _ocr(result)
        if len(mapped["text"]) > MAX_TEXT:
            raise ValueError("Text exceeds the page limit")
        return mapped
    except (KeyError, AttributeError, TypeError, ValueError, OverflowError):
        raise ReviewUnavailable("The model returned invalid or incompatible page positions.") from None
