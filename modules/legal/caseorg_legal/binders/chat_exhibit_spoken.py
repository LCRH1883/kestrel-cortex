"""Translations of voice-note transcripts in the exhibit copy of chat messages (plan C7f).

When a copy prints both a translation layer and checked transcripts, it may also print, under each printed
transcript, that layer's translation of it (``chats.TranscriptTranslation``). Only one somebody approved (or typed
or edited by hand, which approves it) and made from the transcript's text as printed goes in. One made from an
earlier text of the transcript (or of an earlier transcript of the same file), a rejected one and one still to
review are left out and counted, so the copy's notes can say how many and why. Nothing here reads a message: the
caller has already decided which transcripts may be printed, through ``review.policy``.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from caseorg_core.chats.models import TranscriptTranslation, TranscriptTranslationReview, TranslationLayer
from caseorg_core.chats.services import transcript_translations as tt
from caseorg_core.chats.services import translations

Status = translations.Status
APPROVED = (Status.APPROVED, Status.EDITED)
AI_METHODS = (TranslationLayer.Method.LOCAL_AI, TranslationLayer.Method.HOSTED_AI)
REASONS = (("outdated", "made from an earlier text of the transcript"), ("rejected", "rejected"),
           ("to_review", "still to review"))


@dataclass
class LeftOut:
    """How many translations of printed transcripts were not printed, by reason."""
    counts: dict[str, int] = field(default_factory=lambda: {k: 0 for k, _ in REASONS})

    def add(self, other: "LeftOut") -> None:
        for k, n in other.counts.items():
            self.counts[k] += n

    @property
    def total(self) -> int:
        return sum(self.counts.values())


def _reviewed(rows: list[TranscriptTranslation]) -> dict[int, TranscriptTranslationReview]:
    """Translation id -> its latest approving or editing entry in the review log."""
    out = {}
    for r in (TranscriptTranslationReview.objects.filter(translation__in=rows, status__in=APPROVED)
              .select_related("decided_by").order_by("id")):
        out[r.translation_id] = r
    return out


def label(layer: TranslationLayer, layer_label: str, row: TranscriptTranslation,
          review: TranscriptTranslationReview | None) -> str:
    method = translations.row_method_label(layer_label, row)
    if row.provider and row.model_id and layer.method in AI_METHODS:
        method += f" ({row.model_id})"
    who = review.decided_by.get_username() if review is not None and review.decided_by_id else "unknown"
    when = f" on {review.created_at:%Y-%m-%d}" if review is not None else ""
    machine = "machine translation, " if row.provider and layer.method in AI_METHODS else ""
    return (f"Translation of the transcript · into {layer.target_language} ({layer_label} layer) · {method} · "
            f"reviewed by {who}{when} · {machine}not a certified translation")


def translated(layer: TranslationLayer, layer_label: str, spoken: dict[int, dict]) -> tuple[dict[int, dict], LeftOut]:
    """``spoken``: {media file id: the printed transcript, with its ``id``}. Returns {media file id: {"label",
    "text"}} for the translations to print, and what was left out."""
    left = LeftOut()
    if not spoken:
        return {}, left
    printed = {m: s["id"] for m, s in spoken.items()}
    rows = list(TranscriptTranslation.objects.filter(layer=layer, transcript__media_id__in=list(printed))
                .select_related("transcript"))
    current = {r.transcript.media_id: r for r in rows if r.transcript_id == printed[r.transcript.media_id]}
    earlier = {r.transcript.media_id for r in rows if r.transcript_id != printed[r.transcript.media_id]}
    ok = []
    for media_id in printed:
        row = current.get(media_id)
        if row is None:
            if media_id in earlier:  # only a translation of a transcript that is no longer the checked one
                left.counts["outdated"] += 1
        elif row.status == Status.REJECTED:
            left.counts["rejected"] += 1
        elif tt.outdated(row):
            left.counts["outdated"] += 1
        elif row.status not in APPROVED:
            left.counts["to_review"] += 1
        else:
            ok.append(row)
    reviews = _reviewed(ok)
    return ({r.transcript.media_id: {"label": label(layer, layer_label, r, reviews.get(r.id)), "text": r.text}
             for r in ok}, left)


def words(asked: bool, printed: int, left: LeftOut) -> str:
    """The sentence of the copy's notes about translations of transcripts; "" when they were not asked for."""
    if not asked:
        return ""
    out = ("A transcript's translation is printed under it only when it was approved and made from the transcript's "
           "text as printed; it is labelled with how it was made and who reviewed it, and is not a certified "
           "translation." if printed else "No translation of a transcript is printed.")
    if left.total:
        why = ", ".join(f"{n} {w}" for k, w in REASONS if (n := left.counts[k]))
        out += f" {left.total} {'translation' if left.total == 1 else 'translations'} of transcripts left out: {why}."
    return out
