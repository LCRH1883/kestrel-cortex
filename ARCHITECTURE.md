# Architecture — Kestrel Cortex Monorepo

This repository builds two independent products, **Cortex Case** and **Kestrel Cortex OSINT**. They share selected source files. Each installation owns its accounts, database, application processes and version.

## Directory layout

| Directory | Package(s) | Responsibility |
|---|---|---|
| `core/` | `caseorg_core`, `@caseorg/core-web` | Product-neutral engines (vault, extraction, anchors, chronology, correspondence, drafts, search, review policy, AI/MCP, sync, platform/upgrade) |
| `shared/` | `@caseorg/api-client`, `@caseorg/ui`, `@caseorg/viewers` | Presentational UI shell, PDF/source/graph viewers, HTTP/CSRF client (no product names or business logic) |
| `modules/legal/` | `caseorg_legal`, `@caseorg/legal-web` | Legal business logic and screens (arguments, authorities, binders, analysis, research, legislation, lawcite) |
| `apps/legal/` | `@caseorg/legal-app`, Django project, compose configs | Cortex Case entry points, `product.toml`, `VERSION`, server configs |
| `apps/osint/` | `@caseorg/osint-app`, Django project, Mac app, Chromium capture helper and Compose installer | Kestrel Cortex OSINT entry points, browser handoff, account setup and local installation |
| `modules/osint/` | `caseorg_osint`, `@caseorg/osint-web` | Investigations, research, original evidence, cited entities, relationships, timeline events and places, findings and PDF reports |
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

Core never imports a product. A product registers what core needs from its `AppConfig.ready()`:

| Core extension point | A product registers |
|---|---|
| `cases/extensions.py` | Reads for core screens and tools: evidence links and their source check, claim worksheet parts, authorities, paper locations. Each has an empty default. |
| `search/providers.py` | Record kinds in search |
| `search/record_filters.py` | Records behind `claim:`, `incident:`, `has:`, `review:`, `element:`, `pattern:`, `relation:` and `binder:` |
| `ai/services/tools.py` (`register_tools`) | AI and MCP tools; a tool with no handler is not offered |
| `ai/services/proposals.py` | Proposal kinds |

The registered code applies its own scope and policy. With nothing registered, core returns empty results.

Only core tests may import legal fixtures; the boundary check and import-linter share those exact pairs in `pyproject.toml`.
The boundary check refuses an exception for any other core file, and dotted legal module names in strings.
Web exceptions in `scripts/check-boundaries.py` pair a source file with a specific module.
Run `python3 scripts/check-boundaries.py` and `python3 scripts/ci/test_boundaries.py` after changing imports.

## OSINT product boundary

`core/caseorg_core/workspaces` defines a UUID identity called `Matter`. In Cortex Case the existing proceeding's storage UUID references the corresponding row in the Legal database. In OSINT each investigation has its own workspace UUID in the OSINT database. Product details, including court records, live entirely within their owning installation.

The shared workspace vault code stages, hashes and verifies bytes. OSINT owns its capture receipts, readings, anchors, access rules and report revisions. Its database stores the citation and frozen report. Its dedicated vault volume holds originals, partitioned by investigation UUID. A report download verifies the cited originals and their current sharing permissions.

Moving an original or investigation to the Trash sets one timestamp. The access policy excludes it, so every dependent record is hidden by the same rule that covers withdrawn access. `erasure.py` is the only code that deletes preserved evidence. Database triggers accept those deletes only inside an erasing transaction, only for items in the Trash, and never for an original in a saved report's manifest. The records are deleted first. The bytes follow in a second step that holds the investigation lock and leaves files another receipt uses. A file that cannot be removed stays queued for the next deletion. An advisory lock keeps deletion and backup apart.

A browser capture stores the page snapshot and optional viewport image in one portable original. Its local replay and both artifacts use the acquisition’s access rules. A public-record dataset references an immutable CSV acquisition and stores the edition, column mapping and numbered logical records. A cell citation identifies the exact column and record in that edition.

OSINT preserves a WACZ package as one acquisition. Its page catalog and static replay are derived from scoped, verified vault bytes. The reader selects captures by URL and time, resolves resources inside the package and reports missing content. Source readings use the archive’s page numbers so text citations return to the same version and capture. A capture comparison verifies both selected originals in the investigation and uses their page and resource responses without writing to the vault. A batch of selected changes shares one verification of the capture pair. In a single transaction, OSINT reuses or creates one finding per change, each with a baseline citation and a comparison citation. Each points to a specific visit inside a preserved acquisition, and both pass through the report sharing checks.

Each entity observation keeps its own ID and original citations. OSINT derives identity groups from reviewed decisions over evidence the analyst can read. Relationships store the two observation IDs, direction, confidence and supporting citation IDs. Resolving identities for display or undoing a match preserves those endpoints and citations. The relationship graph draws one edge per readable assertion between resolved entities. Selecting an edge loads the same verified evidence as the relationship record. Timeline events keep the analyst’s date precision, bounds and confidence together with pinned source anchors. A timeline entry linked to a relationship requires read access to that assertion and to every cited original.

Place observations store WGS84 coordinates and location precision independently of place entity names. An observation can reference a place entity and a timeline event. Its evidence links pin original anchors. The map and its list use the same scoped observations. Shared UI renders the bundled land geometry without a map service.

OSINT keeps saved searches, match decisions, evidence flags and finding reviews local to the analyst and installation. The worker receives only investigation and analyst IDs after the acquisition transaction commits. It rechecks access, searches pinned readings or mapped CSV columns and commits each batch of source pointers with its progress. Reprocessing preserves existing review decisions. The alert list, counts, flags and review queues apply the same source scope as the evidence reader. Opening a match or citing it verifies the original. Finding reviews bind to the displayed finding and its assessed citations, independently of report revisions.

Investigation search, activity totals and evidence backlinks reuse each record type’s scoped queries. They exclude a dependent record if any required source becomes unreadable. Search reads the local pinned text and imported rows without copying them into a separate index. An entity attribute belongs to its original observation, even while a reviewed match groups it with others. Converting a lead changes its kind in place. A hypothesis stores each finding’s assessed version and citation IDs. Access depends on both the assessed and current sources. Frozen report links use the stored manifest and recheck report permission independently of the current finding.

[The OSINT image](build/osint/Dockerfile) packages the workspace code, selected HTTP helpers, the shared CSV cell formatter, the Word, Excel and email text readers, report fonts, Tesseract and the local speech engine. Visual readings are immutable, separately indexed machine text. Whole-file recognition runs as short queued jobs that recheck access for each page and continue from the last settled one. Email attachments and photo details are read in the same kind of bounded process as documents, and a saved attachment is an acquisition that points to its email. Recordings play from scoped byte-range requests, and a cited moment is an anchor with a start and an end in milliseconds. Visual citations preserve a verified raster crop, and the PDF renderer receives only approved crops. Word, Excel and email files are parsed in a separate process with memory, CPU and time limits. Each page of such a reading keeps a label and, for a sheet, its row positions, and a text citation stores the resulting place. A workspace backup is a tar with a manifest, a database dump and the originals the receipts name. A restore verifies the whole file, loads a second database and renames it into place.

Recording transcription uses the first audio track from the verified vault stream. A bounded child process decodes only self-contained media. The worker runs faster-whisper locally, rechecks the actor and source before saving each part, and checkpoints progress separately from the immutable readings and lines. A saved search keeps a pointer to a matching line. Citations still point to the original media. Model downloads require an explicit request and use pinned revisions and file digests. The speech volume is separate from the vault and workspace backups.

The installed app uses its own web entry point, Django settings, worker, Compose files and volumes. See [running OSINT](docs/operations/osint.md).
