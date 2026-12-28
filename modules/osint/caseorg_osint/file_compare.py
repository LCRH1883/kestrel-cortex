"""Directional comparison of scoped, verified originals and their immutable local readings."""

from hashlib import sha256
import json
import re

from rest_framework.exceptions import ValidationError

from .comparison_findings import preserve_choices, reviewed_choices
from .documents import scope
from .original_models import SourceAnchor, SourcePage
from .wacz_text_diff import text_changes


def verified_pair(inv, user, left, right, *, lock):
    if left == right:
        raise ValidationError("Choose two different originals.")
    sources = {pk: scope.original(pk, inv, user, lock=lock) for pk in sorted((left, right))}
    for source in sources.values():
        with scope.verified_stream(source):
            pass
    return sources[left], sources[right]


def _pages(source):
    return dict(SourcePage.objects.filter(acquisition=source).values_list("number", "text"))


def _passage(text, words, number, span):
    # Never manufacture a quote from normalized text. Cite the whole original for a missing
    # side or a change too large to pin verbatim using the reader's 2,000 character limit.
    i, j = span
    if i == j:
        return {"kind": "file"}
    start, end = words[max(0, i - 3)][0], words[min(j + 3, len(words)) - 1][1]
    if end - start > 2000:
        start, end = words[i][0], words[j - 1][1]
    if end - start > 2000:
        return {"kind": "file"}
    return {"kind": "text", "page": number, "start": start, "end": end, "quote": text[start:end]}


def _choices(inv, user, sources, numbers, readings, diff):
    left, right = sources
    pair = [(s.pk, s.sha256) for s in sources]
    pins, entries = {}, []

    def add(kind, index, title, body, fields):
        key = ("files-v1", pair, kind, numbers if kind == "text" else None, index, fields, body)
        identity = sha256(json.dumps(key, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        pins[identity] = fields
        entries.append((identity, {"kind": kind, "index": index, "title": f"{title} · {left.title}"[:200],
                                   "body": body}))

    if diff["changes"]:
        words = [[match.span() for match in re.finditer(r"\S+", text)] for text in readings]
        for index, row in enumerate(diff["changes"]):
            spans = row.pop("spans")
            if left.sha256 == right.sha256:
                continue
            fields = [_passage(*args) for args in zip(readings, words, numbers, spans, strict=True)]
            absent = "(No corresponding words in the compared passage.)"
            body = (f"Baseline reading · page {numbers[0]}\n{row['before'] or absent}\n\n"
                    f"Comparison reading · page {numbers[1]}\n{row['after'] or absent}")
            if diff["partial"]:
                body += "\n\nOnly the available excerpts were compared. Other differences may exist."
            if any(field["kind"] == "file" for field in fields):
                body += "\n\nA whole-file citation marks an absent or oversized passage."
            add("text", index, "File text changed", body, fields)
    if left.sha256 != right.sha256:
        body = (f"The original files have different SHA-256 fingerprints.\n\n"
                f"Baseline · {left.size:,} bytes\n{left.sha256}\n\n"
                f"Comparison · {right.size:,} bytes\n{right.sha256}")
        add("payload", 0, "Original file bytes changed", body, [{"kind": "file"}, {"kind": "file"}])
    return list(reviewed_choices(inv, user, entries)), pins


def compare_files(inv, user, sources, page, other_page):
    left, right = sources
    before, after = _pages(left), _pages(right)
    # The stored first reading is bounded on import. Compare equal page numbers to offer a
    # useful starting point, then let the analyst align pages independently after insertions.
    changed = sorted(n for n in before.keys() & after.keys() if before[n].split() != after[n].split())
    default = changed[0] if changed else 1
    numbers = (page or default, other_page or default)
    readings = (before.get(numbers[0]), after.get(numbers[1]))
    for source, number in zip(sources, numbers, strict=True):
        if not 1 <= number <= max(1, source.page_count):
            raise ValidationError("Choose a page in the saved reading.")
    diff = text_changes(*(text if text and text.strip() else None for text in readings),
                        left.text_status == "partial", right.text_status == "partial", positions=True)
    choices, pins = _choices(inv, user, sources, numbers, readings, diff)
    result = {"mode": "files", "page": numbers[0], "other_page": numbers[1], "changed_pages": changed,
              "same_series": left.series == right.series, "text": diff, "report_changes": [r for _, r in choices]}
    return result, {choice["key"]: (identity, choice) for identity, choice in choices}, pins


def preserve_file_changes(inv, user, sources, selected, pins):
    cache = {}

    def pin(source, field):
        key = (source.pk, field.get("page"), field.get("start"), field.get("end"))
        if key not in cache:
            criteria = {"acquisition": source, **field}
            existing = scope.source_anchors(inv, user).filter(**criteria).order_by("pk").first()
            cache[key] = existing or SourceAnchor.objects.create(**criteria)
        return cache[key]

    def pin_pair(identity):
        return tuple(pin(source, field) for source, field in zip(sources, pins[identity], strict=True))

    return preserve_choices(inv, selected, pin_pair)
