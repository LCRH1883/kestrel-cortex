# AI Agent Instructions — Kestrel Cortex / Cortex Case

This is the owner-maintained single source of truth for AI coding agents working in this repository.
`CLAUDE.md` points here (`@AGENTS.md`). Personal agent configs, local overrides and skills must never be committed.

## Rules

1. **Read before changing code.** Read `ARCHITECTURE.md` and the relevant module `AGENTS.md` (`core/AGENTS.md`, `modules/legal/AGENTS.md`, `shared/AGENTS.md`) before making changes.
2. **Respect architecture boundaries.** Decide whether a change belongs in `core/`, `shared/`, `modules/<product>/`, or `apps/<product>/`. Follow the dependency direction:
   `apps/<product> -> modules/<product> -> core -> (third-party only)` and `shared/` (UI only, no product names). Never import across products.
3. **Reuse before adding.** Search for existing services, components, and styles before introducing new ones.
4. **Keep changes focused.** Aim for small, single-purpose files (under ~400 lines where practical) and avoid unrelated edits.
5. **Branch naming and PRs.** Use `<scope>/<type>/<issue>-<short-description>` (e.g. `legal/feature/107-privilege-management`) and link the GitHub issue (`Closes #<n>`).
6. **Tests and docs.** Add or update focused tests for new or changed behaviour, and update the single owning document for the topic (`docs/README.md`).
7. **Database, migrations, jobs, and sync.**
   - Keep migrations backward-compatible (expand/contract).
   - Never rename or move a Django Q task function without keeping an alias for queued/scheduled jobs.
   - Classify every new Django model in `core/caseorg_core/sync/registry.py`.
8. **Protect evidence and court records.** The evidence vault is write-once; filed pleadings and frozen binder editions are immutable; every evidence read must go through the scope and policy layer (`documents/scope.py`, `review/policy.py`), never only the UI.
9. **No secrets or real data.** Never commit credentials, `.env` files, tokens, real case data, privileged correspondence, or personal information. Use synthetic fixtures only.
10. **Never bypass controls.** Do not bypass security checks, pre-commit hooks (`.githooks/`), boundary checks, or CI gates.
11. **Explicit authorisation for publishing.** Never push, merge, tag, publish, or cut a release without the owner's explicit authorisation.
12. **Dependencies.** Do not add a new dependency without stating why. Every dependency must be compatible with AGPL-3.0.
