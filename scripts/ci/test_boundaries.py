"""An existing exception must never permit a new dependency in the same file."""

import runpy
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
check = runpy.run_path(str(ROOT / "scripts/check-boundaries.py"))["violations"]


class BoundaryTests(unittest.TestCase):
    def test_products_cannot_load_each_other(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_bytes((ROOT / "pyproject.toml").read_bytes())
            for name, source in {
                "apps/osint/backend/settings.py": 'INSTALLED_APPS = ["caseorg_legal.arguments"]',
                "modules/legal/caseorg_legal/features.py": "import caseorg_osint.models",
                "core/caseorg_core/module.py": "import caseorg_osint",
                "modules/osint/web/src/page.ts": 'import "@caseorg/legal-web/case";',
                "apps/legal/web/src/page.ts": 'import "@caseorg/osint-web/home";',
            }.items():
                path = root / name
                path.parent.mkdir(parents=True)
                path.write_text(source)
            self.assertEqual(len(list(check(root))), 5)

    def test_exceptions_are_specific_to_the_dependency(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_bytes((ROOT / "pyproject.toml").read_bytes())
            python = root / "core/caseorg_core/ai/test_proposals.py"
            python.parent.mkdir(parents=True)
            python.write_text("from caseorg_legal.arguments.models import Argument\nimport caseorg_legal.binders.models\n")
            web = root / "shared/ui/src/AppHeader.tsx"
            web.parent.mkdir(parents=True)
            web.write_text('import "@caseorg/core-web/features/evidence/ImportDrawer";\nimport("@caseorg/core-web/other");\n')
            errors = list(check(root))
            self.assertEqual(len(errors), 2)
            self.assertIn("test_proposals.py:2 imports caseorg_legal.binders.models", errors[0])
            self.assertIn("AppHeader.tsx:2 imports @caseorg/core-web/other", errors[1])

    def test_core_code_cannot_be_excepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = (ROOT / "pyproject.toml").read_text()
            listed = "ignore_imports = ["
            self.assertIn(listed, settings)
            (root / "pyproject.toml").write_text(settings.replace(
                listed, listed + '\n    "caseorg_core.search.service -> caseorg_legal.binders.services",'))
            python = root / "core/caseorg_core/search/service.py"
            python.parent.mkdir(parents=True)
            python.write_text("def f():\n    from caseorg_legal.binders import services\n"
                              "    import_module('caseorg_legal.binders.services')\n")
            errors = list(check(root))
            self.assertEqual(len(errors), 2)
            self.assertIn("service.py:2 imports caseorg_legal.binders.services", errors[0])
            self.assertIn("service.py:3 names caseorg_legal.binders.services", errors[1])


if __name__ == "__main__":
    unittest.main()
