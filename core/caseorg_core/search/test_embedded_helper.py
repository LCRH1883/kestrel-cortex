"""Meaning search in its helper process, with a stand-in for the model. The helper itself: ``ai/test_embedded_helper.py``."""

import multiprocessing
import os
import time
from queue import Empty

import pytest

from caseorg_core.ai.services import embedded as language
from caseorg_core.ai.services.local_embeddings import BGE_DIMENSIONS, LocalEmbeddingError

from . import embedded
from . import embedded_model as engine

pytestmark = pytest.mark.skipif(os.name != "posix", reason="The embedded model is not offered on Windows.")
# The real engine with a stand-in for the model. The first number of a vector is the process that made it.
ENGINE = """
import time
exec(compile(open({engine!r}).read(), "engine", "exec"))
model_path = lambda: Path({folder!r}) / "model"
IDLE_S = {idle}

def embed(text, **options):
    if text == "crash":
        os._exit(3)
    if text == "refuse":
        raise RuntimeError("private words")
    if text == "short":
        return [1.0]
    time.sleep(0.02)
    return [float(os.getpid()), 0.1234567890123456789] + [0.0] * (DIMENSIONS - 2)

def _load():
    global _loaded
    if not model_path().exists():
        raise Unavailable(NOT_THERE)
    _loaded = _loaded or (model_path(), None, type("Model", (), dict(embed=staticmethod(embed))))
    return _loaded[2]

replaced = lambda: False
"""


@pytest.fixture
def helper(monkeypatch, tmp_path):
    folder = tmp_path / "blobs"
    folder.mkdir()
    (folder / "model").write_bytes(b"")

    def write(idle=60):
        script = tmp_path / "engine.py"
        script.write_text(ENGINE.format(engine=engine.__file__, folder=str(folder), idle=idle))
        monkeypatch.setattr(embedded._helper, "engine", script)

    embedded._helper.close()
    write()
    yield write
    embedded._helper.close()


def pid(text="made-up"):
    return int(embedded.EmbeddedBgeM3().embed([text])[0][0])


def test_vectors_come_back_to_the_last_digit_from_another_process(helper):
    model = embedded.EmbeddedBgeM3()
    model.check_model()
    one, two = model.embed(["밤 😀", "two"])
    assert one == two and len(one) == BGE_DIMENSIONS and one[1] == 0.1234567890123456789
    assert one[0] == embedded._helper.process.pid != os.getpid()


@pytest.mark.parametrize(("text", "says"), [
    ("refuse", "could not embed the selected text"), ("crash", "could not embed the selected text"), ("short", "invalid vector")])
def test_every_fault_is_the_error_search_knows_and_the_next_search_works(helper, caplog, text, says):
    with pytest.raises(LocalEmbeddingError, match=says) as fault:
        pid(text)
    assert "private" not in str(fault.value) + caplog.text
    assert pid()


def test_a_missing_model_says_so(helper, tmp_path):
    (tmp_path / "blobs" / "model").unlink()
    with pytest.raises(LocalEmbeddingError, match="pinned desktop BGE-M3 model is unavailable"):
        embedded.EmbeddedBgeM3().check_model()


def _work(until, answers):
    while time.monotonic() < until.value:
        answers.put(pid())


def test_a_search_and_two_forked_workers_do_not_wait_for_each_other(helper):
    fork = multiprocessing.get_context("fork")
    until, answers = fork.Value("d", time.monotonic() + 60), fork.Queue()
    workers = [fork.Process(target=_work, args=(until, answers)) for _ in range(2)]
    [worker.start() for worker in workers]
    try:
        theirs, mine = set(), pid()
        while len(theirs) < 2:
            theirs.add(answers.get(timeout=20))
        assert mine not in theirs and {pid() for _ in range(5)} == {mine}, "each has its own"
    finally:
        until.value = 0
        while any(worker.is_alive() for worker in workers):
            try:
                answers.get(timeout=0.2)
            except Empty:
                pass  # it is only emptied so that the workers can end
        [worker.join() for worker in workers]


def test_the_memory_is_freed_when_nobody_searches(helper):
    helper(idle=0.3)
    first = pid()
    assert embedded._helper.process.wait(8) == 0
    assert pid() != first


def test_only_the_large_language_model_takes_turns():
    assert language._helper.turns and not embedded._helper.turns
