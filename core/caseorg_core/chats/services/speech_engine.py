"""The speech-to-text engine behind a small interface, so the rest of the app (and every test) never touches it.

One engine exists: faster-whisper, which runs Whisper models on this machine's processor and decodes the sound
itself (voice-note .opus, .m4a, the sound track of a video) without a system ffmpeg. It is imported only when a
transcript is actually made, so the app starts, and the tests run, without the package. It reads a model from a
folder on disk and never asks the network for anything. There is no hosted engine: sound never leaves the machine.

``engine`` is what the job uses; a test puts a fake there.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO, Protocol

from django.conf import settings

ENGINE_NAME = "faster-whisper"


class SpeechError(Exception):
    """This one file can't be transcribed; the message is the reason shown to the user."""


class EngineUnavailable(Exception):
    """Nothing can be transcribed (the package is missing, the model can't be loaded)."""


class Stopped(Exception):
    """``should_stop`` said so while a file was being worked on. ``result`` is what was heard until then: a voice note's
    is dropped, a long recording goes on from there."""

    def __init__(self, result: Result | None = None):
        super().__init__("stopped")
        self.result = result


@dataclass
class Result:
    language: str
    segments: list[tuple[float, float, str]] = field(default_factory=list)
    language_probability: float | None = None
    duration: float | None = None
    words: list[list[tuple[float, float, str]]] = field(default_factory=list)  # per segment, when asked for

    @property
    def text(self) -> str:
        return " ".join(t for _, _, t in self.segments if t)


class Engine(Protocol):
    name: str

    def available(self) -> bool:
        """Whether the engine can run on this installation."""

    def transcribe(self, audio: BinaryIO, *, model_dir: Path, language: str | None,
                   should_stop: Callable[[], bool], words: bool = False) -> Result:
        """The speech in ``audio`` (any sound or video file, as a seekable stream). ``language`` None = detect.
        ``should_stop`` is asked between segments. ``words`` asks for the timing of each word as well (evidence
        recordings; voice notes do without). Raises SpeechError, EngineUnavailable or Stopped."""


class FasterWhisperEngine:
    name = ENGINE_NAME

    def __init__(self):
        self._loaded: tuple[str, object] | None = None  # one model kept in this worker process

    def available(self) -> bool:
        return importlib.util.find_spec("faster_whisper") is not None

    def _model(self, model_dir: Path):
        key = str(model_dir)
        if self._loaded and self._loaded[0] == key:
            return self._loaded[1]
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise EngineUnavailable("The speech-to-text engine (faster-whisper) is not installed.") from exc
        try:
            model = WhisperModel(key, device="cpu", compute_type=getattr(settings, "SPEECH_COMPUTE_TYPE", "int8"),
                                 cpu_threads=int(getattr(settings, "SPEECH_CPU_THREADS", 0)), local_files_only=True)
        except Exception as exc:  # noqa: BLE001 - whatever the loader raises, the run ends with a reason
            raise EngineUnavailable(f"The speech model can't be loaded ({type(exc).__name__}).") from exc
        self._loaded = (key, model)
        return model

    def transcribe(self, audio: BinaryIO, *, model_dir: Path, language: str | None,
                   should_stop: Callable[[], bool], words: bool = False) -> Result:
        model = self._model(model_dir)
        known = getattr(model, "supported_languages", None)
        if language and known and language not in known:
            raise SpeechError(f"This speech model does not know the language code {language!r}.")
        try:  # the sound is decoded here; the segments are produced as they are read below
            parts, info = model.transcribe(audio, language=language or None, vad_filter=True,
                                           **getattr(settings, "SPEECH_DECODE_OPTIONS", {}),
                                           **({"word_timestamps": True} if words else {}))
        except Exception as exc:  # noqa: BLE001 - PyAV raises many kinds for a file it can't decode
            raise SpeechError("No sound could be read from this file.") from exc
        out: list[tuple[float, float, str]] = []
        timed: list[list[tuple[float, float, str]]] = []
        try:
            for part in parts:
                if should_stop():
                    raise Stopped(Result(language=info.language or "", segments=out, words=timed))
                text = (part.text or "").strip()
                if text:
                    out.append((round(float(part.start), 2), round(float(part.end), 2), text))
                    if words:
                        timed.append([(round(float(w.start), 2), round(float(w.end), 2), (w.word or "").strip())
                                      for w in getattr(part, "words", None) or [] if (w.word or "").strip()])
        except Stopped:
            raise
        except Exception as exc:  # noqa: BLE001
            raise SpeechError(f"The speech could not be transcribed ({type(exc).__name__}).") from exc
        probability = getattr(info, "language_probability", None)
        return Result(language=info.language or "", segments=out, duration=getattr(info, "duration", None),
                      language_probability=None if language else probability, words=timed)


engine: Engine = FasterWhisperEngine()
