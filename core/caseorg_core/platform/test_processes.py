"""Asking about and stopping other processes, and keeping the shipped code loadable on Windows."""

import ast
import ctypes
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import caseorg_core
from caseorg_core.platform import processes

UNIX_ONLY = {"resource", "fcntl", "pwd", "grp", "termios", "pty", "tty", "posix", "syslog"}


def test_a_running_and_an_ended_process():
    assert processes.is_running(os.getpid())
    child = subprocess.Popen([sys.executable, "-c", ""])
    child.wait()
    assert not processes.is_running(child.pid)
    assert not any(processes.is_running(pid) for pid in (0, -1, None, "12", 2**80))


def test_ending_a_group_stops_what_the_program_started():
    code = ("import subprocess,sys,time;c=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);"
            "print(c.pid,flush=True);time.sleep(60)")
    proc = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, **processes.own_group())
    grandchild = int(proc.stdout.readline())
    assert os.getpgid(grandchild) == proc.pid
    processes.end_group(proc)
    assert proc.wait(timeout=10) < 0
    assert proc.stdout.read() == ""  # the pipe closes only when the grandchild has ended too


class _Kernel:
    """Stands in for kernel32: each call is a plain object so the module can set its argument types."""

    def __init__(self, handle, state):
        self.closed = []
        self.OpenProcess = self._call(lambda *_: handle)
        self.WaitForSingleObject = self._call(lambda *_: state)
        self.CloseHandle = self._call(self.closed.append)

    @staticmethod
    def _call(fn):
        class Call(SimpleNamespace):
            def __call__(self, *args):
                return fn(*args)
        return Call()


@pytest.mark.parametrize(("handle", "state", "error", "running"), [
    (7, 0x102, 0, True), (7, 0, 0, False), (None, 0, 5, True), (None, 0, 87, False),
])
def test_on_windows_asking_never_sends_a_signal(monkeypatch, handle, state, error, running):
    kernel = _Kernel(handle, state)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_a, **_k: kernel, raising=False)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: error, raising=False)
    monkeypatch.setattr(os, "kill", lambda *_: pytest.fail("os.kill(pid, 0) is Ctrl-C on Windows"))
    assert processes.is_running(1234) is running
    assert kernel.closed == ([handle] if handle else [])


@pytest.fixture
def windows(monkeypatch):
    """The Windows branches of this module only; the flags themselves exist on Windows alone."""
    monkeypatch.setattr(processes, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(processes, "own_group", lambda: {"start_new_session": True})
    monkeypatch.setattr(processes, "end_group", lambda proc: os.killpg(proc.pid, 9))


def test_running_a_helper_on_windows_reads_utf8_and_reports_as_usual(windows):
    code = "import sys;sys.stdout.buffer.write(sys.stdin.buffer.read()+b'\\xff');sys.exit(3)"
    done = processes.run([sys.executable, "-c", code], input="서울", capture_output=True, text=True, timeout=30)
    assert (done.returncode, done.stdout, done.stderr) == (3, "서울\ufffd", "")
    raw = processes.run([sys.executable, "-c", code], input=b"x", stdout=subprocess.PIPE)
    assert (raw.stdout, raw.stderr) == (b"x\xff", None)
    with pytest.raises(subprocess.CalledProcessError):
        processes.run([sys.executable, "-c", code], input=b"", stdout=subprocess.PIPE, check=True)


def test_a_time_limit_on_windows_also_ends_what_the_helper_started(windows):
    code = ("import subprocess,sys,time;subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);"
            "time.sleep(60)")
    began = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        processes.run([sys.executable, "-c", code], capture_output=True, timeout=1)
    assert time.monotonic() - began < 30


def test_a_hand_made_environment_names_the_windows_folder(monkeypatch, tmp_path):
    assert processes.system_env(tmp_path) == {}
    monkeypatch.setattr(processes, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setenv("SYSTEMROOT", r"D:\Windows")
    assert processes.system_env() == {"SYSTEMROOT": r"D:\Windows"}
    assert processes.system_env(tmp_path)["TEMP"] == str(tmp_path)


def test_a_folder_name_helpers_cannot_read_gets_its_short_name(monkeypatch):
    folder = r"C:\Users\서울\Temp"
    assert processes.plain_path(folder) == folder
    monkeypatch.setattr(processes, "sys", SimpleNamespace(platform="win32"))

    def short(text, room, size):
        room.value = r"C:\Users\6A3C~1\Temp"
        return len(room.value) if text == folder else 0

    kernel = SimpleNamespace(GetShortPathNameW=_Kernel._call(short))
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_a, **_k: kernel, raising=False)
    assert processes.plain_path(folder) == r"C:\Users\6A3C~1\Temp"
    assert processes.plain_path(r"C:\없음") == r"C:\없음"  # no short name: unchanged
    assert processes.plain_path(r"C:\Temp") == r"C:\Temp"


def test_there_is_no_job_object_outside_windows():
    assert processes.end_helpers_with_this_process() is False


# These run only on a Mac, on the server, or for AI agents, which the Windows app refuses.
NOT_ON_WINDOWS = {"disk_encryption.py", "pdf_vision.py", "pdf_review_runtime.py", "backup_export.py",
                  "agent_runner.py", "agent_installer.py", "agent_sign_in.py"}


def test_helpers_are_started_in_one_place_and_text_files_name_their_encoding():
    problems = []
    for path, tree in _shipped():
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            called, keywords = ast.unparse(node.func), {k.arg for k in node.keywords}
            where = f"{path.name}:{node.lineno}"
            if called in ("subprocess.run", "subprocess.Popen") and path.name not in NOT_ON_WINDOWS | {"processes.py"}:
                if not any(k.arg is None and "own_group" in ast.unparse(k.value) for k in node.keywords):
                    problems.append(f"{where}: {called}; use processes.run")
            if called.endswith((".read_text", ".write_text")) and "encoding" not in keywords:
                problems.append(f"{where}: {called} without encoding")
    assert problems == []


def _shipped():
    for path in sorted(Path(caseorg_core.__file__).parent.rglob("*.py")):
        if "test" not in path.name and "migrations" not in path.parts:
            yield path, ast.parse(path.read_text())


def test_shipped_code_loads_on_windows_and_never_sends_signal_zero():
    problems = []
    for path, tree in _shipped():
        for node in tree.body:
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else (
                [node.module or ""] if isinstance(node, ast.ImportFrom) and not node.level else [])
            problems += [f"{path.name}: imports {n} when it loads" for n in names if n.split(".")[0] in UNIX_ONLY]
        if path.name == "processes.py":
            continue
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and ast.unparse(node.func) == "os.kill" and len(node.args) == 2
                    and isinstance(node.args[1], ast.Constant) and node.args[1].value == 0):
                problems.append(f"{path.name}:{node.lineno}: os.kill(pid, 0); use processes.is_running")
    assert problems == []
