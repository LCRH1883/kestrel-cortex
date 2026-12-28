"""Starting, looking at and ending other programs, on macOS, Linux and Windows.

``os.kill(pid, 0)`` asks whether a process exists on macOS and Linux. On Windows the same call sends Ctrl-C, so
nothing else in the app may use it. The Windows branches have run under Wine, not on a Windows computer yet.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys

_SYNCHRONIZE = 0x0010_0000
_STILL_WAITING = 0x102  # WAIT_TIMEOUT: the process has not ended
_ACCESS_DENIED = 5


def is_running(pid: int) -> bool:
    if type(pid) is not int or pid <= 0:
        return False
    if sys.platform == "win32":
        return _is_running_windows(pid)
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except (OSError, OverflowError):
        return False
    return True


def _is_running_windows(pid: int) -> bool:
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.OpenProcess(_SYNCHRONIZE, False, pid)
    if not handle:
        return ctypes.get_last_error() == _ACCESS_DENIED
    try:
        return kernel.WaitForSingleObject(handle, 0) == _STILL_WAITING
    finally:
        kernel.CloseHandle(handle)


def own_group(limits=None) -> dict:
    """``Popen`` options that let ``end_group`` stop a program with everything it starts. ``limits`` is run in the
    child first, where the system has resource limits (not on Windows)."""
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW}
    return {"start_new_session": True, "preexec_fn": limits}


def system_env(work: str | os.PathLike | None = None) -> dict[str, str]:
    """What a program needs in a hand-made environment besides PATH: on Windows its system folder, without which most
    programs do not start, and a temporary folder (``work``). Nothing on macOS and Linux."""
    if sys.platform != "win32":
        return {}
    env = {"SYSTEMROOT": os.environ.get("SYSTEMROOT", r"C:\Windows")}
    if work is not None:
        env |= {"TEMP": plain_path(work), "TMP": plain_path(work)}
    return env


def plain_path(path: str | os.PathLike) -> str:
    """A path that helper programs can open. On Windows many of them read names only in the computer's older local
    encoding, so a Korean folder name fails on an English Windows; Windows keeps a short plain name for such folders."""
    text = os.fspath(path)
    if sys.platform != "win32" or text.isascii():
        return text
    import ctypes
    from ctypes import wintypes

    short = ctypes.WinDLL("kernel32", use_last_error=True).GetShortPathNameW
    short.argtypes = (wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD)
    short.restype = wintypes.DWORD
    room = ctypes.create_unicode_buffer(32768)
    return room.value if 0 < short(text, room, len(room)) < len(room) else text


def run(cmd, *, input=None, timeout=None, check=False, **options) -> subprocess.CompletedProcess:
    """``subprocess.run`` for the app's helper programs. On Windows also: no console window flashes, text is read as
    UTF-8, and a time limit ends whatever the program started (which would otherwise keep the pipes open)."""
    if sys.platform != "win32":
        return subprocess.run(cmd, input=input, timeout=timeout, check=check, **options)
    if options.pop("capture_output", False):
        options |= {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE}
    if input is not None:
        options["stdin"] = subprocess.PIPE
    if options.pop("text", False):
        options = {"encoding": "utf-8", "errors": "replace"} | options
    with subprocess.Popen(cmd, **own_group(), **options) as proc:
        try:
            out, err = proc.communicate(input, timeout=timeout)
        except BaseException:
            end_group(proc)
            raise
    done = subprocess.CompletedProcess(proc.args, proc.returncode, out, err)
    if check:
        done.check_returncode()
    return done


def end_group(proc: subprocess.Popen) -> None:
    """Stop a program started with ``own_group`` and whatever it started, at once."""
    if sys.platform != "win32":
        os.killpg(proc.pid, signal.SIGKILL)
        return
    taskkill = os.path.join(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32", "taskkill.exe")
    try:
        subprocess.run([taskkill, "/PID", str(proc.pid), "/T", "/F"], capture_output=True, timeout=15, check=False)
    except (OSError, subprocess.SubprocessError):
        pass
    if proc.poll() is None:
        proc.kill()


_job = None  # open for as long as this process lives


def end_helpers_with_this_process() -> bool:
    """Windows: everything this process starts from now on ends when it ends, however it ends. There is no process
    group to signal there. Uses a job object that is closed, and with it emptied, by the system."""
    global _job
    if sys.platform != "win32" or _job is not None:
        return _job is not None
    import ctypes
    from ctypes import wintypes

    class Limits(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        _fields_ = [("times", ctypes.c_int64 * 2), ("flags", wintypes.DWORD), ("working_set", ctypes.c_size_t * 2),
                    ("active", wintypes.DWORD), ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD * 2),
                    ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    limits = Limits(flags=0x2000)  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        return False
    if not (kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
            and kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess())):
        kernel.CloseHandle(job)
        return False
    _job = job
    return True
