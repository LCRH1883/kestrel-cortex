"""Verification and line order for the optional macOS Vision OCR preview."""

import hashlib
import plistlib
import subprocess
from pathlib import Path

from django.conf import settings

BINARY = "Contents/MacOS/VisionOCR"
CODESIGN = "/usr/bin/codesign"


def verified_app(root: Path) -> bool:
    """Only run the pinned app with its own sandbox and no extra entitlements."""
    digest = getattr(settings, "CASEORG_PDF_VISION_SHA256", "")
    binary = root / BINARY
    if not digest or binary.resolve() != binary or not binary.is_file():
        return False
    try:
        with binary.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                return False
        subprocess.run([CODESIGN, "--verify", "--strict", root], capture_output=True, timeout=5, check=True)
        result = subprocess.run([CODESIGN, "-d", "--entitlements", "-", "--xml", binary],
                                capture_output=True, timeout=5, check=True)
        return plistlib.loads(result.stdout) == {"com.apple.security.app-sandbox": True}
    except (OSError, subprocess.SubprocessError, ValueError, plistlib.InvalidFileException):
        return False


def ordered(lines):
    """Return lines in reading order for repeated pairs of aligned columns."""
    if len(lines) < 6:
        return lines
    def center(line):
        return (line[1][1] + line[1][3]) / 2

    rows = []
    for line in sorted(lines, key=center):
        if not rows or center(line) - center(rows[-1][0]) > .012:
            rows.append([])
        rows[-1].append(line)
    # Preserve spanning headings above a regular two-column region.
    start = next((i for i, row in enumerate(rows) if len(row) > 1), len(rows))
    pairs = rows[start:]
    if len(pairs) < 3 or any(len(row) != 2 for row in pairs):
        return lines
    for row in pairs:
        row.sort(key=lambda line: line[1][0])
    left, right = zip(*pairs, strict=True)
    if (max(line[1][2] for line in left) >= min(line[1][0] for line in right)
            or any(max(line[1][0] for line in col) - min(line[1][0] for line in col) > .04
                   for col in (left, right))):
        return lines
    prefix = [row[0] for row in rows[:start]]
    # A narrow label column belongs to the adjacent value on the same row.
    if right[0][1][0] - left[0][1][0] < .32:
        return prefix + [line for row in pairs for line in row]
    # A grid of cards has repeated short labels above both sets of values.
    if (len(pairs) % 2 == 0 and all(len(label[0]) <= 16 and len(value[0]) > len(label[0])
                                    for col in (left, right) for label, value in zip(col[::2], col[1::2]))):
        return prefix + [line for i in range(0, len(pairs), 2) for col in (left, right) for line in col[i:i+2]]
    return [*prefix, *left, *right]
