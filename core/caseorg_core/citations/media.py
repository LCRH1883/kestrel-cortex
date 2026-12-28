"""Time-range anchors on audio and video evidence (plan CF8): "0:06.0–0:14.5".

A media anchor cites a moment of a recording, not text: ``segments`` is ``[{"start_s", "end_s"}]`` in seconds (to a
tenth). Its ``quote`` is what the newest transcript that was not rejected says in that range, with the words a person
corrected, when there is one, so a citation reads well; the recording stays the evidence. Like every anchor it is never
edited: when the transcript is corrected later, ``transcript_change`` tells the reader and the saved quote stays.
"""

import hashlib

from caseorg_core.documents.models import DocumentVersion

from .models import Anchor

MEDIA_KINDS = (DocumentVersion.Kind.AUDIO, DocumentVersion.Kind.VIDEO)
MAX_RANGE_S = 6 * 3600
MAX_QUOTE_CHARS = 20_000
# Shown for quoted words of a recording. ``Origin.TRANSCRIPTION`` alone does not say who wrote them.
TRANSCRIPT_WORDS = "The recording's transcript"
TRANSCRIPT_NOTE = "From the recording's transcript"
NO_WORDS = "The recording (no words quoted)"


def format_time(seconds: float) -> str:
    """0:06.0, 12:30.5, 1:02:03.0 (tenths, never rounded up past the next second's label)."""
    tenths = int(round(float(seconds) * 10))
    whole, tenth = divmod(tenths, 10)
    hours, rest = divmod(whole, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}.{tenth}"
    return f"{minutes}:{secs:02d}.{tenth}"


def range_label(start: float, end: float) -> str:
    return f"{format_time(start)}–{format_time(end)}"


def _words(segments: list, edits: dict | None = None) -> list[tuple[float, float, str]]:
    """Timed words of a stored transcript with its corrections (``MediaTranscript.word_edits``) applied; a segment
    without word timings counts as one timed piece."""
    edits = edits or {}
    out = []
    for n, seg in enumerate(segments or []):
        a, b, text = float(seg[0]), float(seg[1]), str(seg[2])
        words = seg[3] if len(seg) > 3 and seg[3] else None
        if words:
            out.extend((float(s), float(e), edits.get(f"{n}:{i}", str(w))) for i, (s, e, w) in enumerate(words))
            continue
        parts = text.split()
        if any(f"{n}:{i}" in edits for i in range(len(parts))):
            text = " ".join(edits.get(f"{n}:{i}", part) for i, part in enumerate(parts))
        out.append((a, b, text))
    return out


def heard(version: DocumentVersion, start: float, end: float) -> tuple[str, float | None]:
    """(the transcript's words between start and end, the recording's length) from the transcript shown."""
    from caseorg_core.documents.media_transcribe import latest

    t = latest(version)
    if t is None:
        return "", None
    text = " ".join(w for s, e, w in _words(t.segments, t.word_edits) if e > start and s < end).strip()
    return text[:MAX_QUOTE_CHARS], t.duration_s


def create_media_anchor(*, version: DocumentVersion, start: float, end: float, description: str, user,
                        reuse: bool = False) -> Anchor:
    from .services import AnchorError, _save_anchor

    if version.kind not in MEDIA_KINDS:
        raise AnchorError("A time range can only be cited on an audio or video recording.")
    start, end = round(float(start), 1), round(float(end), 1)
    if not (0 <= start < end):
        raise AnchorError("The end of the range must come after its start.")
    if end - start > MAX_RANGE_S:
        raise AnchorError("A cited range can be at most 6 hours long.")
    quote, duration = heard(version, start, end)
    if duration is not None and start >= duration + 0.5:
        raise AnchorError(f"The range starts after the end of the recording ({format_time(duration)}).")
    return _save_anchor(
        reuse=reuse,
        version=version,
        run=None,
        rendition=None,
        kind=Anchor.Kind.MEDIA,
        segments=[{"start_s": start, "end_s": end}],
        quote=quote,
        quote_sha256=hashlib.sha256(quote.encode("utf-8")).hexdigest() if quote else "",
        description=(description or "").strip(),
        origin=Anchor.Origin.TRANSCRIPTION,
        created_by=user,
    )


def span(anchor: Anchor) -> tuple[float, float]:
    seg = (anchor.segments or [{}])[0]
    return float(seg.get("start_s") or 0), float(seg.get("end_s") or 0)


def locator(anchor: Anchor) -> dict:
    start, end = span(anchor)
    return {"kind": "media", "start_s": start, "end_s": end}


def label(anchor: Anchor) -> str:
    return range_label(*span(anchor))


def words_label(anchor: Anchor) -> str:
    """Where a moment's quoted words come from. A speech model wrote them, perhaps corrected by a person."""
    return TRANSCRIPT_WORDS if anchor.quote else NO_WORDS


def words_note(anchor: Anchor) -> str:
    """The same, beside a quote in a note or Word draft; blank when nothing is quoted."""
    return TRANSCRIPT_NOTE if anchor.quote else ""


def no_words(anchor: Anchor | None) -> str:
    """What stands in for the quote in a note or Word draft when the source has no words there."""
    return "(no words quoted)" if anchor is not None and anchor.kind == Anchor.Kind.MEDIA else "(no text on this page)"


def transcript_change(anchor: Anchor) -> dict | None:
    """``{"now": words}`` when the transcript reads differently from the saved quote; the quote itself never changes.

    None when they agree, when nothing was quoted, or when this installation has no transcript to compare with."""
    from caseorg_core.documents.media_transcribe import latest

    if anchor.kind != Anchor.Kind.MEDIA or not anchor.quote or latest(anchor.version) is None:
        return None
    now, _ = heard(anchor.version, *span(anchor))
    return None if now == anchor.quote else {"now": now}
