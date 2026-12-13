"""The fonts the app draws PDFs and images with, shipped inside the package so output does not depend on the
fonts of the computer it runs on.

- DejaVu Sans (regular, bold, oblique) and DejaVu Sans Mono 2.37: Bitstream Vera licence, ``LICENSE-DejaVu.txt``.
- Noto Sans CJK KR 2.004 (regular, bold), subset to Latin, punctuation, all of Hangul, kana and the ~6,900 most
  used Han characters (KS X 1001 Hanja, GB 2312 level 1, JIS X 0208 level 1): SIL Open Font License 1.1,
  ``LICENSE-NotoSansCJK-OFL.txt``. Made by ``scripts/subset-cjk-font.py``; Han characters outside the subset
  print as empty boxes.

``font_path(name)`` is the only way code should reach a font file. A missing file raises ``FontMissing`` instead
of quietly falling back to a font without Korean glyphs.
"""

from __future__ import annotations

from pathlib import Path

FONT_DIR = Path(__file__).resolve().parent

FONTS: dict[str, str] = {
    "DejaVuSans": "DejaVuSans.ttf",
    "DejaVuSans-Bold": "DejaVuSans-Bold.ttf",
    "DejaVuSans-Oblique": "DejaVuSans-Oblique.ttf",
    "DejaVuSansMono": "DejaVuSansMono.ttf",
    "NotoSansCJKkr-Regular": "NotoSansCJKkr-Regular-subset.otf",
    "NotoSansCJKkr-Bold": "NotoSansCJKkr-Bold-subset.otf",
}


class FontMissing(FileNotFoundError):
    pass


def font_path(name: str) -> Path:
    """Path of a bundled font by name (see ``FONTS``)."""
    try:
        file = FONTS[name]
    except KeyError:
        raise FontMissing(f"No bundled font is called {name!r}; known fonts: {', '.join(FONTS)}") from None
    path = FONT_DIR / file
    if not path.is_file():
        raise FontMissing(f"The bundled font {file} is missing from {FONT_DIR}; reinstall the app.")
    return path
