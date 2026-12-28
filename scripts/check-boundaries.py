#!/usr/bin/env python3
"""Check core and shared imports against exact exceptions.

Core's own code never imports a product, by statement or by dotted string; only core tests may be excepted.
"""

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
        "@caseorg/core-web/features/correspondence/MailImportModal",
        "@caseorg/core-web/features/evidence/ImportDrawer",
        "@caseorg/core-web/features/evidence/fileDropTarget",
    },
}
PRODUCT_NAME = re.compile(r"(caseorg_legal|caseorg_osint)(?:\.\w+)*")
# Names of legal modules core may hold as text. None: any name (the demo command's lists of seeders).
STRING_EXCEPTIONS = {
    # Old Django Q task names: queued jobs still use them.
    "core/caseorg_core/platform/apps.py": {
        "caseorg_legal.analysis.services.export_jobs",
        "caseorg_legal.analysis.services.suggestion_runs",
        "caseorg_legal.legislation.importer",
        "caseorg_legal.lawcite.memo",
    },
    "core/caseorg_core/cases/management/commands/seed_demo.py": None,
}


def is_test(path: Path) -> bool:
    return path.name == "tests.py" or path.name.startswith("test_") or "tests" in path.parent.parts


def product_strings(tree: ast.AST):
    """Dotted names that import_module or a settings-style loader could turn into an import."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and PRODUCT_NAME.fullmatch(node.value):
            yield node.lineno, node.value


def product_imports(tree: ast.AST):
    """Resolve 'from package import module' to the same module path import-linter uses."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules = {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            package = node.module.split(".")[0]
            if not PRODUCT_NAME.fullmatch(package):
                continue
            modules = set()
            for alias in node.names:
                name = f"{node.module}.{alias.name}"
                dest = ROOT / "modules" / package.removeprefix("caseorg_") / name.replace(".", "/")
                modules.add(name if dest.with_suffix(".py").is_file() or dest.is_dir() else node.module)
        else:
            continue
        for module in sorted(modules):
            if PRODUCT_NAME.fullmatch(module.split(".")[0]):
                yield node.lineno, module


def violations(root: Path):
    settings = tomllib.loads((root / "pyproject.toml").read_text())["tool"]["importlinter"]
    contract = next(c for c in settings["contracts"] if c["source_modules"] == ["caseorg_core"])
    exceptions = set(contract["ignore_imports"])
    for path in (root / "core/caseorg_core").rglob("*.py"):
        rel = path.relative_to(root)
        source = ".".join(path.relative_to(root / "core").with_suffix("").parts).removesuffix(".__init__")
        test = is_test(rel)
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for line, target in product_imports(tree):
            if target.startswith("caseorg_osint") or not test or f"{source} -> {target}" not in exceptions:
                yield f"PY boundary: {rel}:{line} imports {target}"
        allowed = STRING_EXCEPTIONS.get(rel.as_posix(), set())
        for line, target in product_strings(tree):
            if target.startswith("caseorg_osint") or (not test and allowed is not None and target not in allowed):
                yield f"PY boundary: {rel}:{line} names {target}"

    for product, other in (("osint", "legal"), ("legal", "osint")):
        for folder in (f"modules/{product}/caseorg_{product}", f"apps/{product}/backend"):
            for path in (root / folder).rglob("*.py"):
                tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
                for line, target in (*product_imports(tree), *product_strings(tree)):
                    if target.split(".")[0] == f"caseorg_{other}":
                        yield f"PY boundary: {path.relative_to(root)}:{line} depends on {target}"

    for folder, forbidden in (("shared", ("@caseorg/core-web", "@caseorg/legal-", "@caseorg/osint-")),
                              ("core/web/src", ("@caseorg/legal-", "@caseorg/osint-")),
                              ("modules/legal/web/src", ("@caseorg/osint-",)),
                              ("apps/legal/web/src", ("@caseorg/osint-",)),
                              ("modules/osint/web/src", ("@caseorg/legal-",)),
                              ("apps/osint/web/src", ("@caseorg/legal-",))):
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
    print("Boundary check passed (core, shared, Legal and OSINT).")
