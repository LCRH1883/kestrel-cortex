"""A report on how a file was read that can be shared without sharing the file.

It may hold only counts, row numbers and words from the fixed lists below. Nothing read from the file (names, messages,
account numbers, amounts, headings, file or sheet names) can enter it: ``build`` refuses any other word. The report is
returned to the person who asked and kept nowhere.
"""

import hashlib
import tempfile
from collections import OrderedDict
from pathlib import Path

VERSION = 1
MAX_PLACES = 50
MAX_CHECK_BYTES = 50 * 1024 * 1024

UNITS = frozenset({"rows", "lines", "messages"})
PROBLEMS = frozenset({
    "", "not_supported", "old_excel", "too_large", "unreadable", "locked", "scanned", "no_headings", "no_rows",
    "not_recognised", "no_chat_in_zip", "took_too_long",
})
SKIPPED = frozenset({
    "heading", "repeated_heading", "before_heading", "no_headings_yet", "no_date_or_amount", "wrapped_text",
    "outside_table", "blank", "hidden", "page_scanned", "page_not_checked", "file_heading", "not_recognised",
    "no_sender",
})
FIELDS = frozenset({"date", "amount", "direction", "currency", "message"})
REASONS = frozenset({
    "missing", "two_digit_year", "day_month_unclear", "not_a_date", "decimal_comma", "not_a_number", "both_columns",
    "too_many_columns", "formula", "zero", "sign_only", "conflict", "not_stated", "joined_to_message_above",
    "clock_change",
})
COLUMNS = frozenset({"date", "posting_date", "description", "account", "amount", "credit", "debit", "currency",
                     "balance", "type", "other"})
NOTES = frozenset({"date_order_from_file", "count_differs", "time_backwards", "other_chats_in_zip", "first_pages_only",
                   "hidden_sheets"})
DATE_ORDERS = frozenset({"", "ymd", "dmy", "mdy"})


class NotShareable(ValueError):
    """A word outside the fixed lists was about to enter the report. The word itself is never repeated."""


def _known(word, allowed):
    if word not in allowed:
        raise NotShareable("Only fixed words may enter a format report.")
    return word


def _place(place):
    if set(place) - {"page", "sheet", "row"} or any(type(n) is not int or n < 0 for n in place.values()):
        raise NotShareable("Only row, page and sheet numbers may enter a format report.")
    return dict(place)


class Report:
    """Collects counts and places. ``layouts`` are the fixed layout names the caller may state."""

    def __init__(self, layouts, unit="rows"):
        self.layouts = frozenset(layouts) | {""}
        self.unit = _known(unit, UNITS)
        self.layout = self.date_order = ""
        self.read = 0
        self.columns, self.notes = [], []
        self._skipped, self._unclear = OrderedDict(), OrderedDict()

    def _add(self, group, key, place, count):
        entry = group.setdefault(key, {"count": 0, "places": []})
        entry["count"] += int(count)
        if place is not None and len(entry["places"]) < MAX_PLACES:
            entry["places"].append(_place(place))

    def skip(self, reason, place=None, count=1):
        self._add(self._skipped, _known(reason, SKIPPED), place, count)

    def unclear(self, field, reason, place=None, count=1):
        self._add(self._unclear, (_known(field, FIELDS), _known(reason, REASONS)), place, count)

    def note(self, code):
        if _known(code, NOTES) not in self.notes:
            self.notes.append(code)

    def build(self, problem=""):
        skipped = sum(entry["count"] for entry in self._skipped.values())
        return {
            "version": VERSION, "layout": _known(self.layout, self.layouts), "unit": self.unit,
            "problem": _known(problem, PROBLEMS),
            "total": self.read + skipped, "read": int(self.read), "skipped": skipped,
            "skipped_rows": [{"reason": reason, **entry} for reason, entry in self._skipped.items()],
            "not_understood": [{"field": field, "reason": reason, **entry}
                               for (field, reason), entry in self._unclear.items()],
            "columns": [_known(c, COLUMNS) for c in self.columns],
            "date_order": _known(self.date_order, DATE_ORDERS), "notes": list(self.notes),
        }


class uploaded_copy:
    """A private temporary copy of an upload for readers that need a path. It is deleted when the check ends."""

    def __init__(self, upload, suffix=""):
        self.upload, self.suffix = upload, suffix

    def __enter__(self):
        self._dir = tempfile.TemporaryDirectory(prefix="format-check-")
        path = Path(self._dir.name) / f"file{self.suffix}"
        digest = hashlib.sha256()
        with path.open("wb") as out:
            for chunk in self.upload.chunks():
                digest.update(chunk)
                out.write(chunk)
        return path, digest.hexdigest()

    def __exit__(self, *exc):
        self._dir.cleanup()
