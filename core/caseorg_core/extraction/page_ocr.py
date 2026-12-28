"""Pinned offline page recognizer. The caller owns authorization, rendering and persistence."""

import hashlib
import json
import math
import os
import shutil
import signal
import subprocess
import tempfile
from itertools import groupby
from pathlib import Path


LINE_LANGUAGES = ("en+ko", "ko", "en")


def installed():
    path = os.getenv("CASEORG_PAGE_OCR")
    if not path:
        return None
    binary = Path(path)
    try:
        if (binary.is_absolute() and binary.is_file() and os.access(binary, os.X_OK)
                and binary.stat().st_size <= 128 * 1024**2):
            with binary.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() == os.getenv("CASEORG_PAGE_OCR_SHA256"):
                    return binary
    except OSError:
        pass
    raise ValueError("Invalid page recognizer installation")


def line_crop(size, target, neighbours, *, padding):
    """Add context around a pixel rectangle without extending into nearby lines."""
    width, height = size
    x, y, r, b = target
    if not (0 <= x < r <= width and 0 <= y < b <= height and padding >= 0):
        raise ValueError("Invalid line bounds")
    left, top = max(0, x - padding), max(0, y - padding)
    right, bottom = min(width, r + padding), min(height, b + padding)
    for x0, y0, x1, y1 in neighbours:
        # Test against the original padded area so the result is independent
        # of reading order. Never cut into the target, even for overlapping boxes.
        if x1 <= x - padding or x0 >= r + padding or y1 <= y - padding or y0 >= b + padding:
            continue
        if y1 <= y:
            top = max(top, y1)
        elif y0 >= b:
            bottom = min(bottom, y0)
        elif x1 <= x:
            left = max(left, x1)
        elif x0 >= r:
            right = min(right, x0)
        else:
            # The two boxes already overlap. Drop only margins crossed by
            # the neighbour, keeping every pixel of the selected line.
            if x0 < x:
                left = x
            if x1 > r:
                right = r
            if y0 < y:
                top = y
            if y1 > b:
                bottom = b
    return left, top, right, bottom


def recognize(image, *, program=None, dpi=144, region=None, fields=False, timeout=12, clean=False, sandbox=None,
              language="en+ko", line_box=None):
    """Return word and line boxes in original image pixels, including for regional retries."""
    if language not in LINE_LANGUAGES or (language != "en+ko" and not region):
        raise ValueError("Choose a supported language for a selected line")
    binary = installed()
    program = program or shutil.which("tesseract")
    if not binary or not program or os.name != "posix":
        raise ValueError("Page recognition unavailable")
    width, height = image.size
    if max(width, height) > 6000 or width * height > 16_000_000:
        raise ValueError("Image too large")
    x, y, right, bottom = region or (0, 0, width, height)
    if not 0 <= x < right <= width or not 0 <= y < bottom <= height:
        raise ValueError("Region outside page")
    border = 0
    if region:
        image = image.crop(region)
        # Line segmentation can invent digits on a solid crop. Require an
        # exact match across all channels so faint marks still reach OCR.
        image = image.convert("RGBA")
        if all(low == high for low, high in image.getextrema()):
            return {"schema": 1, "width": image.width, "height": image.height, "language": language,
                    "status": "empty", "words": [], "lines": []}
        # When a margin is lost, give the segmenter blank space instead of
        # pixels from the next column. Keep the worker's input limits intact.
        if line_box and any(a == b for a, b in zip(region, line_box, strict=True)):
            from PIL import ImageOps
            if max(image.size) + 12 <= 6000 and (image.width + 12) * (image.height + 12) <= 16_000_000:
                border = 6
                image = ImageOps.expand(image, border=border, fill="white")
    args = [binary, program, str(image.width), str(image.height), str(dpi), language,
            "line" if region else "page", "clean" if clean else "raw", "fields" if fields else "text"]
    with tempfile.TemporaryDirectory(prefix="read-page-") as work:
        env = {"HOME": work, "TMPDIR": work, "PATH": "/usr/bin:/bin", "OMP_THREAD_LIMIT": "1"}
        if os.getenv("TESSDATA_PREFIX"):
            env["TESSDATA_PREFIX"] = os.environ["TESSDATA_PREFIX"]
        pixels = image.tobytes() if image.mode == "RGBA" else image.convert("RGBA").tobytes()
        if sandbox:
            args = sandbox(args, work)
        with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              env=env, cwd=work, start_new_session=True) as proc:
            try:
                output, _ = proc.communicate(pixels, timeout=timeout)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait()
                raise
            if proc.returncode or len(output) > 4 * 1024**2:
                raise ValueError("Page recognition failed")
    try:
        result = json.loads(output)
        return validate(result, image.size, x, y, language=language, border=border)
    except (KeyError, IndexError, AttributeError, TypeError, OverflowError, RecursionError) as exc:
        raise ValueError("Invalid page reading") from exc


def validate(result, size, dx=0, dy=0, *, language="en+ko", border=0):
    words = result["words"]
    if (result["schema"] != 1 or (result["width"], result["height"]) != size
            or language not in LINE_LANGUAGES or result["language"] != language
            or not isinstance(words, list) or len(words) > 5000
            or result["status"] != ("read" if words else "empty")):
        raise ValueError("Incompatible reading")
    last = -1
    for word in words:
        x, y, right, bottom = word["box"]
        score, text = word["confidence"], word["text"]
        if (not 0 <= x < right <= size[0] or not 0 <= y < bottom <= size[1]
                or type(word["line"]) is not int or word["line"] < last
                or not isinstance(text, str) or not text.strip() or not text.isprintable()
                or word["mark"] not in (None, "struck", "underlined")
                or score is not None and not 0 <= score <= 1):
            raise ValueError("Invalid word")
        last = word["line"]
        if border:
            x, y = max(x, border), max(y, border)
            right, bottom = min(right, size[0] - border), min(bottom, size[1] - border)
            if x >= right or y >= bottom:
                raise ValueError("Word outside the selected area")
        word["box"] = [math.floor(x) + dx - border, math.floor(y) + dy - border,
                       math.ceil(right) + dx - border, math.ceil(bottom) + dy - border]
    lines = []
    for _, group in groupby(words, key=lambda word: word["line"]):
        row = list(group)
        left, top, right, bottom = bounds(row)
        scores = [w["confidence"] for w in row]
        lines.append({"text": " ".join(w["text"] for w in row), "x": left, "y": top,
                      "width": right - left, "height": bottom - top, "words": row,
                      "confidence": None if None in scores else min(scores)})
    return {**result, "width": size[0] - 2*border, "height": size[1] - 2*border, "lines": lines}


def bounds(words):
    xs, ys, rights, bottoms = zip(*(word["box"] for word in words), strict=True)
    return min(xs), min(ys), max(rights), max(bottoms)

def line_suggestion(result):
    """Recover close Hangul syllables only in an optional Korean line suggestion."""
    if result["language"] != "ko":
        return " ".join(row["text"] for row in result["lines"])
    lines = []
    for row in result["lines"]:
        pieces = []
        previous = None
        for word in row["words"]:
            if previous:
                a, b = previous["text"], word["text"]
                left, top, right, bottom = previous["box"]
                x, y, _, base = word["box"]
                height = min(bottom - top, base - y)
                # OCR syllable boxes can overlap. Preserve distinct word gaps,
                # standalone negatives, punctuation, and all non-Hangul boundaries.
                join = (len(a) == len(b) == 1 and "가" <= a <= "힣" and "가" <= b <= "힣"
                        and a not in ("안", "못") and b not in ("안", "못")
                        and x > left and x - right <= height * .25
                        and min(bottom, base) - max(top, y) >= height * .7)
                if not join:
                    pieces.append(" ")
            pieces.append(word["text"])
            previous = word
        lines.append("".join(pieces))
    return " ".join(lines)
