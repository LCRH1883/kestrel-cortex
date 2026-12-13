#!/usr/bin/env python3
"""Rebuild the bundled Korean font subset (core/caseorg_core/platform/fonts/NotoSansCJKkr-*-subset.otf).

Source: the "Noto Sans CJK KR" face (index 1) of Debian's fonts-noto-cjk NotoSansCJK-{Regular,Bold}.ttc, version
2.004, SIL Open Font License 1.1. Kept: Latin-1, general punctuation, CJK symbols and punctuation, half/full-width
forms, every Hangul block, kana, and the Han characters of KS X 1001 (Hanja), GB 2312 level 1 and JIS X 0208
level 1 (about 6,900). Layout features and names are kept, so the glyphs are the same as the full font's.

Run inside the server image (it has fontTools and the source fonts):
    docker compose -f apps/legal/server/compose.yaml run --rm --no-deps app \
        python scripts/subset-cjk-font.py /usr/share/fonts/opentype/noto core/caseorg_core/platform/fonts
"""

import sys
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTCollection

KR_FACE = 1
BLOCKS = [
    (0x20, 0x7E), (0xA0, 0xFF), (0x2000, 0x206F), (0x3000, 0x303F), (0xFF00, 0xFFEF),  # Latin, punctuation
    (0x1100, 0x11FF), (0x3130, 0x318F), (0xA960, 0xA97F), (0xAC00, 0xD7AF), (0xD7B0, 0xD7FF),  # Hangul
    (0x3200, 0x32FF),  # enclosed CJK letters
    (0x3040, 0x30FF), (0x31F0, 0x31FF),  # kana
]


def _han(encoding: str, rows: range) -> set[int]:
    out = set()
    for hi in rows:
        for lo in range(0xA1, 0xFF):
            try:
                ch = bytes([hi, lo]).decode(encoding)
            except UnicodeDecodeError:
                continue
            if len(ch) == 1 and (0x4E00 <= ord(ch) <= 0x9FFF or 0xF900 <= ord(ch) <= 0xFAFF):
                out.add(ord(ch))
    return out


def codepoints() -> set[int]:
    cps = {cp for a, b in BLOCKS for cp in range(a, b + 1)}
    cps |= _han("euc_kr", range(0xCA, 0xFE))   # KS X 1001 Hanja
    cps |= _han("gb2312", range(0xB0, 0xD8))   # GB 2312 level 1
    cps |= _han("euc_jp", range(0xB0, 0xD0))   # JIS X 0208 level 1
    return cps


def main(src_dir: str, out_dir: str) -> None:
    cps = codepoints()
    for weight in ("Regular", "Bold"):
        font = TTCollection(str(Path(src_dir) / f"NotoSansCJK-{weight}.ttc")).fonts[KR_FACE]
        opts = subset.Options()
        opts.layout_features = ["*"]
        opts.name_IDs = ["*"]
        opts.name_languages = ["*"]
        opts.notdef_outline = True
        sub = subset.Subsetter(opts)
        sub.populate(unicodes=cps)
        sub.subset(font)
        dest = Path(out_dir) / f"NotoSansCJKkr-{weight}-subset.otf"
        font.save(str(dest))
        print(dest, dest.stat().st_size)


if __name__ == "__main__":
    main(*sys.argv[1:3])
