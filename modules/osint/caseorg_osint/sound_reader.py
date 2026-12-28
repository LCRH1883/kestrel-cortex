"""Only a verified, open file goes into the decoder. Only a duration and mono samples come back."""

from contextlib import contextmanager
import os
from pathlib import Path
import resource
from select import select
import struct
import subprocess
import sys
from time import monotonic

from caseorg_core.documents import media_sound

NO_TRACK = 2
HEADER = struct.Struct("!d")


def decode():
    resource.setrlimit(resource.RLIMIT_CPU, (45, 45))
    if sys.platform == "linux":
        limit = 1536 * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    source, out = sys.stdin.buffer, sys.stdout.buffer
    out.write(HEADER.pack(media_sound.length(source, standalone=True) or 0))
    out.flush()
    try:
        for samples in media_sound.pieces(source, media_sound.Parts.RATE, standalone=True):
            out.write(samples.tobytes())
    except media_sound.NoSound:
        return NO_TRACK
    return 0


def _read(process, amount, deadline):
    if not select([process.stdout], [], [], max(0, min(30, deadline - monotonic())))[0]:
        raise media_sound.SoundError("Reading the audio took too long.")
    return os.read(process.stdout.fileno(), amount)


def _samples(process, deadline):
    import numpy as np

    rest = b""
    while data := _read(process, 65536, deadline):
        data = rest + data
        size = len(data) - len(data) % 2
        yield np.frombuffer(data[:size], dtype=np.int16)
        rest = data[size:]
    try:
        code = process.wait(timeout=2)
    except subprocess.TimeoutExpired as exc:
        raise media_sound.SoundError("Reading the audio took too long.") from exc
    if code == NO_TRACK:
        raise media_sound.NoSound("The recording has no audio track or the track is empty.")
    if code or rest:
        raise media_sound.SoundError("The audio track could not be decoded.")


@contextmanager
def read_sound(recording, deadline):
    """Stream forward, keeping only the current part. Close the decoder on a stop, timeout or failed check."""
    paths = (Path(__file__).resolve().parents[1], Path(media_sound.__file__).resolve().parents[2])
    env = {"PYTHONPATH": os.pathsep.join(map(str, paths)), "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1",
           "PYTHONDONTWRITEBYTECODE": "1"}
    with subprocess.Popen([sys.executable, "-m", "caseorg_osint.sound_reader"], env=env, stdin=recording,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0) as process:
        try:
            header = _read(process, HEADER.size, deadline)
            if len(header) != HEADER.size:
                raise media_sound.SoundError("The audio decoder could not read this recording.")
            seconds, = HEADER.unpack(header)
            yield seconds, media_sound.Parts(None, samples=_samples(process, deadline))
        finally:
            if process.poll() is None:
                process.kill()


if __name__ == "__main__":
    sys.exit(decode())
