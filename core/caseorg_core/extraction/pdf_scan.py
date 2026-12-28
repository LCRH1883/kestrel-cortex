"""Convert a full-page reading to an unpublished review. Only selected marks can be applied."""

from bisect import bisect_left
from collections import Counter
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from PIL import Image

from caseorg_core.ai.services import landlock_exec
from caseorg_core.platform import document_intelligence as rollout, tools

from . import page_ocr, pdf_review_runtime as runtime

RENDER = Path(__file__).with_name("pdf_scan_render.py").resolve()


def available():
    try:
        if (sys.platform == "darwin" and runtime.SANDBOX.is_file() or landlock_exec.abi_version() >= 1):
            return page_ocr.installed() if tools.find("tesseract") else None
    except ValueError:
        pass
    return None


def sandbox(args, work):
    program = Path(args[0]).resolve()
    tess = Path(tools.require("tesseract")).resolve()
    if sys.platform == "linux":
        rules = ["rx:/usr", "rx:/lib", "rx:/lib64", "ro:/etc/ld.so.cache", "dev:/dev/null",
                 f"rx:{program}", f"rx:{tess}", f"rw:{work}"]
        return [sys.executable, "-I", "-B", landlock_exec.__file__,
                *(v for rule in rules for v in ("--allow", rule)), "--", *args]
    # Only the renderer needs Python. The recognizer sees its own executable and the tool bundle.
    profile = runtime.PROFILE.replace('(literal (param "WORKER"))', '(literal (param "WORKER")) (literal (param "ENTRY"))')
    params = {"ENTRY": program, "INTERPRETER": tess, "PYTHON": Path(sys.base_prefix).resolve(),
              "VENV": tess.parent.parent, "MODELS": Path(os.getenv("TESSDATA_PREFIX", tess.parent.parent / "share/tessdata")).resolve(),
              "WORKER": RENDER, "WORK": Path(work).resolve()}
    return [runtime.SANDBOX, "-p", profile, *(v for k, value in params.items() for v in ("-D", f"{k}={value}")), *args]


def read(page, *, region=None, language="en+ko", neighbours=()):
    try:
        with tempfile.TemporaryDirectory(prefix="render-") as work:
            script = Path(work) / RENDER.name
            shutil.copyfile(RENDER, script)
            args = sandbox([sys.executable, "-I", "-B", script], work)
            response = subprocess.run(args, input=page, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                      cwd=work, env={"HOME": work, "TMPDIR": work}, timeout=20, check=True)
        header, data = response.stdout.split(b"\n", 1)
        width, height, w, h, dpi = json.loads(header)
        if len(data) != w*h*3 or not 0 < w*h <= 16_000_000:
            raise ValueError
        image = Image.frombytes("RGB", (w, h), data)
        crop = target = None
        if region:
            # Scan polygons come from integer pixels on this same render.
            def pixels(box):
                left, top, right, bottom = box
                return round(left*w), round(top*h), round(right*w), round(bottom*h)

            target = pixels(region)
            crop = page_ocr.line_crop(image.size, target, map(pixels, neighbours), padding=8)
        tables = rollout.enabled(rollout.Feature.TABLES)
        fields = rollout.enabled(rollout.Feature.FACT_EXTRACTION)
        result = page_ocr.recognize(image, program=tools.require("tesseract"), dpi=dpi,
                                    fields=not crop and (tables or fields),
                                    timeout=70, region=crop, line_box=target, sandbox=sandbox, language=language,
                                    clean=bool(crop and dpi == 300))
        if crop and not result["lines"]:
            return {"width": width, "height": height, "lines": [], "tokens": [], "suggestion": ""}
        if not tables:
            result.pop("tables", None)
        if not fields:
            result.pop("fields", None)
        reading = translate(result, width, height, w, h)
        if crop:
            reading["suggestion"] = page_ocr.line_suggestion(result)
        return reading
    except (OSError, ValueError, TypeError, KeyError, IndexError, subprocess.SubprocessError, tools.ToolMissing) as exc:
        raise runtime.ReviewUnavailable("The local scan could not be read. Check the worker and both language files.") from exc


def translate(result, width, height, w, h):
    def box(words):
        x, y, r, b = page_ocr.bounds(words)
        return [x/w, y/h, r/w, b/h]

    lines = []
    for row in result["lines"]:
        x, y, r, b = box(row["words"])
        lines.append({"text": row["text"], "polygon": [[x, y], [r, y], [r, b], [x, b]],
                      "confidence": row["confidence"] or 0})
    regions = []
    for table in result.get("tables", []):
        cells = []
        for cell in table:
            words = [result["words"][i] for i in cell["words"]]
            cells.append({**cell, "box": box(words), "text": " ".join(word["text"] for word in words)})
        if cells:
            regions.append({"label": "table", "box": box([result["words"][i] for c in cells for i in c["words"]]),
                            "cells": cells})
    fields = []
    for item in result.get("fields", []):
        words = [result["words"][i] for i in item["words"]]
        if words:
            fields.append({**item, "box": box(words)})
    return {"width": width, "height": height, "lines": lines, "regions": regions, "fields": fields,
            "tokens": [[{**token, "box": box([token])} for token in row["words"]] for row in result["lines"]],
            "reader": {"page_ocr": os.environ["CASEORG_PAGE_OCR_SHA256"], "tesseract": result["engine"],
                       "models": result["fingerprint"]}}


def _token_key(text):
    # A drawn line can turn the dot after a paragraph number into a dash.
    return text[:-1] if re.fullmatch(r"[0-9]+[.-]", text) else text


def _reviewed_positions(text, tokens):
    """Anchor edited tokens from either edge. Never search for a moved word by value alone."""
    words = list(re.finditer(r"\S+", text))
    old = [_token_key(token["text"]) for token in tokens]
    new = [_token_key(word.group()) for word in words]
    if old == new:
        return [word.span() for word in words]
    source_counts, edited_counts = Counter(old), Counter(new)
    positions = [None] * len(old)
    for direction in (1, -1):
        for i in range(min(len(old), len(new))):
            at = i if direction == 1 else -1 - i
            if old[at] != new[at]:
                break
            if source_counts[old[at]] == edited_counts[new[at]] == 1:
                positions[at] = words[at].span()
    return positions


def remap_line_edits(geometry, old, new, lines=()):
    """For a matching preview, line edits preserve line order and cannot add newlines."""
    marks = geometry.get("marks")
    if not marks or not any(marks.values()) or old == new:
        return geometry
    before, after = old.split("\n"), new.split("\n")
    if len(before) != len(after):
        raise runtime.ReviewUnavailable("The marked page changed. Review the original lines again.")
    old_counts, new_counts = Counter(before), Counter(after)
    offsets = {}
    # OCR can insert blank separators. Only actual OCR rows have editable inputs.
    rows = {line["start"]: i for i, line in enumerate(lines)}
    locations = {}
    left = right = 0
    for original, edited in zip(before, after, strict=True):
        if right in rows:
            locations[left] = rows[right]
        if original == edited and old_counts[original] == new_counts[edited] == 1:
            offsets.update((left + i, right + i) for i in range(len(original)))
        elif old_counts[original] == new_counts[edited] == 1:
            words = list(re.finditer(r"\S+", original))
            positions = _reviewed_positions(edited, [{"text": word.group()} for word in words])
            for word, span in zip(words, positions, strict=True):
                if span and word.group() == edited[slice(*span)]:
                    offsets.update((left + word.start() + i, right + span[0] + i)
                                   for i in range(len(word.group())))
        left += len(original) + 1
        right += len(edited) + 1

    moved = {}
    for kind, ranges in marks.items():
        moved[kind] = []
        for start, end in ranges:
            first, last = offsets.get(start), offsets.get(end - 1)
            # A merged mark may span several lines. Both ends must be anchored
            # and every character in between must still be the original text.
            if (first is None or last is None or first > last
                    or old[start:end] != new[first:last + 1]):
                message = "A struck or underlined word changed or is ambiguous. Restore the marked text before publishing."
                # A correction outside the strike can touch the first line too.
                # Prefer a lost endpoint, then the first differing line inside the mark.
                at = start
                if first is not None and last is None:
                    at = end - 1
                elif first is not None and last is not None:
                    for prior, current in zip(old[start:end].split("\n"), new[first:last + 1].split("\n")):
                        if prior != current:
                            break
                        at += len(prior) + 1
                row = locations.get(old.rfind("\n", 0, at) + 1)
                if row is not None:
                    raise runtime.ReviewLineIssue(message, row)
                raise runtime.ReviewUnavailable(message)
            moved[kind].append([first, last + 1])
    return {**geometry, "marks": moved}


def apply_marks(page, choices):
    """Only use server-generated token positions. Reject edits that invalidate word alignment."""
    if not isinstance(choices, list) or len(choices) > 5000:
        raise runtime.ReviewUnavailable("Choose marks from this preview.")
    accepted = {"struck": [], "underlined": []}
    positions = {}
    for index in choices:
        if type(index) is not int or not 0 <= index < len(page["suggestions"]):
            raise runtime.ReviewUnavailable("Choose marks from this preview.")
        hint = page["suggestions"][index]
        line = page["lines"][hint["line"]]
        row = hint["line"]
        if row not in positions:
            positions[row] = _reviewed_positions(page["text"][line["start"]:line["end"]], page["tokens"][row])
        span = positions[row][hint["word"]]
        if span is None:
            raise runtime.ReviewLineIssue("The marked word changed or is ambiguous. Check the scan.", row)
        accepted[hint["kind"]].append([line["start"] + offset for offset in span])
    return accepted


def check_mark_conflicts(page, merged):
    """Check every selection against the sorted, disjoint ranges of the opposite kind."""
    def overlaps(kind, start, end):
        spans = merged[kind]
        i = bisect_left(spans, end, key=lambda span: span[0])
        return i > 0 and spans[i - 1][1] > start

    if not any(overlaps("underlined", a, b) for a, b in merged["struck"]):
        return
    conflicts = set()
    for kind, opposite in (("struck", "underlined"), ("underlined", "struck")):
        for index, (start, end) in zip(page["selected"][kind], page["accepted"][kind], strict=True):
            if overlaps(opposite, start, end):
                conflicts.add(index)
    if not conflicts:
        raise runtime.ReviewUnavailable("The stored markings overlap. Check the original scan.")
    # Suggestion IDs are assigned in line and word order, independent of click order.
    ordered = sorted(conflicts)
    message = ("The selected mark overlaps a different mark. Clear the selection and check the scan."
               if len(ordered) == 1 else f"{len(ordered)} selections conflict with other markings on this page.")
    raise runtime.ReviewLineIssue(message, page["suggestions"][ordered[0]]["line"], suggestions=ordered)


def _confirmed_positions(text, tokens, index):
    """One unique replacement can reuse its original scan box after explicit verification."""
    words = list(re.finditer(r"\S+", text))
    before = [token["text"] for token in tokens]
    after = [word.group() for word in words]
    if (type(index) is not int or not 0 <= index < len(tokens) or len(before) != len(after)
            or [i for i, (a, b) in enumerate(zip(before, after)) if a != b] != [index]
            or before.count(before[index]) != 1 or after.count(after[index]) != 1):
        raise runtime.ReviewUnavailable("Check the corrected word and its position against the scan again.")
    return [word.span() for word in words]


def previous_verifications(block, page, pairs):
    """Offer prior confirmations only when every word still occupies the same box."""
    stored = {(a, b): box for a, b, *box in block.words or []}
    verified = {}
    for i, prior in pairs.items():
        if "verified_word" not in prior:
            continue
        index = prior["verified_word"]
        tokens = page["tokens"][i]
        start = prior["start"]
        try:
            spans = _confirmed_positions(block.text[start:prior["end"]], tokens, index)
        except runtime.ReviewUnavailable:
            continue
        if all(stored.get((start + a, start + b)) == token["box"]
               for (a, b), token in zip(spans, tokens, strict=True)):
            verified[str(i)] = index
    return verified


def word_boxes(page, verified_words=None):
    verified = {} if verified_words is None else verified_words
    if not isinstance(verified, dict) or not verified.keys() <= {
        str(i) for i, line in enumerate(page["lines"]) if "reviewed_from" in line
    }:
        raise runtime.ReviewUnavailable("Choose corrected lines from this scan.")
    boxes = []
    rows = zip(page["lines"], page["words"], page["tokens"], strict=True)
    for i, (line, extent, tokens) in enumerate(rows):
        if "reviewed_from" in line:
            text = page["text"][line["start"]:line["end"]]
            if str(i) in verified:
                positions = _confirmed_positions(text, tokens, verified[str(i)])
                line["verified_word"] = verified[str(i)]
            else:
                positions = _reviewed_positions(text, tokens)
            # Spacing and numeric punctuation leave the original token boxes usable.
            if len(text.split()) == len(tokens) and all(positions):
                boxes.extend([line["start"] + start, line["start"] + end, *token["box"]]
                             for (start, end), token in zip(positions, tokens, strict=True))
            else:
                boxes.append(extent)
            continue
        offset = line["start"]
        for item in tokens:
            end = offset + len(item["text"])
            boxes.append([offset, end, *item["box"]])
            offset = end + 1
    return boxes


def reviewed_regions(page):
    """Keep cell locations. Do not assign edited text to a cell by guessing its boundaries."""
    regions = page.get("regions", [])
    if not regions:
        return []
    # Cell indices refer to the worker's original flattened token list, not the
    # published word boxes (which may collapse an edited line to one box).
    stable = set()
    offset = 0
    for line, tokens in zip(page["lines"], page["tokens"], strict=True):
        text = page["text"][line["start"]:line["end"]]
        if len(text.split()) == len(tokens):
            for i, span in enumerate(_reviewed_positions(text, tokens)):
                if span and text[slice(*span)] == tokens[i]["text"]:
                    stable.add(offset + i)
        offset += len(tokens)

    def checked(cell):
        result = dict(cell)
        indices = result.pop("words", None)
        if not indices or not all(type(i) is int and i in stable for i in indices):
            result.update(text="", needs_review=True)
        return result

    return [{**region, "cells": [checked(cell) for cell in region["cells"]]} for region in regions]
