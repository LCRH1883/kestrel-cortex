"""The built-in model's helper process, with a stand-in for the model: one per process, in turns, and never left behind."""

import json
import multiprocessing
import os
import signal
import subprocess
import sys
import time

import pytest

from caseorg_core.platform import model_helper
from caseorg_core.platform.processes import is_running

from .services import embedded
from .services import embedded_model as engine

pytestmark = pytest.mark.skipif(os.name != "posix", reason="The built-in model is not offered on Windows.")
# The real engine with a stand-in for the model.
ENGINE = """
import sys, time
exec(compile(open({engine!r}).read(), "engine", "exec"))
folder = Path({folder!r})
_files = lambda: (folder / "manifest", folder / "model")
IDLE_S, QUIET_S, TURN_S = {times}

def complete(messages, *, schema=None):
    global _model
    _model = "loaded"
    text = messages[0]["content"]
    if text == "crash":
        os._exit(3)
    if text == "refuse":
        raise EmbeddedInferenceError("The embedded model did not finish a JSON response.")
    if text.startswith("slow"):
        time.sleep(float(text.split()[1]))
    os.write(1, bytes([33, 10]))  # as the runtime writes past Python
    print("noise")
    return json.dumps(dict(pid=os.getpid(), text=text, args=sys.argv[1:], env=sorted(os.environ)))

choose = lambda messages, answers: dict((a, -0.1234567890123456789 * n) for n, a in enumerate(answers, 1))
write_then_choose = lambda messages, answers, *, until: ("Note " + until, dict())
"""


@pytest.fixture
def helper(monkeypatch, tmp_path):
    """Use the stand-in. ``helper(idle, quiet, turn)`` sets its times."""
    for name in ("manifest", "model"):
        (tmp_path / name).write_bytes(b"")

    def write(idle=60, quiet=60, turn=60):
        script = tmp_path / "engine.py"
        script.write_text(ENGINE.format(engine=engine.__file__, folder=str(tmp_path), times=(idle, quiet, turn)))
        monkeypatch.setattr(embedded._helper, "engine", script)
        return script

    embedded._helper.close()
    write()
    yield write
    embedded._helper.close()


def ask(text="hello"):
    return json.loads(embedded.complete([{"role": "user", "content": text}]))


def gone(pid, seconds=8):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if not is_running(pid):
            return True
        time.sleep(0.05)
    return False


def ended(process, seconds=8):
    try:
        return process.wait(seconds)
    except subprocess.TimeoutExpired:
        return "still running"


def test_one_helper_answers_and_gets_neither_secrets_nor_text_in_its_start(helper, monkeypatch):
    monkeypatch.setenv("POSTGRES_PASSWORD", "made-up")
    long = "밤 😀 " * 60_000  # more than a pipe holds
    first, second = ask("one"), ask(long)
    assert first["pid"] == second["pid"] != os.getpid() and second["text"] == long
    assert first["args"] == [str(embedded._helper.engine), str(os.getpid()), "turns"]
    assert set(first["env"]) <= {*model_helper.ENVIRONMENT, "LC_CTYPE", "__CF_USER_TEXT_ENCODING"}
    message = [{"role": "user", "content": "x"}]
    assert embedded.choose(message, ("Y", "N")) == {"Y": -0.1234567890123456789, "N": -0.2469135780246913578}
    assert embedded.write_then_choose(message, ("Y",), until="Answer:") == ("Note Answer:", {})


def test_after_a_crash_the_next_question_starts_a_new_one(helper, caplog):
    first = ask()["pid"]
    with pytest.raises(embedded.EmbeddedInferenceError, match="Embedded inference failed."):
        ask("crash")
    assert "(3)" in caplog.text and "crash" not in caplog.text
    assert ask()["pid"] != first
    os.kill(embedded._helper.process.pid, signal.SIGKILL)  # between two questions
    ended(embedded._helper.process)
    with pytest.raises(embedded.EmbeddedInferenceError):
        ask()
    assert ask()["text"] == "hello"


def test_a_refusal_keeps_its_words_and_the_helper(helper):
    first = ask()["pid"]
    with pytest.raises(embedded.EmbeddedInferenceError, match="did not finish a JSON response"):
        ask("refuse")
    assert ask()["pid"] == first


def test_an_answer_that_takes_too_long_is_stopped(helper, monkeypatch):
    first = ask()["pid"]
    monkeypatch.setattr(embedded._helper, "answer_s", 0.3)
    started = time.monotonic()
    with pytest.raises(embedded.EmbeddedInferenceError):
        ask("slow 30")
    assert time.monotonic() - started < 5 and not is_running(first)
    monkeypatch.setattr(embedded._helper, "answer_s", 30)
    assert ask()["text"] == "hello"


def test_it_ends_when_nothing_is_asked(helper):
    helper(idle=0.5)
    ask()
    first = embedded._helper.process
    assert ended(first) == 0
    assert ask()["pid"] != first.pid


def test_a_helper_that_cannot_find_the_model_says_so(helper, tmp_path):
    (tmp_path / "model").unlink()
    with pytest.raises(embedded.EmbeddedInferenceError, match="pinned embedded model is unavailable"):
        ask()


OTHER = """
import sys
from pathlib import Path
from caseorg_core.ai.services import embedded
embedded._helper.engine = Path(sys.argv[1])
embedded._helper.wait_s = 30
for line in sys.stdin:
    try:
        print(embedded.complete([dict(role="user", content=line.strip())]), flush=True)
    except embedded.EmbeddedInferenceError as exc:
        print("null", flush=True)
"""


@pytest.fixture
def other(helper):
    """Another process of the app. Call it with a question; ``read`` gives the answer."""
    process = subprocess.Popen([sys.executable, "-c", OTHER, str(embedded._helper.engine)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               text=True, env={**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)})
    process.say = lambda text: (process.stdin.write(text + "\n"), process.stdin.flush())
    process.read = lambda: json.loads(process.stdout.readline())
    yield process
    process.kill()
    process.communicate()


@pytest.mark.parametrize("doing", ["nothing", "slow 60"])
def test_it_ends_when_the_app_is_killed(other, doing):
    other.say("hello")
    pid = other.read()["pid"]
    if doing != "nothing":
        other.say(doing)
        time.sleep(0.5)
    assert is_running(pid)
    other.kill()
    other.wait()
    assert gone(pid)


def test_two_processes_take_turns_and_never_have_the_model_at_once(helper, other):
    helper(quiet=0.3)
    mine = ask()["pid"]
    first = embedded._helper.process
    other.say("hello")
    theirs = other.read()["pid"]
    assert ended(first) == 0 and theirs != mine, "the quiet one gave it up"
    assert ask()["pid"] not in (mine, theirs)
    other.say("hello")
    assert other.read()["pid"] != theirs, "and so did the other"


def test_a_busy_process_gives_up_the_model_when_its_turn_is_over(helper, other):
    helper(turn=1)
    ask()
    other.say("hello")
    helpers, until = set(), time.monotonic() + 20
    while time.monotonic() < until and len(helpers) < 3:
        helpers.add(ask("slow 0.05")["pid"])
        if len(helpers) == 2:
            other.say("hello")
    assert len(helpers) == 3, "it had to wait for its turn twice, and no question was lost"
    assert other.read()["text"] == other.read()["text"] == "hello"


def _in_a_fork(answers):
    answers.put(ask()["pid"])


def test_a_forked_process_starts_its_own(helper):
    helper(quiet=0.3)
    mine = ask()["pid"]
    fork = multiprocessing.get_context("fork")
    answers = fork.Queue()
    child = fork.Process(target=_in_a_fork, args=(answers,))
    child.start()
    theirs = answers.get(timeout=30)
    child.join(10)
    assert theirs != mine and gone(theirs)
    assert ask()["text"] == "hello"
