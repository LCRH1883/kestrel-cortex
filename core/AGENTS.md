# Core Module Instructions (`core/`)

- `core/` holds product-neutral engines (`caseorg_core` and `@caseorg/core-web`).
- Do **not** introduce product-specific terminology (court, litigation, privilege) in new code.
- Do **not** import from `modules/` or `apps/`. Product modules integrate with core only through explicit extension points (search providers, AI/MCP tools, policy rules, import handlers, sync registry, web route manifests).
- Keep `core/pyproject.toml` and `core/web/package.json` self-contained so `core/` remains extractable.
- Every new model must be classified in `core/caseorg_core/sync/registry.py`.
