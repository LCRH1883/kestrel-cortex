# Cortex Case (Kestrel Cortex Monorepo)

A private, local-first workbench for organizing court proceedings, pleadings, evidence, legal research, analysis and binder locations.
**All documentation is in [docs/](docs/README.md).**

**Key capabilities:**
- claim workbench with arguments, case-law pinpoints, chronology and paper locations;
- legal research: CanLII offline link parser, opt-in A2AJ search, bookmarklet capture, citing-case treatment checks, federal & provincial legislation library, McGill-style citations & TOA, AI research memo drafts;
- legal analysis: elements, propositions, incidents, proof maps, deterministic SVG/PDF/HTML/ZIP exports;
- import with an immutable vault, the Evidence Inbox and the review policy;
- readers with source anchors for PDF, Word (fixed PDF rendering), HTML, Markdown and images;
- email import (EML, MBOX, Outlook `.msg`), plus read-only IMAP (`BODY.PEEK`) and Microsoft Graph (`Mail.Read`)
  connectors with attachments, threads and a safe reader;
- Markdown notes and editable Word drafts;
- tasks;
- exact, literal, full-text and hybrid semantic search;
- binders with frozen editions, paper lookup and disconnected hearing packs;
- AI providers, a scoped local stdio MCP server, and isolated AI agent storage/cleanup settings;
- health, coverage and database-security screens;
- production Docker Compose with Gunicorn, Nginx, a non-superuser database role and PostgreSQL Row-Level Security;
- coordinated backup, verified restore, and `manage.py upgrade` with automatic restore points.

## Quick start

```sh
cp apps/legal/server/.env.example .env                              # fill in secrets; never commit .env
docker compose -f apps/legal/server/compose.yaml up --build         # db, app, worker, web
docker compose -f apps/legal/server/compose.yaml exec app python manage.py seed_demo   # synthetic demo data
open http://127.0.0.1:5173
```

Everyday commands, the production stack and hardening checks are in
[docs/operations/running.md](docs/operations/running.md) and [CONTRIBUTING.md](CONTRIBUTING.md).

## Documentation map

| I want to… | Read |
|---|---|
| Understand the monorepo architecture | [ARCHITECTURE.md](ARCHITECTURE.md) |
| Understand the application design | [docs/architecture/overview.md](docs/architecture/overview.md) |
| Use it (import, privilege tags, Word drafts, legal research) | [docs/guide/using-the-app.md](docs/guide/using-the-app.md), [docs/guide/legal-research.md](docs/guide/legal-research.md) |
| Run, back up, restore or upgrade | [docs/operations/](docs/README.md) ([running](docs/operations/running.md), [backup and restore](docs/operations/backup-restore.md), [updates](docs/operations/updates.md), [MCP setup](docs/operations/mcp-setup.md)) |
| Contribute, branch, or run checks | [CONTRIBUTING.md](CONTRIBUTING.md), [BRANCHING.md](BRANCHING.md), [AGENTS.md](AGENTS.md) |
| Read the security policy | [SECURITY.md](SECURITY.md) |

## Repository layout

```text
apps/legal/        Cortex Case entry points (backend/, web/, server/, product.toml, VERSION, CHANGELOG.md)
core/              Product-neutral engines (caseorg_core/ and @caseorg/core-web)
modules/legal/     Legal business logic and screens (caseorg_legal/ and @caseorg/legal-web)
shared/            Presentational UI, viewers, and API client (@caseorg/ui, @caseorg/viewers, @caseorg/api-client)
branding/          Light/dark SVG icons, emblems, and wordmarks
build/             Dockerfiles and packaging scripts
tests/             Playwright acceptance tests (tests/acceptance/), integration, upgrade seeds, synthetic fixtures
scripts/           Guards, boundary checks, backup/restore/update scripts
docs/              Architecture, guides, and operations docs (index: docs/README.md)
.githooks/         Pre-commit hook; enable with: git config core.hooksPath .githooks
```

## Licences

Licensed under the **GNU Affero General Public License v3.0 (AGPL-3.0)** — see [LICENSE](LICENSE).
SuperDoc (the Word editor) is AGPL-3.0, extract-msg (Outlook `.msg` import) is GPL-3.0, elkjs is EPL-2.0, and
Ghostscript (through ocrmypdf) is AGPL. Every new dependency must be AGPL-compatible.

## Privacy

`.env`, `/vault`, `/data`, and `/backups` are ignored by Git. Keep real evidence in the Docker `vault` volume,
never in this repository. Use synthetic records for development and tests. Personal AI agent config files and
skills are blocked from commits by `.gitignore` and `scripts/check-no-agent-files.sh`.
