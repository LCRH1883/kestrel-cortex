#!/usr/bin/env python3
"""Check core and shared imports against exact, temporary exceptions."""

from __future__ import annotations

import ast
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TS_IMPORT_RE = re.compile(r"""(?:\bfrom\s*|\bimport\s*(?:\(\s*)?)["'](@caseorg/[^"']+)["']""")
WEB_EXCEPTIONS = {
    "core/web/src/features/capture/CapturePage.tsx": {
        "@caseorg/legal-web/features/authorities/authorities.css",
        "@caseorg/legal-web/features/authorities/types",
        "@caseorg/legal-web/features/claims/legalApi",
    },
    "core/web/src/features/capture/api.ts": {"@caseorg/legal-web/features/authorities/types"},
    "core/web/src/features/correspondence/PlaceFamilyModal.tsx": {"@caseorg/legal-web/features/binders/types"},
    "shared/ui/src/AppHeader.tsx": {
        "@caseorg/core-web/features/chats/import/ChatImportModal",
        "@caseorg/core-web/features/correspondence/MailImportModal",
        "@caseorg/core-web/features/evidence/ImportDrawer",
        "@caseorg/core-web/features/evidence/fileDropTarget",
        "@caseorg/core-web/features/settings/sync",
        "@caseorg/core-web/features/settings/syncApi",
    },
}


def legal_imports(path: Path):
    """Resolve 'from package import module' to the same module path import-linter uses."""
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
        if isinstance(node, ast.Import):
            modules = {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            if node.module.split(".")[0] != "caseorg_legal":
                continue
            modules = set()
            for alias in node.names:
                name = f"{node.module}.{alias.name}"
                dest = ROOT / "modules/legal" / name.replace(".", "/")
                modules.add(name if dest.with_suffix(".py").is_file() or dest.is_dir() else node.module)
        else:
            continue
        for module in sorted(modules):
            if module.split(".")[0] == "caseorg_legal":
                yield node.lineno, module


def violations(root: Path):
    settings = tomllib.loads((root / "pyproject.toml").read_text())["tool"]["importlinter"]
    contract = next(c for c in settings["contracts"] if c["source_modules"] == ["caseorg_core"])
    exceptions = set(contract["ignore_imports"])
    for path in (root / "core/caseorg_core").rglob("*.py"):
        source = ".".join(path.relative_to(root / "core").with_suffix("").parts).removesuffix(".__init__")
        for line, target in legal_imports(path):
            if f"{source} -> {target}" not in exceptions:
                yield f"PY boundary: {path.relative_to(root)}:{line} imports {target}"

    for folder, forbidden in (("shared", ("@caseorg/core-web", "@caseorg/legal-web")),
                              ("core/web/src", ("@caseorg/legal-web",))):
        for path in (root / folder).rglob("*.ts*"):
            rel = path.relative_to(root).as_posix()
            for line, text in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                for spec in TS_IMPORT_RE.findall(text):
                    if spec.startswith(forbidden) and spec not in WEB_EXCEPTIONS.get(rel, set()):
                        yield f"TS boundary: {rel}:{line} imports {spec}"


if __name__ == "__main__":
    errors = list(violations(ROOT))
    if errors:
        print("Boundary violations found:", *errors, sep="\n  ", file=sys.stderr)
        sys.exit(1)
    print("Boundary check passed (core, modules/legal, shared).")
