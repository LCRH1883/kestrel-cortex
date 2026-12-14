"""Offline tests for parser dependency and source-layout checks."""

import tempfile
import unittest
from importlib import metadata
from pathlib import Path
from unittest.mock import patch

import check_parser_runtime as check


class ParserRuntimeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.requirements = self.root / "requirements.txt"
        self.requirements.write_text(
            "".join(f"{name}==1.0  # purpose\n" for name in check.PARSER_PACKAGES), encoding="utf-8"
        )

    def test_dependency_versions_and_missing_modules(self):
        with patch.object(metadata, "version", return_value="1.0"):
            check.check_packages(self.requirements)

        def stale(name):
            if name == "defusedxml":
                raise metadata.PackageNotFoundError(name)
            return "0.9" if name == "openpyxl" else "1.0"

        with patch.object(metadata, "version", side_effect=stale):
            with self.assertRaises(RuntimeError) as error:
                check.check_packages(self.requirements)
            self.assertIn("openpyxl: expected 1.0, found 0.9", str(error.exception))
            self.assertIn("defusedxml: expected 1.0, found missing", str(error.exception))

    def test_missing_pin_is_an_error(self):
        self.requirements.write_text("openpyxl>=1.0\n", encoding="utf-8")
        with patch.object(metadata, "version", return_value="1.0"):
            with self.assertRaisesRegex(RuntimeError, "openpyxl: expected a pinned version"):
                check.check_packages(self.requirements)

    def test_optional_engines_must_be_absent(self):
        check.check_optional_engines_absent(find_spec=lambda name: None)
        present = {"spacy", "paddle"}
        with self.assertRaisesRegex(RuntimeError, "spacy, paddle"):
            check.check_optional_engines_absent(find_spec=lambda name: object() if name in present else None)

    def test_source_and_staged_layouts_require_worker_files(self):
        for desktop in (False, True):
            with self.subTest(desktop=desktop):
                root = self.root / ("backend" if desktop else "checkout")
                backend = root if desktop else root / "apps/legal/backend"
                core, legal = root / "core", root / "modules/legal"
                helper = core / "caseorg_core/extraction/table_grid.py"
                job = legal / "caseorg_legal/analysis/services/document_jobs.py"
                for path in (backend / "config/settings.py", backend / "requirements.txt",
                             core / "caseorg_core/extraction/sheets.py", core / "caseorg_core/documents/workbooks.py"):
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.touch()
                with self.assertRaisesRegex(RuntimeError, "table_grid.py"):
                    check.paths(root, desktop=desktop)
                helper.touch()
                with self.assertRaisesRegex(RuntimeError, "pdf_fonts.py"):
                    check.paths(root, desktop=desktop)
                (helper.parent / "pdf_fonts.py").touch()
                with self.assertRaisesRegex(RuntimeError, "document_jobs.py"):
                    check.paths(root, desktop=desktop)
                job.parent.mkdir(parents=True)
                job.touch()
                self.assertEqual(check.paths(root, desktop=desktop), (backend, core, legal))


if __name__ == "__main__":
    unittest.main()
