"""Render untrusted text in a derived CSV without changing the source."""

import unicodedata


def text_cell(value: str | None) -> str:
    """Keep spreadsheet formula prefixes inert, including after invisible spaces and controls."""
    text = value or ""
    for char in text:
        if char in "\t\r\n" or char in "=+-@＝＋－＠":
            return "'" + text
        if not (char.isspace() or unicodedata.category(char) in ("Cc", "Cf")):
            break
    return text
