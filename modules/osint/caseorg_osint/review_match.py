"""Open one match under current access rules and pin the reviewed passage or field on request."""

import re

from django.shortcuts import get_object_or_404
from rest_framework.exceptions import ValidationError

from .documents import scope
from .original_models import SourceAnchor, SourcePage
from .recordings import clock
from .transcription_models import TranscriptLine


def _excerpt(value, match, location, **locator):
    left = max(0, match.start() - 100)
    right = min(len(value), match.end() + 100)
    return {
        "location": location, "before": value[left:match.start()], "match": match.group(),
        "after": value[match.end():right], "truncated_start": left > 0, "truncated_end": right < len(value),
        **locator,
    }


def match_context(hit, inv, user, *, lock=False):
    source = scope.original(hit.acquisition_id, inv, user, lock=lock)
    pattern = re.compile(re.escape(hit.search.query), re.IGNORECASE)
    with scope.verified_stream(source):
        if hit.record_id:
            dataset = get_object_or_404(scope.datasets(inv, user), pk=source.pk)
            row = get_object_or_404(dataset.records, pk=hit.record_id)
            for column in dict.fromkeys(dataset.mapping.values()):
                if column is not None and (match := pattern.search(row.values[column])):
                    return _excerpt(row.values[column], match, dataset.locator(row.number, column),
                                    kind="csv", column=column, can_cite=len(row.values[column]) <= 2000)
        elif hit.transcript_line:
            line = get_object_or_404(TranscriptLine, pk=hit.transcript_line, transcription__acquisition=source)
            if match := pattern.search(line.text):
                location = f"Machine transcript · {clock(line.start)}–{clock(line.end)}"
                return _excerpt(line.text, match, location, kind="media", can_cite=False,
                                start=line.start, end=line.end)
        elif hit.page:
            page = get_object_or_404(SourcePage, acquisition=source, number=hit.page)
            if match := pattern.search(page.text):
                return _excerpt(page.text, match, page.place(match.start(), match.end()) or f"Page {hit.page}", kind="text", can_cite=True,
                                start=max(0, match.start() - 100), end=min(len(page.text), match.end() + 100))
        else:
            for field, label in ((source.title, "Title"), (source.filename, "Filename"), (source.publisher, "Publisher")):
                if match := pattern.search(field):
                    return _excerpt(field, match, label, kind="file", can_cite=True)
    raise scope.SourceUnavailable("The match could not be located in this preserved reading.")


def pin_match(hit, inv, user):
    """Recreate the locator from the verified receipt, never from the browser's excerpt."""
    context = match_context(hit, inv, user, lock=True)
    if context["kind"] == "media":
        raise ValidationError({"detail": "Open the recording and check the audio before citing a moment."})
    if not context["can_cite"]:
        raise ValidationError({"detail": "This cell exceeds 2,000 characters. Open the record to choose a citation."})
    if context["kind"] == "csv":
        dataset = get_object_or_404(scope.datasets(inv, user), pk=hit.acquisition_id)
        record = get_object_or_404(dataset.records, pk=hit.record_id)
        column = context["column"]
        return scope.pin_record_cells(inv, user, record, [column])[column]
    fields = {"acquisition_id": hit.acquisition_id, "kind": context["kind"]}
    if context["kind"] == "text":
        fields.update(page=hit.page, start=context["start"], end=context["end"],
                      quote=context["before"] + context["match"] + context["after"])
    anchor = scope.source_anchors(inv, user).filter(**fields).order_by("pk").first()
    if anchor is None:
        anchor = SourceAnchor.objects.create(**fields)
    return scope.verify_anchor(anchor, inv, user)
