"""Run one command under a Linux Landlock file-system sandbox, then exec it. Standard library only.

    python -I landlock_exec.py --allow rx:/usr --allow rw:/agent-data/scratch/r1 -- codex exec ...

Modes: ``ro`` read, ``rx`` read and execute, ``rw`` read, write, create and delete, ``dev`` read, write and
device ioctls (terminals). Every other path on every file system (``/vault``, ``/backups``, ``/app``, other
processes' ``/proc`` entries) cannot be opened by the command or by anything it starts. Landlock is inherited
across fork and exec and cannot be lifted by the sandboxed process.

Fails closed: if the kernel has no Landlock, or any step fails, it exits 126 and never runs the command
unconfined. Missing paths are skipped (a rule cannot be added for a path that does not exist).
"""

from __future__ import annotations

import ctypes
import os
import sys

SYS_CREATE_RULESET, SYS_ADD_RULE, SYS_RESTRICT_SELF = 444, 445, 446  # same number on x86_64 and arm64
CREATE_RULESET_VERSION = 1
RULE_PATH_BENEATH = 1
PR_SET_NO_NEW_PRIVS = 38
O_PATH = 0o10000000
EXIT_REFUSED = 126

EXECUTE, WRITE_FILE, READ_FILE, READ_DIR = 1 << 0, 1 << 1, 1 << 2, 1 << 3
REMOVE_DIR, REMOVE_FILE, MAKE_CHAR, MAKE_DIR = 1 << 4, 1 << 5, 1 << 6, 1 << 7
MAKE_REG, MAKE_SOCK, MAKE_FIFO, MAKE_BLOCK, MAKE_SYM = 1 << 8, 1 << 9, 1 << 10, 1 << 11, 1 << 12
REFER, TRUNCATE, IOCTL_DEV = 1 << 13, 1 << 14, 1 << 15  # ABI 2, 3 and 5

FILE_ONLY = EXECUTE | WRITE_FILE | READ_FILE | TRUNCATE | IOCTL_DEV
MODES = {
    "ro": READ_FILE | READ_DIR,
    "rx": READ_FILE | READ_DIR | EXECUTE,
    "rw": READ_FILE | READ_DIR | EXECUTE | WRITE_FILE | REMOVE_DIR | REMOVE_FILE | MAKE_DIR | MAKE_REG
    | MAKE_SOCK | MAKE_FIFO | MAKE_SYM | REFER | TRUNCATE,
    "dev": READ_FILE | READ_DIR | WRITE_FILE | TRUNCATE | IOCTL_DEV,
}


class _PathBeneath(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("allowed_access", ctypes.c_uint64), ("parent_fd", ctypes.c_int32)]


class _RulesetAttr(ctypes.Structure):
    _fields_ = [("handled_access_fs", ctypes.c_uint64)]


def _libc():
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    return libc


def abi_version() -> int:
    """The kernel's Landlock ABI version, or 0 when Landlock is missing or disabled (or not Linux)."""
    if not sys.platform.startswith("linux"):
        return 0
    try:
        res = _libc().syscall(ctypes.c_long(SYS_CREATE_RULESET), None, ctypes.c_size_t(0),
                              ctypes.c_uint32(CREATE_RULESET_VERSION))
    except (OSError, AttributeError):
        return 0
    return int(res) if res > 0 else 0


def handled_access(abi: int) -> int:
    mask = (1 << 13) - 1
    if abi >= 2:
        mask |= REFER
    if abi >= 3:
        mask |= TRUNCATE
    if abi >= 5:
        mask |= IOCTL_DEV
    return mask


def restrict(rules: list[tuple[str, str]]) -> None:
    """Confine this process (and everything it later runs) to ``rules``. Raises OSError on any failure."""
    abi = abi_version()
    if abi < 1:
        raise OSError("Landlock is not available in this kernel.")
    libc = _libc()
    handled = handled_access(abi)
    attr = _RulesetAttr(handled)
    ruleset_fd = libc.syscall(ctypes.c_long(SYS_CREATE_RULESET), ctypes.byref(attr),
                              ctypes.c_size_t(ctypes.sizeof(attr)), ctypes.c_uint32(0))
    if ruleset_fd < 0:
        raise OSError(ctypes.get_errno(), "landlock_create_ruleset failed")
    try:
        for mode, path in rules:
            if mode not in MODES:
                raise OSError(f"Unknown sandbox mode: {mode}")
            try:
                fd = os.open(path, O_PATH | os.O_CLOEXEC)
            except FileNotFoundError:
                continue
            try:
                access = MODES[mode] & handled
                if not os.path.isdir(path):
                    access &= FILE_ONLY
                rule = _PathBeneath(access, fd)
                res = libc.syscall(ctypes.c_long(SYS_ADD_RULE), ctypes.c_int(ruleset_fd),
                                   ctypes.c_int(RULE_PATH_BENEATH), ctypes.byref(rule), ctypes.c_uint32(0))
                if res < 0:
                    raise OSError(ctypes.get_errno(), f"landlock_add_rule failed for {path}")
            finally:
                os.close(fd)
        if libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
            raise OSError(ctypes.get_errno(), "prctl(PR_SET_NO_NEW_PRIVS) failed")
        if libc.syscall(ctypes.c_long(SYS_RESTRICT_SELF), ctypes.c_int(ruleset_fd), ctypes.c_uint32(0)) < 0:
            raise OSError(ctypes.get_errno(), "landlock_restrict_self failed")
    finally:
        os.close(ruleset_fd)


def parse_args(argv: list[str]) -> tuple[list[tuple[str, str]], list[str]]:
    if "--" not in argv:
        raise ValueError("usage: landlock_exec.py --allow MODE:PATH ... -- COMMAND [ARGS...]")
    split = argv.index("--")
    head, command = argv[:split], argv[split + 1:]
    rules: list[tuple[str, str]] = []
    it = iter(head)
    for token in it:
        if token != "--allow":
            raise ValueError(f"unexpected argument: {token}")
        mode, _, path = next(it, "").partition(":")
        if mode not in MODES or not path.startswith("/"):
            raise ValueError(f"bad rule: {mode}:{path}")
        rules.append((mode, path))
    if not command:
        raise ValueError("no command given")
    return rules, command


def main(argv: list[str]) -> int:
    try:
        rules, command = parse_args(argv)
        restrict(rules)
    except (OSError, ValueError) as exc:
        print(f"cortex agent sandbox: refusing to start the agent: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    try:
        os.execvp(command[0], command)
    except OSError as exc:
        print(f"cortex agent sandbox: cannot run {command[0]}: {exc}", file=sys.stderr)
    return EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
