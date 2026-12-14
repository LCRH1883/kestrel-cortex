"""Offline parser preflight. Run with the target interpreter and no user site or bytecode.

Development: python -I -B scripts/ci/check_parser_runtime.py --repo .
Desktop:     resources/python/bin/python3 -I -B scripts/ci/check_parser_runtime.py --backend resources/backend
"""

import argparse
import hashlib
import importlib.util
import os
import secrets
import sys
import tempfile
from importlib import metadata
from pathlib import Path
from types import SimpleNamespace


PARSER_PACKAGES = ("django-q2", "openpyxl", "defusedxml", "pdfplumber", "pdfminer.six", "python-magic", "fpdf2")
# Optional document-intelligence engines are not qualified for any target. They belong in separate,
# user-installed packs, so the default runtime must not be able to import them.
OPTIONAL_ENGINE_MODULES = ("spacy", "langextract", "docling", "paddleocr", "paddle")


def check_packages(requirements):
    pins = {}
    for line in requirements.read_text(encoding="utf-8").splitlines():
        name, sep, version = line.partition("#")[0].strip().partition("==")
        if sep:
            pins[name] = version
    errors = []
    for name in PARSER_PACKAGES:
        try:
            installed = metadata.version(name)
        except metadata.PackageNotFoundError:
            installed = "missing"
        if installed != pins.get(name):
            errors.append(f"{name}: expected {pins.get(name, 'a pinned version')}, found {installed}")
    if errors:
        raise RuntimeError("Parser dependencies differ from requirements.txt. " + ", ".join(errors))


def check_optional_engines_absent(find_spec=importlib.util.find_spec):
    present = [name for name in OPTIONAL_ENGINE_MODULES if find_spec(name) is not None]
    if present:
        raise RuntimeError("Unqualified optional engines are installed in the default runtime: " + ", ".join(present))


def paths(root, *, desktop):
    backend = root if desktop else root / "apps/legal/backend"
    core, legal = root / "core", root / "modules/legal"
    for path in (
        backend / "config/settings.py",
        backend / "requirements.txt",
        core / "caseorg_core/extraction/table_grid.py",
        core / "caseorg_core/extraction/pdf_fonts.py",
        core / "caseorg_core/extraction/sheets.py",
        core / "caseorg_core/documents/workbooks.py",
        legal / "caseorg_legal/analysis/services/document_jobs.py",
    ):
        if not path.is_file():
            raise RuntimeError(f"Missing parser runtime file: {path.relative_to(root)}")
    return backend, core, legal


def smoke_test(root, *, desktop):
    backend, core, legal = paths(root, desktop=desktop)
    check_packages(backend / "requirements.txt")
    check_optional_engines_absent()
    sys.path[:0] = [str(backend), str(core), str(legal)]
    with tempfile.TemporaryDirectory(prefix="parser check ") as tmp:
        directory = Path(tmp)
        os.environ.update(
            DJANGO_SETTINGS_MODULE="config.settings", DJANGO_SECRET_KEY=secrets.token_urlsafe(),
            CASEORG_MODE="desktop" if desktop else "server", DATA_DIR=tmp,
            VAULT_DIR=str(directory / "vault"), BACKUP_DIR=str(directory / "backups"),
        )
        import django
        import openpyxl
        from config import settings

        # Fail on any database access, including unintended startup work.
        settings.DATABASES = {"default": {"ENGINE": "django.db.backends.dummy"}}
        django.setup()
        from django.utils.module_loading import import_string
        from caseorg_core.documents.detect import detect
        from caseorg_core.extraction import fixtures, pdf, sheets, tables
        from caseorg_legal.analysis.services import document_jobs

        if not openpyxl.DEFUSEDXML:
            raise RuntimeError("XML protection is disabled in openpyxl.")
        if import_string(document_jobs.TASK) is not document_jobs.execute or not callable(document_jobs.reconcile):
            raise RuntimeError("Document queue entry points are unavailable.")
        for kind, payload in (
            ("csv", b"Date,Amount\n2026-01-01,10.25\n"),
            ("xlsx", fixtures.statement_xlsx()),
            ("pdf", fixtures.bilingual_ledger_pdf()),
        ):
            path = directory / f"sample 문서.{kind}"
            path.write_bytes(payload)
            digest = hashlib.sha256(payload).hexdigest()
            if detect(path, path.name)[0] != kind:
                raise RuntimeError(f"File type detection failed for {kind}.")
            if kind == "pdf":
                blob = SimpleNamespace(path=path, sha256=digest)
                run = SimpleNamespace(rendition_id=None, version=SimpleNamespace(blob=blob))
                rows = tables.timed_pdf_rows(run, pdf.pages_of(path, "embedded"))
                values = [[c["value"] for c in cells] for *_, cells in rows]
                if (["2026-02-11", "NQ adjustment", "", "74.50", "CAD"] not in values or
                        ["2026-02-13", "설치", "", "1,230.07", "CAD"] not in values):
                    raise RuntimeError("PDF font decoding or amount placement failed.")
            else:
                result = sheets.extract(path, digest, directory, "eng", kind=kind)
                if not any("10.25" in section.text for section in result.sections):
                    raise RuntimeError(f"Expected amount missing from {kind}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--backend", type=Path, help="Staged desktop backend directory")
    source.add_argument("--repo", type=Path, help="Source checkout root in the development image")
    args = parser.parse_args()
    try:
        smoke_test((args.backend or args.repo).resolve(), desktop=args.backend is not None)
    except Exception as exc:
        print(f"Parser preflight failed. {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print("Parser preflight passed for CSV, XLSX, isolated PDF extraction and document queue imports. "
          "No optional document-intelligence engine is installed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
