"""Read fixed-width embedded character maps when the named PDF font lookup returned no codes.

For example, fpdf2 embeds a CIDFontType0C font with an inline Adobe-Identity-UCS encoding.
The character codes index ToUnicode, while the glyph IDs in the encoding index the widths.
Both are needed to extract the correct text *and* the correct amount coordinates.
"""

import re
import zlib

from pdfminer.cmapdb import CMap, FileUnicodeMap
from pdfminer.pdffont import PDFCIDFont
from pdfminer.pdfinterp import PDFResourceManager
from pdfminer.pdftypes import PDFStream, resolve1

MAX_MAP_BYTES = 1024 * 1024


def _encoding_bytes(stream):
    """Handle a plain or single Flate stream with a bounded output. Never interpret PostScript."""
    if stream.get("UseCMap") or stream.get("WMode", 0) or stream.get("DecodeParms"):
        return b""
    if stream.data is not None:
        return stream.data if len(stream.data) <= MAX_MAP_BYTES else b""
    raw = stream.get_rawdata()
    if not raw or len(raw) > MAX_MAP_BYTES or stream.decipher:
        return b""
    if not stream.get("Filter"):
        return raw
    if getattr(stream.get("Filter"), "name", "") != "FlateDecode":
        return b""
    try:
        inflater = zlib.decompressobj()
        data = inflater.decompress(raw, MAX_MAP_BYTES + 1)
        if inflater.eof and not inflater.unused_data and len(data) <= MAX_MAP_BYTES:
            return data
    except zlib.error:
        pass
    return b""


def _cid_chars(data):
    """Accept only complete, unambiguous two-byte codes and explicit integer CID pairs."""
    header, _, body = data.partition(b"endcodespacerange")
    if (not body or b"usecmap" in data or b"/WMode" in data
            or not re.search(rb"\b1\s+begincodespacerange\s*<0000>\s*<[fF]{4}>\s*\Z", header)):
        return {}
    pairs, end, _ = body.partition(b"endcmap")
    if not end:
        return {}
    tokens = iter(pairs.split())
    codes = {}
    for count in tokens:
        if not re.fullmatch(rb"[0-9]{1,5}", count) or next(tokens, None) != b"begincidchar":
            return {}
        for _ in range(int(count)):
            code, glyph = next(tokens, b""), next(tokens, b"")
            if not re.fullmatch(rb"<[0-9a-fA-F]{4}>", code) or not re.fullmatch(rb"[0-9]{1,5}", glyph):
                return {}
            key = int(code[1:-1], 16)
            if key in codes or int(glyph) > 65535:
                return {}
            codes[key] = int(glyph)
        if next(tokens, None) != b"endcidchar":
            return {}
    return codes


class _TwoByteMap(CMap):
    """Keep character boundaries even when a code is unknown. Report only fonts actually used."""

    def __init__(self, resources, codes):
        super().__init__()
        self.resources = resources
        self.codes = codes

    def decode(self, data):
        if len(data) % 2:
            self.resources.incomplete = True
        for pos in range(0, len(data) - 1, 2):
            code = data[pos] * 256 + data[pos + 1]
            if code in self.codes:
                yield code
            else:
                self.resources.incomplete = True


class PageResources(PDFResourceManager):
    incomplete = False

    def get_font(self, objid, spec):
        font = super().get_font(objid, spec)
        if (not isinstance(font, PDFCIDFont) or type(font.cmap) is not CMap or font.cmap.code2cid
                or not isinstance(font.unicode_map, FileUnicodeMap) or font.is_vertical()):
            return font
        stream = resolve1(spec.get("Encoding"))
        if not isinstance(stream, PDFStream) or getattr(stream.get("CMapName"), "name", "") != "Adobe-Identity-UCS":
            return font
        codes = _cid_chars(_encoding_bytes(stream))
        # Keep ToUnicode indexed by source code and adapt widths to match it.
        # Only this document's font instance changes. Global named CMaps are untouched.
        chars = font.unicode_map.cid2unichr
        font.cmap = _TwoByteMap(self, {key for key in codes if chars.get(key) and "\0" not in chars[key]})
        font.widths = {key: font.widths[glyph] for key, glyph in codes.items() if glyph in font.widths}
        return font
