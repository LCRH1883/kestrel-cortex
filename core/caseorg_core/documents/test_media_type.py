"""The desktop command and Linux binding both classify bytes before intake accepts a format."""

import subprocess
import sys
from types import SimpleNamespace

import pytest

from caseorg_core.extraction import fixtures
from caseorg_core.platform import tool_health, tools

from . import media_type
from .detect import UnsupportedFile, detect


@pytest.fixture
def mac(monkeypatch):
    monkeypatch.setattr(media_type, "USE_FILE_COMMAND", True)
    monkeypatch.setitem(sys.modules, "magic", None)  # No host dylib or import available.
    monkeypatch.setattr(tools, "require", lambda key: "/usr/bin/file" if key == "file" else None)


def test_host_command_gets_bounded_bytes_only(mac, monkeypatch, tmp_path):
    calls = []

    def classify(command, **options):
        calls.append((command, options))
        return SimpleNamespace(stdout=b"application/pdf\n")

    monkeypatch.setattr(media_type.subprocess, "run", classify)
    path = tmp_path / "private 문서 --ignored.pdf"
    data = b"%PDF-1.4\n" + b"A" * (media_type.MAX_SAMPLE + 10)
    path.write_bytes(data)
    assert detect(path, path.name)[0] == "pdf"
    assert media_type.from_bytes(data) == "application/pdf"
    assert len(calls) == 2
    for command, options in calls:
        assert command == ["/usr/bin/file", "--brief", "--mime-type", "-"]
        assert options["input"] == data[:media_type.MAX_SAMPLE]
        assert options["timeout"] == 5 and options["check"] and not options.get("shell")
        assert set(options["env"]) == {"LC_ALL", "PATH"}


@pytest.mark.parametrize("answer", [b"", b"not a mime", b"application/pdf\ntext/plain",
                                    b"application/" + b"A" * 500, OSError("Missing"),
                                    subprocess.TimeoutExpired("file", 5), subprocess.CalledProcessError(2, "file")])
def test_failed_classifier_refuses_even_a_supported_name(mac, monkeypatch, tmp_path, answer):
    def invoke(*args, **kwargs):
        if isinstance(answer, Exception):
            raise answer
        return SimpleNamespace(stdout=answer)

    monkeypatch.setattr(media_type.subprocess, "run", invoke)
    monkeypatch.setattr(tools, "status", lambda _: {"detail": "Test", "found": True})
    path = tmp_path / "private.csv"
    path.write_bytes(b"Date,Amount\n2026-01-01,1\n")
    with pytest.raises(UnsupportedFile) as error:
        detect(path, path.name)
    assert str(path) not in str(error.value)
    assert not tool_health._file_check()["ok"]


def test_generic_office_type_still_validates_the_package(mac, monkeypatch, tmp_path):
    monkeypatch.setattr(media_type, "_command", lambda _: "application/octet-stream")
    path = tmp_path / "test.part"
    for name, payload in (("source.xlsx", fixtures.statement_xlsx()), ("notice.docx", fixtures.notice_docx())):
        path.write_bytes(payload)
        assert detect(path, name)[0] == name.split(".")[-1]
        path.write_bytes(b"not an Office document")
        with pytest.raises(UnsupportedFile):
            detect(path, name)


@pytest.mark.parametrize("missing", [True, False])
def test_unavailable_library_is_reported_without_disclosing_paths(monkeypatch, tmp_path, missing):
    monkeypatch.setattr(media_type, "USE_FILE_COMMAND", False)
    path = tmp_path / "private.csv"
    path.write_bytes(b"Date,Amount\n2026-01-01,1\n")

    def fail(*args, **kwargs):
        raise RuntimeError(str(path))

    library = SimpleNamespace(MagicException=RuntimeError, from_file=fail, from_buffer=fail)
    monkeypatch.setitem(sys.modules, "magic", None if missing else library)
    with pytest.raises(UnsupportedFile) as error:
        detect(path, path.name)
    assert str(path) not in str(error.value)
    with pytest.raises(media_type.DetectionError):
        media_type.from_bytes(path.read_bytes())
    assert not tool_health._file_check()["ok"]


def test_real_classifier_and_system_health(tmp_path):
    assert tool_health._file_check()["ok"]
    path = tmp_path / "sample.part"
    for kind, payload in (("xlsx", fixtures.statement_xlsx()), ("pdf", fixtures.statement_pdf()),
                          ("csv", "날짜,금액\n2025-02-02,4\n".encode())):
        path.write_bytes(payload)
        assert detect(path, "sample." + kind)[0] == kind


def test_a_bundled_file_command_is_used_with_its_own_data(monkeypatch, tmp_path):
    """The Windows and Linux apps carry the command, because those computers may have no libmagic."""
    monkeypatch.setattr(media_type, "USE_FILE_COMMAND", False)
    monkeypatch.setitem(sys.modules, "magic", None)
    program = tmp_path / "bin" / "file"
    program.parent.mkdir()
    program.write_text("#!/bin/sh\n")
    program.chmod(0o755)
    monkeypatch.setenv(tools.TOOLS_DIR_ENV, str(tmp_path))
    tools.refresh()
    calls = []

    def classify(command, **options):
        calls.append(command)
        return SimpleNamespace(stdout=b"application/pdf\n")

    monkeypatch.setattr(media_type.subprocess, "run", classify)
    try:
        assert media_type.from_bytes(b"%PDF-1.4\n") == "application/pdf"
        assert tool_health._file_check()["ok"]
    finally:
        tools.refresh()
    assert calls[0] == [str(program), "--magic-file", str(tmp_path / "share" / "misc" / "magic.mgc"),
                        "--brief", "--mime-type", "-"]
