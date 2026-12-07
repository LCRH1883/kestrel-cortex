#!/usr/bin/env python3
"""Verify monorepo Python and TypeScript module boundaries.

Checks:
1. core/caseorg_core must not import caseorg_legal except for the documented temporary exceptions.
2. core/web must not import @caseorg/legal-web except for the documented temporary exceptions.
3. shared/ must never import @caseorg/core-web or @caseorg/legal-web.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Documented temporary exceptions (to be removed when modules register through extension points)
ALLOWED_PY_CORE_TO_LEGAL = {
    "core/caseorg_core/ai/services/tools.py",
    "core/caseorg_core/ai/tests.py",
    "core/caseorg_core/cases/api.py",
    "core/caseorg_core/cases/management/commands/seed_demo.py",
    "core/caseorg_core/cases/tests.py",
    "core/caseorg_core/chronology/services.py",
    "core/caseorg_core/correspondence/api.py",
    "core/caseorg_core/drafts/api.py",
    "core/caseorg_core/drafts/services.py",
    "core/caseorg_core/drafts/tests.py",
    "core/caseorg_core/platform/management/commands/seed_demo.py",
    "core/caseorg_core/search/operators.py",
    "core/caseorg_core/search/service.py",
    "core/caseorg_core/sync/tests.py",
}

ALLOWED_WEB_CORE_TO_LEGAL = {
    "core/web/src/features/capture/BrowserButton.tsx",
    "core/web/src/features/capture/CapturePage.tsx",
    "core/web/src/features/capture/api.ts",
    "core/web/src/features/correspondence/CorrespondencePage.tsx",
    "core/web/src/features/correspondence/PlaceFamilyModal.tsx",
    "core/web/src/features/drafts/cite/CitePicker.tsx",
    "core/web/src/features/drafts/toa/AuthoritiesPanel.tsx",
}

ALLOWED_SHARED_TO_CORE = {
    "shared/ui/src/AppHeader.tsx",
}

violations: list[str] = []

# 1. Python boundary check
for py_file in (ROOT / "core/caseorg_core").rglob("*.py"):
    rel = py_file.relative_to(ROOT).as_posix()
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel)
    for node in ast.walk(tree):
        mods: list[str] = []
        if isinstance(node, ast.Import):
            mods = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods = [node.module]
        for mod in mods:
            if mod == "caseorg_legal" or mod.startswith("caseorg_legal."):
                if rel not in ALLOWED_PY_CORE_TO_LEGAL and not py_file.name.startswith("test"):
                    violations.append(f"PY boundary: {rel}:{node.lineno} imports {mod}")

# 2. TypeScript boundary check
TS_IMPORT_RE = re.compile(r"""(?:from|import)\s+["'](@caseorg/[^"']+)["']""")

for ts_file in (ROOT / "shared").rglob("*.ts*"):
    rel = ts_file.relative_to(ROOT).as_posix()
    for i, line in enumerate(ts_file.read_text(encoding="utf-8").splitlines(), 1):
        for m in TS_IMPORT_RE.finditer(line):
            spec = m.group(1)
            if spec.startswith(("@caseorg/core-web", "@caseorg/legal-web")):
                if not (spec.startswith("@caseorg/core-web") and rel in ALLOWED_SHARED_TO_CORE):
                    violations.append(f"TS shared boundary: {rel}:{i} imports {spec}")

for ts_file in (ROOT / "core/web/src").rglob("*.ts*"):
    rel = ts_file.relative_to(ROOT).as_posix()
    for i, line in enumerate(ts_file.read_text(encoding="utf-8").splitlines(), 1):
        for m in TS_IMPORT_RE.finditer(line):
            spec = m.group(1)
            if spec.startswith("@caseorg/legal-web") and rel not in ALLOWED_WEB_CORE_TO_LEGAL:
                violations.append(f"TS core boundary: {rel}:{i} imports {spec}")

if violations:
    print("Boundary violations found:", file=sys.stderr)
    for v in violations:
        print(f"  {v}", file=sys.stderr)
    sys.exit(1)

print("Boundary check passed (core, modules/legal, shared).")
