"""Bounded pure-Python Rich Text Format (.rtf) text extractor.

Skips destination groups (fonttbl, colortbl, stylesheet, info, pict, object, header, footer, \\*\\...),
handles \\binN runs safely, decodes \\par/\\line/\\tab, multi-byte \\'xx hex escapes with \\ansicpg
codepage awareness (including CP1252 and CP949), and \\uN Unicode escapes with \\ucN fallback skipping.
"""

import codecs
import re
from pathlib import Path

from caseorg_core.documents.detect import MAX_RTF_BYTES, UnsupportedFile, _check_rtf

MAX_RTF_DEPTH = 256
MAX_CHARS = 4_000_000
MAX_PARAGRAPHS = 50_000

_SKIP_DESTS = frozenset({
    "fonttbl", "colortbl", "stylesheet", "info", "pict", "object", "objdata", "objclass",
    "header", "headerl", "headerr", "headerf", "footer", "footerl", "footerr", "footerf",
    "listtable", "listoverridetable", "revtbl", "rsidtbl", "generator", "xmlnstbl",
    "themedata", "colorschememapping", "latentstyles", "datastore", "mmathpr",
    "fldinst", "datafield", "bkmkstart", "bkmkend", "xe", "tc", "rxe",
    "annotation", "atnid", "atnauthor", "pnseclvl", "aftnsep", "aftnsepc", "ftnsep", "ftnsepc",
})
_SYMBOLS = {
    "emdash": "\u2014", "endash": "\u2013", "emspace": "\u2003", "enspace": "\u2002",
    "lquote": "\u2018", "rquote": "\u2019", "ldblquote": "\u201c", "rdblquote": "\u201d",
    "bullet": "\u2022",
}
_CODEPAGE_MAP = {
    65001: "utf-8",
    949: "cp949",
    932: "cp932",
    936: "gbk",
    950: "cp950",
    10000: "mac_roman",
}
_CONTROL = re.compile(rb"([a-zA-Z]+)(-?[0-9]+)? ?")
_HEX = re.compile(rb"[a-fA-F0-9]{2}")
# Windows font charset identifiers are distinct from code page numbers.
_FONT_PAGES = {0: 1252, 128: 932, 129: 949, 134: 936, 136: 950}


def _codepage_name(num: int) -> str:
    if num in _CODEPAGE_MAP:
        return _CODEPAGE_MAP[num]
    candidate = f"cp{num}"
    try:
        codecs.lookup(candidate)
        return candidate
    except LookupError as exc:
        raise UnsupportedFile("Unsupported RTF code page.") from exc


def _control(raw: bytes, pos: int) -> tuple[str, int | None, int]:
    """Consume one complete word, including its optional parameter, delimiter and binary data."""
    match = _CONTROL.match(raw, pos)
    if not match or len(match[1]) > 32 or len(match[2] or b"") > 11:
        raise UnsupportedFile("Invalid RTF control word.")
    word = match[1].decode("ascii").lower()
    param = int(match[2]) if match[2] else None
    end = match.end()
    if word == "bin":
        if param is None or param < 0 or end + param > len(raw):
            raise UnsupportedFile("Invalid RTF binary data length.")
        end += param
    return word, param, end


def parse_paragraphs(raw: bytes) -> tuple[list[str], str]:
    """Extract clean paragraphs and resolved codepage from raw RTF bytes."""
    n = len(raw)
    i = 0
    codepage = "cp1252"
    uc = 1
    skip = False
    font: int | None = None
    default_font: int | None = None
    font_pages: dict[int, str] = {}
    in_fonts = False
    stack: list[tuple[int, bool, int | None, bool]] = []
    paragraphs: list[str] = []
    cur: list[str] = []
    # Plain bytes and hex escapes can form a single multibyte character.
    encoded = bytearray()
    high_surrogate: int | None = None
    total_chars = 0

    def append_text(s: str) -> None:
        nonlocal total_chars
        if not s:
            return
        if high_surrogate is not None or "\0" in s:
            raise UnsupportedFile("Invalid RTF Unicode text.")
        total_chars += len(s)
        if total_chars > MAX_CHARS:
            raise UnsupportedFile("RTF file exceeds the maximum extracted text limit.")
        cur.append(s)

    def flush_encoded() -> None:
        if encoded:
            try:
                current = default_font if font is None else font
                encoding = font_pages.get(current, codepage) if current is not None else codepage
                append_text(encoded.decode(encoding))
            except UnicodeError as exc:
                raise UnsupportedFile("Cannot decode text in the declared RTF code page.") from exc
            encoded.clear()

    def finish_paragraph() -> None:
        flush_encoded()
        if high_surrogate is not None:
            raise UnsupportedFile("Incomplete RTF Unicode pair.")
        text = "\n".join(line.strip() for line in "".join(cur).split("\n")).strip()
        cur.clear()
        if text:
            if len(paragraphs) >= MAX_PARAGRAPHS:
                raise UnsupportedFile("RTF file exceeds the maximum paragraph limit.")
            paragraphs.append(text)

    def skip_ansi_fallback(count: int) -> None:
        nonlocal i
        skipped = 0
        while skipped < count and i < n:
            b = raw[i]
            if b in (10, 13):
                i += 1
                continue
            if b in (123, 125):
                break
            if b == 92:
                if i + 1 >= n:
                    raise UnsupportedFile("Incomplete RTF fallback.")
                ch = raw[i + 1]
                if ch == 39:
                    if not _HEX.match(raw, i + 2):
                        raise UnsupportedFile("Invalid RTF fallback escape.")
                    i += 4
                elif 65 <= ch <= 90 or 97 <= ch <= 122:
                    _, _, i = _control(raw, i + 1)
                else:
                    i += 2
                skipped += 1
            else:
                i += 1
                skipped += 1

    while i < n:
        b = raw[i]
        if b == 123:  # '{'
            flush_encoded()
            if len(stack) >= MAX_RTF_DEPTH:
                raise UnsupportedFile("RTF file is nested too deeply.")
            stack.append((uc, skip, font, in_fonts))
            i += 1
        elif b == 125:  # '}'
            flush_encoded()
            if not stack:
                raise UnsupportedFile("Unbalanced RTF groups.")
            uc, skip, font, in_fonts = stack.pop()
            i += 1
            if not stack:
                if raw[i:].strip(b" \t\r\n\0"):
                    raise UnsupportedFile("Unexpected data after the RTF body.")
                break
        elif b in (10, 13):
            i += 1
        elif b == 92:  # '\\'
            i += 1
            if i >= n:
                break
            ch = raw[i]
            if ch == 39:  # \'hh
                if not _HEX.match(raw, i + 1):
                    raise UnsupportedFile("Invalid RTF hex escape.")
                if not skip:
                    encoded.append(int(raw[i + 1 : i + 3], 16))
                i += 3
                continue
            flush_encoded()
            if ch == 42:  # \*
                skip = True
                i += 1
            elif ch in (92, 123, 125):
                if not skip:
                    append_text(chr(ch))
                i += 1
            elif ch == 126:  # \~
                if not skip:
                    append_text("\u00a0")
                i += 1
            elif ch == 95:  # \_
                if not skip:
                    append_text("-")
                i += 1
            elif ch == 45:  # \-
                i += 1
            elif ch in (10, 13):
                if not skip:
                    finish_paragraph()
                i += 1
            elif 65 <= ch <= 90 or 97 <= ch <= 122:
                word, param, i = _control(raw, i)
                if word == "fonttbl" and not skip:
                    in_fonts = skip = True
                elif word == "f" and param is not None and (in_fonts or not skip):
                    font = param
                elif in_fonts and font is not None and param is not None:
                    if word == "cpg":
                        font_pages[font] = _codepage_name(param)
                    elif word == "fcharset" and param in _FONT_PAGES:
                        font_pages.setdefault(font, _codepage_name(_FONT_PAGES[param]))
                elif not skip and word == "deff":
                    default_font = param
                elif not skip and word == "plain":
                    font = None
                elif not skip and word == "ansicpg" and param is not None and len(stack) == 1:
                    codepage = _codepage_name(param)
                elif not skip and word == "uc":
                    if param is None or not 0 <= param <= 16:
                        raise UnsupportedFile("Unsupported RTF fallback length.")
                    uc = param
                elif word in _SKIP_DESTS:
                    skip = True
                elif not skip:
                    if word == "u":
                        if param is None or not -32768 <= param <= 65535:
                            raise UnsupportedFile("Invalid RTF Unicode escape.")
                        cp = param + 65536 if param < 0 else param
                        if 0xD800 <= cp <= 0xDBFF and high_surrogate is None:
                            high_surrogate = cp
                        elif 0xDC00 <= cp <= 0xDFFF and high_surrogate is not None:
                            combined = 0x10000 + ((high_surrogate - 0xD800) << 10) + (cp - 0xDC00)
                            high_surrogate = None
                            append_text(chr(combined))
                        elif 0xD800 <= cp <= 0xDFFF:
                            raise UnsupportedFile("Invalid RTF Unicode pair.")
                        else:
                            append_text(chr(cp))
                        skip_ansi_fallback(uc)
                    elif word in ("par", "row"):
                        finish_paragraph()
                    elif word == "line":
                        append_text("\n")
                    elif word in ("tab", "cell"):
                        append_text("\t")
                    elif word in _SYMBOLS:
                        append_text(_SYMBOLS[word])
            else:
                i += 1
        else:
            if not skip:
                encoded.append(b)
            i += 1

    if stack:
        raise UnsupportedFile("Incomplete RTF document.")
    finish_paragraph()
    return paragraphs, codepage


def extract_paragraphs(path: Path) -> tuple[list[str], str]:
    _check_rtf(path)
    raw = path.read_bytes()
    if len(raw) > MAX_RTF_BYTES:
        raise UnsupportedFile("RTF file exceeds the 16 MiB import limit.")
    return parse_paragraphs(raw)
