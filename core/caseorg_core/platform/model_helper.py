"""A model in a helper process of its own. ``Helper`` is the app's side; run as a program this file is the helper itself.

A process forked from another, as the background workers are, cannot safely use a Mac's graphics processor: the model
then fails, or ends the whole worker. So a model runs in a newly started process, ``python -I -B model_helper.py
<engine> <parent> <turns or own>``. That one knows nothing of the app: no settings, no database, no secrets. A question
comes in as one line of JSON on standard input and the answer goes out on standard output. Nothing is written to disk,
and neither the text nor the reason for a failure is logged.

Each of the app's processes has at most one helper for a model. For a large model the helpers take turns, so it is in
memory once. For a small one that people wait for (``turns=False``) each has a copy of its own. A helper that takes
turns has the model only while it holds a lock on the second of the engine's ``files()``. One that waits for its turn
holds a lock on the first, which the one with the model looks for between questions. The system drops both locks when a
process ends, however it ends. A helper has the model for as long as it lives; giving it up means ending.

An engine is a file with only the standard library and the model's runtime, loaded by its path. It has ``Unavailable``
(its error), ``files()`` (for turns), ``answer(question)``, ``loaded()``, ``replaced()`` (the model file changed), and
the times ``IDLE_S`` (without a question: free the memory) and, for turns, ``QUIET_S`` (without a question while another
process waits) and ``TURN_S`` (with questions coming in while another process waits).
"""

import importlib.util
import json
import logging
import os
import queue
import subprocess
import sys
import threading
import time
import weakref
from pathlib import Path

log = logging.getLogger(__name__)
# All a helper gets of the app's environment. Passwords and keys stay there.
ENVIRONMENT = ("HOME", "LANG", "LC_ALL", "TMPDIR", "LD_LIBRARY_PATH")
_all = weakref.WeakSet()


class Helper:
    """This process's helper for one model, started when it is first asked something."""

    def __init__(self, engine: Path, error: type[Exception], failed: str, *, name: str, wait_s: float, answer_s: float,
                 turns: bool = True):
        """``failed``: the words of the error when there is no answer. ``name``: for the log. ``wait_s``: for the turn with
        the model. ``answer_s``: for one answer, with loading the model. ``turns``: with the helpers of other processes."""
        self.engine, self.error, self.failed, self.name = engine, error, failed, name
        self.wait_s, self.answer_s, self.turns = wait_s, answer_s, turns
        self.forget()
        _all.add(self)

    def forget(self) -> None:
        """After a fork: the helper belongs to the process that was forked, and so does its lock."""
        self.lock, self.process = threading.Lock(), None

    def start(self):
        from . import processes  # not at the top: run as a program, this file is alone

        return subprocess.Popen(
            [sys.executable, "-I", "-B", __file__, str(self.engine), str(os.getpid()), "turns" if self.turns else "own"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env={**{name: os.environ[name] for name in ENVIRONMENT if name in os.environ}, **processes.system_env()},
            **processes.own_group())

    def _line(self, seconds: float, question: bytes | None = None) -> bytes:
        """The helper's next line, or b"" when it ended. It is ended when it takes too long."""
        limit = threading.Timer(max(seconds, 0), self.process.kill)
        limit.start()
        try:
            if question is not None:
                self.process.stdin.write(question)
                self.process.stdin.flush()
            return self.process.stdout.readline()
        except OSError:
            return b""  # it ended before it read the question
        finally:
            limit.cancel()

    def end(self) -> int | None:
        """End the helper. Its exit code: 0 when it had ended by itself."""
        process, self.process = self.process, None
        if process is None:
            return None
        try:
            return process.wait(1)
        except subprocess.TimeoutExpired:
            process.kill()
            return process.wait()
        finally:
            for pipe in (process.stdin, process.stdout):
                try:
                    pipe.close()
                except OSError:
                    pass

    def close(self) -> None:
        if self.process is not None:
            self.process.kill()
            self.end()

    def ask(self, question):
        try:
            line = json.dumps(question).encode() + b"\n"
        except (ValueError, TypeError):
            raise self.error(self.failed) from None
        until = time.monotonic() + self.wait_s
        with self.lock:
            try:
                while True:
                    if self.process is None:
                        self.process = self.start()
                    first = self._line(until - time.monotonic(), line)
                    if first:
                        break
                    # A helper that gave the model to another process ended by itself. The question was not started.
                    if (code := self.end()) != 0 or time.monotonic() >= until:
                        log.warning("The helper for %s ended before it answered (%s).", self.name, code)
                        raise self.error(self.failed)
                reply = json.loads(first)
                if reply == "started":
                    answered = self._line(self.answer_s)
                    if not answered:
                        log.warning("The helper for %s ended in the middle of an answer (%s).", self.name, self.end())
                        raise self.error(self.failed)
                    reply = json.loads(answered)
            except self.error:
                raise
            except BaseException as exc:
                self.end()  # an answer that was not read must not become the answer to the next question
                if isinstance(exc, (OSError, ValueError)):
                    raise self.error(self.failed) from None
                raise
        if "error" in reply:
            raise self.error(reply["error"])
        return reply["answer"]


def _forget_all() -> None:
    for helper in list(_all):
        helper.forget()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_forget_all)


# ------------------------------------------------------------------ the helper process


class _Turn:
    """This process's turn with the model. Held until the process ends."""

    def __init__(self, engine):
        import fcntl

        self._lock, self.since = fcntl, 0.0
        try:
            self._waiting, self._model = (os.open(path, os.O_RDONLY) for path in engine.files())
        except OSError:
            raise engine.Unavailable(engine.NOT_THERE) from None

    def wait(self) -> None:
        self._lock.flock(self._waiting, self._lock.LOCK_EX)
        self._lock.flock(self._model, self._lock.LOCK_EX)
        self._lock.flock(self._waiting, self._lock.LOCK_UN)
        self.since = time.monotonic()

    def somebody_waits(self) -> bool:
        try:
            self._lock.flock(self._waiting, self._lock.LOCK_EX | self._lock.LOCK_NB)
        except BlockingIOError:
            return True
        self._lock.flock(self._waiting, self._lock.LOCK_UN)
        return False


def _end_with(parent: int) -> None:
    """End at once when the app's process is gone, also in the middle of an answer."""
    while os.getppid() == parent:
        time.sleep(1)
    os._exit(0)


def _read_questions(lines, questions) -> None:
    for line in lines:
        questions.put(line)
    os._exit(0)  # the app's process closed its end, or ended


def serve(engine, parent: int, turns: bool = True) -> None:
    """Answer questions until it is time to free the model. Each gets a line when its work starts, then its answer."""
    answers = os.fdopen(os.dup(1), "w", encoding="ascii")
    nowhere = os.open(os.devnull, os.O_WRONLY)
    os.dup2(nowhere, 1)  # the runtime's own messages must not get among the answers
    questions = queue.Queue()
    for target, given in ((_end_with, (parent,)), (_read_questions, (sys.stdin.buffer, questions))):
        threading.Thread(target=target, args=given, daemon=True).start()

    def say(value) -> None:
        answers.write(json.dumps(value) + "\n")
        answers.flush()

    turn, last = None, time.monotonic()
    while True:
        try:
            line = questions.get(timeout=0.2)
        except queue.Empty:
            line = None
        quiet = time.monotonic() - last
        if turn and (line is None and quiet >= engine.QUIET_S or time.monotonic() - turn.since >= engine.TURN_S) and (
                turn.somebody_waits()):
            return  # a question that just came in was not started, so the app asks it again
        if line is None:
            if quiet >= engine.IDLE_S:
                return
            continue
        try:
            if turns and turn is None:
                turn = _Turn(engine)
                turn.wait()
            elif engine.replaced():
                return  # start again with a lock on the new file
            say("started")
            say({"answer": engine.answer(json.loads(line))})
        except engine.Unavailable as exc:
            say({"error": str(exc)})
            if not engine.loaded():
                return  # nothing loaded, so do not keep others waiting
        last = time.monotonic()


def _load_engine(path: str):
    spec = importlib.util.spec_from_file_location("engine", path)
    engine = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(engine)
    return engine


if __name__ == "__main__":
    ended = 1
    try:
        serve(_load_engine(sys.argv[1]), int(sys.argv[2]), sys.argv[3] == "turns")
        ended = 0
    finally:
        os._exit(ended)  # 0 only for giving up the model: then the app may ask again
