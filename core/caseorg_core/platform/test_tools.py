"""The tool finder (``platform.tools``): search order, overrides, cache and refresh, and the Health rows."""

import os
import stat
from dataclasses import replace

import pytest

from caseorg_core.platform import tool_health, tools


def fake_program(folder, name, out="Fake 1.0"):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(f"#!/bin/sh\necho '{out}'\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


@pytest.fixture
def clean(monkeypatch, tmp_path, settings):
    """No overrides, no bundled folder, an empty PATH and no well-known places: only what a test adds."""
    for key in tools.TOOLS:
        monkeypatch.delenv(tools.ENV_PREFIX + key.upper(), raising=False)
    monkeypatch.delenv(tools.TOOLS_DIR_ENV, raising=False)
    settings.TOOLS_DIR = None
    empty = tmp_path / "empty-path"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    monkeypatch.setattr(tools, "TOOLS", {k: replace(t, known=()) for k, t in tools.TOOLS.items()})
    tools.refresh()
    yield tmp_path
    tools.refresh()


def test_order_is_override_then_bundled_then_path_then_known_places(clean, monkeypatch, settings):
    known = fake_program(clean / "Applications" / "LibreOffice.app", "soffice", "known")
    pattern = str(clean / "Appl*" / "*" / "soffice")
    monkeypatch.setitem(tools.TOOLS, "soffice", replace(tools.TOOLS["soffice"], known=(pattern,)))
    assert tools.lookup("soffice").source == "known" and tools.find("soffice") == known

    on_path = fake_program(clean / "path-bin", "soffice", "path")
    monkeypatch.setenv("PATH", f"{clean / 'path-bin'}{os.pathsep}{os.environ['PATH']}")
    tools.refresh()
    assert tools.find("soffice") == on_path and tools.lookup("soffice").source == "path"

    bundled = fake_program(clean / "bundle" / "bin", "soffice", "bundled")
    settings.TOOLS_DIR = str(clean / "bundle")
    tools.refresh()
    assert tools.find("soffice") == bundled and tools.lookup("soffice").source == "bundled"

    override = fake_program(clean / "custom", "my-soffice", "override")
    monkeypatch.setenv("CASEORG_TOOL_SOFFICE", str(override))
    tools.refresh()
    assert tools.find("soffice") == override and tools.version("soffice") == "override"


def test_bundled_dir_env_wins_over_the_setting_and_accepts_the_folder_itself(clean, monkeypatch, settings):
    settings.TOOLS_DIR = str(clean / "from-settings")
    fake_program(clean / "from-settings", "pandoc")
    from_env = fake_program(clean / "from-env", "pandoc")
    monkeypatch.setenv(tools.TOOLS_DIR_ENV, str(clean / "from-env"))
    assert tools.find("pandoc") == from_env


def test_a_wrong_override_means_missing_and_never_falls_back(clean, monkeypatch):
    fake_program(clean / "path-bin", "tesseract")
    monkeypatch.setenv("PATH", str(clean / "path-bin"))
    monkeypatch.setenv("CASEORG_TOOL_TESSERACT", str(clean / "nowhere" / "tesseract"))
    assert tools.find("tesseract") is None
    with pytest.raises(tools.ToolMissing) as exc:
        tools.require("tesseract")
    assert "Tesseract OCR is not installed on this computer" in str(exc.value)
    assert "CASEORG_TOOL_TESSERACT points to" in str(exc.value)


def test_a_file_that_is_not_executable_does_not_count(clean, monkeypatch):
    (clean / "path-bin").mkdir()
    (clean / "path-bin" / "qpdf").write_text("not a program")
    monkeypatch.setenv("PATH", str(clean / "path-bin"))
    assert tools.find("qpdf") is None


def test_results_are_cached_until_refresh(clean, monkeypatch):
    assert tools.find("gs") is None
    fake_program(clean / "path-bin", "gs")
    monkeypatch.setenv("PATH", str(clean / "path-bin"))
    assert tools.find("gs") is None  # cached
    tools.refresh()
    assert tools.find("gs") == clean / "path-bin" / "gs"


def test_second_name_is_tried(clean, monkeypatch):
    lo = fake_program(clean / "path-bin", "libreoffice")
    monkeypatch.setenv("PATH", str(clean / "path-bin"))
    assert tools.find("soffice") == lo


def test_search_path_puts_found_tool_folders_first(clean, monkeypatch):
    fake_program(clean / "ocr-bin", "tesseract")
    monkeypatch.setenv("CASEORG_TOOL_TESSERACT", str(clean / "ocr-bin" / "tesseract"))
    parts = tools.search_path("tesseract", "gs").split(os.pathsep)
    assert parts[0] == str(clean / "ocr-bin") and str(clean / "empty-path") in parts


def test_status_says_missing_in_plain_words(clean):
    row = tools.status("soffice")
    assert row["ok"] is False and row["found"] is False and row["path"] is None
    assert row["detail"].startswith("Not installed. Without it, Word files cannot be turned into PDF")


def test_status_gives_path_and_version(clean, monkeypatch):
    fake_program(clean / "path-bin", "pandoc", "pandoc 3.1.3")
    monkeypatch.setenv("PATH", str(clean / "path-bin"))
    row = tools.status("pandoc")
    assert row["ok"] and row["version"] == "pandoc 3.1.3" and row["path"] == str(clean / "path-bin" / "pandoc")
    assert row["detail"] == f"pandoc 3.1.3 ({clean / 'path-bin' / 'pandoc'})"


def test_command_uses_python_module_for_scripts_next_to_sys_executable(clean, monkeypatch):
    fake_py_dir = clean / "py-bin"
    fake_py = fake_program(fake_py_dir, "python3")
    fake_ocr = fake_program(fake_py_dir, "ocrmypdf", "17.0.0")
    monkeypatch.setattr(tools.sys, "executable", str(fake_py))
    monkeypatch.setenv("PATH", str(fake_py_dir))
    tools.refresh()
    assert tools.find("ocrmypdf") == fake_ocr
    assert tools.command("ocrmypdf") == [str(fake_py), "-m", "ocrmypdf"]

    # Explicit override always runs the overridden executable directly.
    monkeypatch.setenv("CASEORG_TOOL_OCRMYPDF", str(fake_ocr))
    tools.refresh()
    assert tools.command("ocrmypdf") == [str(fake_ocr)]


def test_tool_checks_list_every_program_and_mark_optional_ones(clean, monkeypatch):
    fake_program(clean / "path-bin", "pg_dump", "pg_dump (PostgreSQL) 17.2")
    fake_program(clean / "path-bin", "pg_restore", "pg_restore (PostgreSQL) 17.2")
    tess = fake_program(clean / "path-bin", "tesseract")
    tess.write_text("#!/bin/sh\nif [ \"$1\" = --list-langs ]; then printf 'List of languages:\\neng\\n'; "
                    "else echo 'tesseract 5.3.0'; fi\n")
    monkeypatch.setenv("PATH", str(clean / "path-bin"))
    rows = tool_health.tool_checks()
    assert set(rows) == {"file_detection", "ocr", "ocrmypdf", "ghostscript", "libreoffice", "pandoc", "qpdf", "pg_tools"}
    assert rows["pg_tools"]["ok"] and "optional" not in rows["pg_tools"]
    assert rows["libreoffice"] == {**rows["libreoffice"], "ok": False, "optional": True, "status": "missing"}
    assert rows["ocr"]["ok"] is False and "Missing language data: kor" in rows["ocr"]["detail"]


@pytest.mark.django_db
def test_health_endpoint_shows_tools_through_the_finder(clean, monkeypatch, django_user_model, client):
    user = django_user_model.objects.create_user("tools-health", password="a-long-test-password")
    client.force_login(user)
    fake_program(clean / "path-bin", "pg_dump")
    fake_program(clean / "path-bin", "pg_restore")
    monkeypatch.setenv("PATH", str(clean / "path-bin"))
    body = client.get("/api/health").json()
    lo = body["checks"]["libreoffice"]
    assert lo["ok"] is False and lo["optional"] is True and lo["detail"].startswith("Not installed")
    assert body["checks"]["pg_tools"]["ok"] is True
    others = {k: c for k, c in body["checks"].items() if not c.get("optional")}
    assert body["ok"] == all(c["ok"] for c in others.values())  # a missing optional tool alone is not unhealthy


def test_bundled_macos_word_renderer(clean, settings):
    settings.TOOLS_DIR = str(clean)
    executable = fake_program(clean / "LibreOffice.app" / "Contents" / "MacOS", "soffice")
    assert tools.find("soffice") == executable
    assert tools.lookup("soffice").source == "bundled"
