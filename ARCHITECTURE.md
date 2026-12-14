# Architecture — Kestrel Cortex Monorepo

This repository is a modular monorepo powering **Cortex Case**.

## Directory layout

| Directory | Package(s) | Responsibility |
|---|---|---|
| `core/` | `caseorg_core`, `@caseorg/core-web` | Product-neutral engines (vault, extraction, anchors, chronology, correspondence, drafts, search, review policy, AI/MCP, sync, platform/upgrade) |
| `shared/` | `@caseorg/api-client`, `@caseorg/ui`, `@caseorg/viewers` | Presentational UI shell, PDF/source/graph viewers, HTTP/CSRF client (no product names or business logic) |
| `modules/legal/` | `caseorg_legal`, `@caseorg/legal-web` | Legal business logic and screens (arguments, authorities, binders, analysis, research, legislation, lawcite) |
| `apps/legal/` | `@caseorg/legal-app`, Django project, compose configs | Cortex Case entry points, `product.toml`, `VERSION`, server configs |
| `branding/` | SVG source artwork | Light/dark icons, emblems, and wordmarks |
| `build/` | Dockerfiles and packaging | Server images and packaging scripts |
| `tests/` | `acceptance/`, `integration/`, `upgrade/`, `fixtures/` | Cross-module and Playwright acceptance tests (synthetic data only) |
| `scripts/` | Repo and ops tooling | Guard scripts, boundary checker, backup/restore/update scripts |

## Dependency rules

```text
apps/<product>  ──►  modules/<product>  ──►  core  ──►  (third-party only)
      │                     │                  ▲
      └────────►  shared/ (UI packages)  ◄─────┘
core           ✗──►  modules/*, apps/*
```

The boundary check and import-linter share the exact Python import pairs in `pyproject.toml`.
Web exceptions in `scripts/check-boundaries.py` pair a source file with a specific module.
Run `python3 scripts/check-boundaries.py` and `python3 scripts/ci/test_boundaries.py` after changing imports.
