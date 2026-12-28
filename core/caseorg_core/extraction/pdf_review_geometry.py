"""Translate bounded worker results into the displayed page's text and positions."""

import math

from . import pdf_vision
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
    observations = []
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
        disagreement = result.get("vision_sha256") and entry.get("disagreement") is True
        observations.append((text, box, score, polygon, disagreement, entry.get("original"), entry.get("alternative")))
    if result.get("vision_sha256"):
        observations = pdf_vision.ordered(observations)
    previous = None
    alternatives = {}
    for text, box, score, polygon, disagreement, original, alternative in observations:
        if previous:
            separated = box[1] - previous[3] > max(box[3] - box[1], previous[3] - previous[1])
            if result.get("vision_sha256"):
                # Tilted wide lines can have overlapping axis-aligned boxes.
                # Compare the actual leading edges of their quadrilaterals.
                last = lines[-1]["polygon"]
                height = max(last[3][1] - last[0][1], polygon[3][1] - polygon[0][1])
                separated = (separated or polygon[0][1] - last[3][1] > .5 * height
                             or pieces[-1].endswith((".", "?", "!", "。", "！", "？")))
            gap = "\n\n" if separated or box[1] < previous[3] - .005 else "\n"
            pieces.append(gap)
            offset += len(gap)
        end = offset + len(text)
        words.append([offset, end, *box])
        lines.append({"start": offset, "end": end, "score": score, "polygon": polygon,
                      "uncertain": bool(disagreement) or score < (.95 if any(ch.isnumeric() for ch in text) else .85)})
        # Keep rejected alternatives outside the line metadata saved with published readings.
        if (disagreement and result.get("note_model") and isinstance(alternative, str)
                and 0 < len(alternative) <= 500 and alternative.isprintable()):
            alternatives[str(len(lines) - 1)] = alternative
        if original and result.get("note_model"):
            lines[-1]["original"] = original
        pieces.append(text)
        offset = end
        previous = box
    if not lines:
        raise ReviewUnavailable("Alternate OCR did not find readable text on this page.")
    page = {"text": "".join(pieces), "words": words, "lines": lines, "promotable": True}
    if alternatives:
        page["alternatives"] = alternatives
    return page


def translate(engine, block, result):
    try:
        if not (block.page_width and block.page_height and len(block.text) <= MAX_TEXT):
            raise ValueError("No bounded page geometry")
        # Both engines normalize to the displayed crop after intrinsic PDF rotation.
        width, height = _number(result["width"]), _number(result["height"])
        if not (abs(width - block.page_width) < 2 and abs(height - block.page_height) < 2):
            raise ReviewUnavailable("The engine page geometry does not match the displayed PDF.")
        page_mode = engine == "ocr" and result.get("fullPage") is True and result.get("vision_sha256")
        if page_mode and result.get("lines") == []:
            mapped = {"text": "", "lines": [], "words": [], "promotable": False}
        else:
            mapped = _layout(block, result) if engine == "layout" else _ocr(result)
        if page_mode:
            mapped["cursive"] = result.get("cursive", "")
        if len(mapped["text"]) > MAX_TEXT:
            raise ValueError("Text exceeds the page limit")
        return mapped
    except (KeyError, AttributeError, TypeError, ValueError, OverflowError):
        raise ReviewUnavailable("The model returned invalid or incompatible page positions.") from None


def page_reading(result, transcript):
    """A reviewed page has one citation extent, never inferred word positions."""
    if "cursive" not in result or not result.get("vision_sha256"):
        raise ReviewUnavailable("Choose a whole-page OCR preview.")
    if (not isinstance(transcript, str) or len(transcript) > 12000 or not transcript.strip()
            or not transcript.replace("\n", "").isprintable()):
        raise ReviewUnavailable("Enter a readable transcript of at most 12000 characters.")
    page = {"text": transcript, "words": [[0, len(transcript), 0., 0., 1., 1.]],
            "page_level": True, "vision_sha256": result["vision_sha256"]}
    if result.get("note_model"):
        page["note_model"] = result["note_model"]
    if transcript != result["cursive"]:
        page["reviewed_from"] = result["cursive"]
    return page


def corrected(result, edits):
    """Apply reviewed line transcriptions without letting the client supply geometry or offsets."""
    lines = result.get("lines", [])
    if (not isinstance(edits, dict) or not lines or len(lines) != len(result["words"])
            or not edits.keys() <= {str(i) for i in range(len(lines))}):
        raise ReviewUnavailable("Choose existing OCR lines to correct.")
    parts, updated, words = [], [], []
    previous = offset = 0
    for index, (line, word) in enumerate(zip(lines, result["words"], strict=True)):
        start, end = line["start"], line["end"]
        gap = result["text"][previous:start]
        old = result["text"][start:end]
        new = edits.get(str(index), old)
        if not isinstance(new, str) or not new.strip() or not new.isprintable() or len(new) > 1000:
            raise ReviewUnavailable("Each correction must be one nonempty line of at most 1000 characters.")
        offset += len(gap)
        entry = dict(line, start=offset, end=offset + len(new))
        if new != old:
            entry.update(reviewed_from=line.get("reviewed_from", old), uncertain=True)
        updated.append(entry)
        words.append([offset, entry["end"], *word[2:]])
        parts.extend([gap, new])
        previous, offset = end, entry["end"]
    if offset > MAX_TEXT:
        raise ReviewUnavailable("Corrected text exceeds the page limit.")
    return dict(result, lines=updated, words=words, text="".join(parts))


def retain_reviewed_lines(block, result):
    """Carry forward a confirmed correction only for the same line on the current displayed page."""
    previous = block.geometry.get("pdf_review", {}).get("lines", [])
    candidates = {}
    for prior in previous:
        before = prior.get("reviewed_from")
        if not before:
            continue
        matches = [
            i for i, line in enumerate(result["lines"])
            if result["text"][line["start"]:line["end"]] == before
            and line["polygon"] == prior["polygon"]
        ]
        if len(matches) == 1:
            candidates.setdefault(matches[0], []).append(prior)
    # Require a unique match in both readings. Two earlier corrections can
    # otherwise overwrite each other when a duplicated line disappears.
    pairs = {i: rows[0] for i, rows in candidates.items() if len(rows) == 1}
    if not pairs:
        return result
    edits = {str(i): block.text[row["start"]:row["end"]] for i, row in pairs.items()}
    retained = corrected(result, edits)
    if "tokens" in result and any("verified_word" in row for row in pairs.values()):
        from . import pdf_scan

        retained["previously_verified"] = pdf_scan.previous_verifications(block, retained, pairs)
    return retained


def remap_marks(geometry, old, new):
    """Carry offsets only across unchanged, uniquely identifiable marked lines."""
    marks = geometry.get("marks")
    if old == new or not marks or not any(marks.values()):
        return geometry

    def unique_lines(text):
        offsets = {}
        start = 0
        for line in text.split("\n"):
            offsets[line] = None if line in offsets else start
            start += len(line) + 1
        return offsets

    before, after = unique_lines(old), unique_lines(new)
    moved = {}
    for kind, spans in marks.items():
        ranges = []
        for start, end in spans:
            left = old.rfind("\n", 0, start) + 1
            right = old.find("\n", end)
            line = old[left:right if right >= 0 else len(old)]
            # A single confirmed strike can span multiple lines. Match every line
            # independently and require them to remain contiguous and in order.
            target = None
            for part in line.split("\n"):
                offset = after.get(part)
                if (not 0 <= start < end <= len(old) or before.get(part) != left or offset is None
                        or (target is not None and offset != left + target)):
                    raise ReviewUnavailable(
                        "A struck or underlined line changed or is repeated. Keep the original reading "
                        "or restore the marked line before publishing."
                    )
                target = offset - left
                left += len(part) + 1
            ranges.append([start + target, end + target])
        moved[kind] = sorted(ranges)
    return {**geometry, "marks": moved}
