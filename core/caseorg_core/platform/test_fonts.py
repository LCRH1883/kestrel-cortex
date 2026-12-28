"""Bundled fonts: one helper finds them, a missing one is an error, and no code reads the system's font folders."""

import re
from pathlib import Path

import pytest
from fontTools.ttLib import TTFont

from caseorg_core.platform import fonts
from caseorg_core.platform.fonts import FontMissing, font_path

REPO = Path(__file__).resolve().parents[3]
THIRD_PARTY_DIRS = {"node_modules", "site-packages", "target"}
SYSTEM_FONT_DIRS = re.compile(r"/usr/share/fonts|/Library/Fonts|C:\\\\Windows\\\\Fonts", re.I)


@pytest.mark.parametrize("name", sorted(fonts.FONTS))
def test_every_bundled_font_is_there_and_readable(name):
    path = font_path(name)
    assert path.is_file() and path.parent == fonts.FONT_DIR
    assert TTFont(str(path), lazy=True)["head"].unitsPerEm > 0


def test_licences_ship_beside_the_fonts():
    assert "Bitstream" in (fonts.FONT_DIR / "LICENSE-DejaVu.txt").read_text()
    assert "SIL OPEN FONT LICENSE Version 1.1" in (fonts.FONT_DIR / "LICENSE-NotoSansCJK-OFL.txt").read_text()


def test_bundled_sizes_stay_modest():
    total = sum(p.stat().st_size for p in fonts.FONT_DIR.iterdir() if p.suffix in {".ttf", ".otf"})
    assert total < 15 * 1024 * 1024


def test_korean_font_has_hangul_kana_and_common_han():
    cmap = TTFont(str(font_path("NotoSansCJKkr-Regular")), lazy=True).getBestCmap()
    for ch in "오늘 늦어요 계약서 검토 확인 ㄱ ひらがな カタカナ 日本語 中文 漢字 會議":
        assert ch == " " or ord(ch) in cmap, ch


def test_unknown_or_missing_font_is_a_clear_error(monkeypatch, tmp_path):
    with pytest.raises(FontMissing, match="No bundled font is called 'Comic'"):
        font_path("Comic")
    monkeypatch.setattr(fonts, "FONT_DIR", tmp_path)
    with pytest.raises(FontMissing, match="bundled font NotoSansCJKkr-Bold-subset.otf is missing"):
        font_path("NotoSansCJKkr-Bold")


def test_chat_pdf_fails_loudly_without_its_korean_font(monkeypatch, tmp_path):
    from caseorg_core.chats.services.pdf_base import ChatPdf

    monkeypatch.setattr(fonts, "FONT_DIR", tmp_path)
    with pytest.raises(FontMissing):
        ChatPdf()


def test_no_code_reads_system_font_folders():
    offenders = []
    for root in ("core", "modules", "apps"):
        for path in (REPO / root).rglob("*.py"):
            # Third-party code staged into a local desktop build (bundled Python, Cargo output) is not ours.
            if THIRD_PARTY_DIRS & set(path.parts) or path == Path(__file__).resolve():
                continue
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if SYSTEM_FONT_DIRS.search(line):
                    offenders.append(f"{path.relative_to(REPO)}:{n}")
    assert not offenders, "use caseorg_core.platform.fonts.font_path instead: " + ", ".join(offenders)
