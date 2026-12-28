"""The sound of a recording, read a piece at a time: the first sound track as one channel of 16-bit samples.

PyAV decodes it (no system ffmpeg). A sound track that starts late, or has a gap, is filled with silence, so a place in
the samples is the same time as in the player. Always read from the beginning: jumping into some formats gives a time
that is only roughly right.
"""

from __future__ import annotations

import io
import wave
from collections.abc import Iterator

GAP_S = 0.1  # a smaller difference is rounding in the file's own times


NEAR_S = 30  # what the model hears at once: its last line this close to the end of a part is heard again in the next
TAIL_S = 2.0  # after silence at the end of a part: a word begun there may not have been heard
PAUSE_S = 0.2  # a part begins after a pause: the end of a line is often given early, in its last word
LATE_S = 1.0  # the start of a line is sometimes given this much late
HURRIED = 40  # letters a second; nobody speaks this fast, but a model that makes words up in a silence does


class SoundError(Exception):
    """The file's sound can't be read."""


class NoSound(SoundError):
    """The file has no sound track, or an empty one."""


def _no_external_file(*_):
    raise OSError("A recording may not open other files.")


def _open(av, source, standalone):
    if not standalone:
        return av.open(source, "r")
    # The caller has already opened the whole original. Reject playlists, sidecars and nested URLs.
    return av.open(source, "r", io_open=_no_external_file, container_options={
        "protocol_whitelist": "none",
        "format_whitelist": "aac,aiff,amr,asf,avi,caf,flac,matroska,webm,mov,mp4,m4a,3gp,3g2,mj2,mp3,ogg,wav",
    })


def pieces(source, rate: int, *, standalone=False) -> Iterator:
    """The samples of an open file, as numpy arrays (int16) one after the other."""
    try:
        import av
        import numpy as np
    except ImportError as exc:
        raise SoundError("The sound reader is not installed.") from exc
    heard = 0
    try:
        with _open(av, source, standalone) as container:
            if not container.streams.audio:
                raise NoSound("There is no sound track.")
            origin = (container.start_time or 0) / av.time_base
            limit = ((container.duration or 0) / av.time_base + 60) * rate  # a wrong time in a file adds no hours
            resampler = av.AudioResampler(format="s16", layout="mono", rate=rate)
            for frame in container.decode(audio=0):
                if frame.time is not None:
                    due = int((frame.time - origin) * rate)
                    if GAP_S * rate < due - heard and due < limit:
                        while heard < due:
                            size = min(due - heard, rate * 10)
                            yield np.zeros(size, dtype=np.int16)
                            heard += size
                for piece in resampler.resample(frame):
                    samples = piece.to_ndarray().reshape(-1)
                    heard += len(samples)
                    yield samples
            for piece in resampler.resample(None):
                samples = piece.to_ndarray().reshape(-1)
                heard += len(samples)
                yield samples
    except (av.FFmpegError, OSError, ValueError) as exc:
        raise SoundError("The sound can't be read.") from exc
    if not heard:
        raise NoSound("The sound track is empty.")


def length(source, *, standalone=False) -> float | None:
    """The length in seconds the file gives for itself, or None; the file is left at its beginning."""
    try:
        import av

        with _open(av, source, standalone) as container:
            return container.duration / av.time_base if container.duration else None
    except Exception:  # noqa: BLE001 - only the "of 3:02:10" is missing; reading the sound says what is wrong
        return None
    finally:
        source.seek(0)


class Parts:
    """Cuts one reading of the sound into parts, going forward only. A part may begin inside the one before it."""

    RATE = 16000  # what the speech models hear

    def __init__(self, source, *, samples=None):
        import numpy as np

        self._np = np
        self._pieces = pieces(source, self.RATE) if samples is None else iter(samples)
        self._kept = np.zeros(0, dtype=np.int16)
        self._first = 0  # the place in the recording of the first kept sample
        self.ended = False

    def part(self, start_s: float, seconds: float) -> tuple[io.BytesIO | None, float, bool]:
        """(a WAV file of that part, its length in seconds, whether the recording ends in it)."""
        start = round(start_s * self.RATE)
        end = start + round(seconds * self.RATE)
        held, size = [self._kept], len(self._kept)
        while not self.ended and self._first + size <= end:
            piece = next(self._pieces, None)
            if piece is None:
                self.ended = True
                break
            held.append(piece)
            size += len(piece)
            if self._first + size < start:  # not reached yet: nothing to keep
                self._first += size
                held, size = [], 0
        samples = self._np.concatenate(held) if held else self._kept[:0]
        samples = samples[max(0, start - self._first):]
        self._first, self._kept = max(self._first, start), samples
        out = samples[:end - start]
        if not len(out):
            return None, 0.0, True
        wav = io.BytesIO()
        with wave.open(wav, "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(self.RATE)
            f.writeframes(out.tobytes())
        wav.seek(0)
        return wav, len(out) / self.RATE, self.ended and len(samples) <= end - start


def next_start(lines: list[list], length: float, *, near_s=NEAR_S) -> float:
    """Where in a part of ``length`` seconds the next one begins. The lines it will hear again are taken off ``lines``;
    one always stays, so every part gets further."""
    start = None
    while len(lines) > 1:
        a, b, text = lines[-1][:3]
        sure = start is not None and start - b >= PAUSE_S and b - a >= len(text) / HURRIED
        if sure or b <= length - near_s:
            break
        start = a
        lines.pop()
    before = lines[-1][1] if lines else 0.0
    if start is None:
        return max(length - TAIL_S, before)
    return max(min(before + PAUSE_S, start), start - LATE_S)
