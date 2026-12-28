"""Synthetic transcripts for tests and the demo. Invented people and events only."""

from __future__ import annotations


def _page(number: int | None, rows: list[str], *, right_header: bool = True) -> str:
    out = []
    if number is not None:
        out.append(" " * 50 + str(number) if right_header else f"Page {number}")
    n = 0
    for row in rows:
        if row.startswith("~"):
            out.append("          " + row[1:])  # wrapped continuation, no number
        elif row.startswith("@"):
            out.append(row[1:])  # a stray, unnumbered line
        else:
            n += 1
            out.append(f"{n:>4}   {row}".rstrip())
    return "\n".join(out)


PAGE_44 = [
    "EXAMINATION FOR DISCOVERY OF DEV PATEL",
    "BY MS. CHEN:",
    "Q.  Please state your name for the record.",
    "A.  Dev Patel.",
    "Q.  You work for Calder Freight?",
    "A.  I do, as a dispatcher.",
]

PAGE_45 = [
    "Q.  You spoke with Ms. Lin that week?",
    "A.  I did, by telephone.",
    "Q.  What did you tell her about the containers?",
    "A.  I said they would be delivered within the",
    "week. That was my understanding at the time, and I",
    "~had no reason to doubt it.",
    "Q.  Did you check with the terminal first?",
    "A.  No.",
    "MR. OKAFOR:  Objection.",
    "A.  That is what the gate log shows, Exhibit 4.",
]

PAGE_46 = [
    "Q.  And the booking confirmation, Exhibit 2?",
    "A.  I saw it later.",
    "Q.  When?",
]

# Page 44 has a right-aligned header; page 45 starts with a form feed and a "Page 45" header;
# page 46 has no header at all (its numbers simply start again at 1).
THREE_PAGES = "\n".join([
    _page(44, PAGE_44),
    "\f" + _page(45, PAGE_45, right_header=False),
    _page(None, PAGE_46),
    "",
])

STRAY = THREE_PAGES.replace("   2   BY MS. CHEN:", "   2   BY MS. CHEN:\nCERTIFIED COPY")


def long_transcript(pages: int = 300, first: int = 1) -> str:
    """A long synthetic transcript, 25 lines a page, for size checks."""
    out = []
    for p in range(first, first + pages):
        rows = [("Q.  Question %d on page %d?" if i % 2 else "A.  Answer %d on page %d.") % (i, p)
                for i in range(1, 26)]
        out.append(("\f" if out else "") + _page(p, rows))
    return "\n".join(out) + "\n"
