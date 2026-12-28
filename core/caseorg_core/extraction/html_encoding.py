"""HTML encoding hints shared by stored web pages and HTML email bodies."""

import codecs
import re

XML_DECL = re.compile(r"^[\ufeff\s]*<\?xml\b[^>]*\?>", re.I)
META_CHARSET = re.compile(rb"""<meta\b[^>]*?\bcharset\s*=\s*["']?\s*([A-Za-z0-9_\-:.]+)""", re.I)
# WHATWG encoding labels that Python spells differently or treats more narrowly.
WHATWG = {"euc-kr": "cp949", "ks_c_5601-1987": "cp949", "iso-8859-1": "cp1252", "latin1": "cp1252",
          "ascii": "cp1252", "us-ascii": "cp1252", "windows-874": "cp874", "x-user-defined": "cp1252"}


def decoded_markup(text: str) -> str:
    """An encoding declaration on an already decoded Unicode string prevents lxml reading XHTML."""
    return XML_DECL.sub("", text, count=1)


def declared(raw: bytes) -> tuple[str, dict] | None:
    for bom, enc in ((codecs.BOM_UTF8, "utf-8-sig"), (codecs.BOM_UTF16_LE, "utf-16"), (codecs.BOM_UTF16_BE, "utf-16")):
        if raw.startswith(bom):
            return enc, {"encoding": enc, "encoding_source": "bom"}
    if match := META_CHARSET.search(raw[:4096]):
        label = match.group(1).decode("ascii").lower()
        enc = WHATWG.get(label, label)
        try:
            # A codec name may exist but be a binary transform, or reject the replacement policy.
            b"<html>".decode(enc, errors="replace")
        except (LookupError, ValueError, TypeError):
            return None
        return enc, {"encoding": enc, "encoding_source": "meta", "declared": label}
    return None


def decode(raw: bytes) -> tuple[str, dict]:
    """Decode like a browser would, without guessing wildly. Returns (text, facts)."""
    if hint := declared(raw):
        enc, facts = hint
        try:
            text = raw.decode(enc, errors="replace")
        except (LookupError, ValueError, TypeError):
            pass
        else:
            if facts["encoding_source"] == "meta":
                facts["replacement_chars"] = text.count("�")
            return text, facts
    try:
        return raw.decode("utf-8"), {"encoding": "utf-8", "encoding_source": "default"}
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace"), {"encoding": "cp1252", "encoding_source": "fallback"}
