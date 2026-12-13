"""An existing exception must never permit a new dependency in the same file."""

import runpy
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
check = runpy.run_path(str(ROOT / "scripts/check-boundaries.py"))["violations"]


class BoundaryTests(unittest.TestCase):
    def test_exceptions_are_specific_to_the_dependency(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_bytes((ROOT / "pyproject.toml").read_bytes())
            python = root / "core/caseorg_core/ai/services/tools.py"
            python.parent.mkdir(parents=True)
            python.write_text("from caseorg_legal.binders import services\nimport caseorg_legal.binders.models\n")
            web = root / "shared/ui/src/AppHeader.tsx"
            web.parent.mkdir(parents=True)
            web.write_text('import "@caseorg/core-web/features/settings/sync";\nimport("@caseorg/core-web/other");\n')
            errors = list(check(root))
            self.assertEqual(len(errors), 2)
            self.assertIn("tools.py:2 imports caseorg_legal.binders.models", errors[0])
            self.assertIn("AppHeader.tsx:2 imports @caseorg/core-web/other", errors[1])


if __name__ == "__main__":
    unittest.main()
