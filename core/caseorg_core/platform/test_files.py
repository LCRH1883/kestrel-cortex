"""Replacing and removing files the way Windows needs it: read-only files, and files another program has open."""

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from caseorg_core.platform import files


@pytest.fixture
def windows(monkeypatch):
    """The Windows branches, with deletes that refuse a read-only file as Windows does."""
    monkeypatch.setattr(files, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(files, "WAIT_S", 0.3)
    unlink = os.unlink

    def refuse(path, **options):
        name = Path(path) if "dir_fd" not in options or options["dir_fd"] is None else None
        if name is not None and name.exists() and not name.stat().st_mode & 0o200:
            raise PermissionError(13, "read-only", str(path))
        unlink(path, **options)

    monkeypatch.setattr(os, "unlink", refuse)
    monkeypatch.setattr(files.shutil, "_use_fd_functions", False)


def test_a_stored_file_is_read_only_and_can_still_be_removed(windows, tmp_path):
    part, final = tmp_path / "a.part", tmp_path / "a"
    part.write_bytes(b"synthetic")
    files.store(part, final)
    assert final.read_bytes() == b"synthetic" and not part.exists()
    assert final.stat().st_mode & 0o777 == 0o444
    with pytest.raises(PermissionError):
        final.unlink()
    files.remove(final)
    assert not final.exists()
    files.remove(final)  # already gone


def test_a_case_folder_with_read_only_files_is_removed(windows, tmp_path):
    folder = tmp_path / "case"
    for name in ("blobs/ab/one", "blobs/cd/two", "tmp/three"):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(b"x")
        (folder / name).chmod(0o444)
    files.remove_tree(folder)
    assert not folder.exists()
    files.remove_tree(folder)


def test_a_file_that_is_briefly_open_elsewhere_is_replaced_a_moment_later(windows, monkeypatch, tmp_path):
    (tmp_path / "new").write_bytes(b"new")
    replace, tries = os.replace, []

    def busy(src, dst):
        tries.append(1)
        if len(tries) < 3:
            raise PermissionError(13, "in use")
        replace(src, dst)

    monkeypatch.setattr(os, "replace", busy)
    files.replace(tmp_path / "new", tmp_path / "old")
    assert len(tries) == 3 and (tmp_path / "old").read_bytes() == b"new"


def test_a_file_that_stays_open_is_an_error(windows, monkeypatch, tmp_path):
    monkeypatch.setattr(os, "replace", lambda *_: (_ for _ in ()).throw(PermissionError(13, "in use")))
    with pytest.raises(PermissionError):
        files.replace(tmp_path / "new", tmp_path / "old")


def test_elsewhere_a_refused_replace_is_not_tried_again(monkeypatch, tmp_path):
    tries = []

    def refuse(*_):
        tries.append(1)
        raise PermissionError(13, "no")

    monkeypatch.setattr(os, "replace", refuse)
    with pytest.raises(PermissionError):
        files.replace(tmp_path / "new", tmp_path / "old")
    assert len(tries) == 1
