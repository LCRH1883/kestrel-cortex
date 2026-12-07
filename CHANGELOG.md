# Changelog — Repository

Repository-wide changes are recorded here. Per-product changes live in `apps/<product>/CHANGELOG.md` (see [apps/legal/CHANGELOG.md](apps/legal/CHANGELOG.md)).

## [Unreleased]

### Added
- Chat export import (`core/caseorg_core/chats/`): WhatsApp Android and iPhone `.txt`/`.zip` exports and SMS Exporter `.txt` files, by upload or from a read-only import folder (`CHAT_IMPORT_HOST_DIR`, `CHAT_IMPORT_DIRS`). Export folders keep their other files as linked attachment items.
- Chat parsing as an extraction generation: one search block and one message row per message with line and byte ranges back to the unchanged original, a frozen copy of the settings used, a normalised JSON-lines working copy in the vault, and warnings for ambiguous date order, time going backwards, SMS count mismatches, unrecognised lines, daylight-saving changes and an unconfirmed timezone. Changing settings queues a new generation and keeps the old ones.
- Format profiles as data, with all patterns run through `regex` with a per-line timeout. New dependencies: `regex` and `tzdata` (both Apache-2.0). New migrations: `chats 0001`, `documents 0006`, `extraction 0004`, `review 0003`.
- Search results for chat messages open the chat at that message.
- Side-by-side chat timeline: several chats in one synchronised scroll with shared rows, "no messages until …" and "outside this export" bands, silence dividers, display timezone, density strip and jump to date, search across chats, saved views and per-chat clock corrections with a reason log. New migration: `chats 0002`. `npm run test:web` runs the timeline row-builder tests with Node's built-in runner.
- The shared API client returns nothing for `204 No Content` responses instead of failing to read JSON.
- Notes and evidence on chat messages: right-click (or keyboard / ⋯) menu on messages in both chat views, message-range selection, notes and evidence links on exact message anchors, markers and a notes-and-evidence panel. New endpoints `chats/<label>/anchor` and `chats/<label>/annotations`; `evidence-uses?anchors=` filter. Shared context-menu component in `shared/ui/src/menus/`.
- Right-click context menus across the app (evidence, inbox, reader, correspondence, chronology, tasks, search, chats, drafts, AI, capture, settings, health, claims, analysis, authorities, legislation, binders), also opened by the context-menu key, Shift+F10 or a ⋯ button. Menus offer the screen's existing actions plus open in new tab and copy; frozen binder editions show edits disabled with the reason. Shared `useContextMenuAt` (table and list rows), sub-menus and a shared copy helper in `shared/ui/src/menus/`.
- Side-by-side timeline layout: columns share the width, divider labels stay in view, gap labels no longer repeat, left-panel controls fit, clearer density strip.

### Changed
- Reorganised repository into the modular monorepo structure (`apps/`, `core/`, `modules/`, `shared/`, `branding/`, `build/`, `tests/`, `scripts/`).
- Added root governance files (`AGENTS.md`, `CLAUDE.md`, `.github/CODEOWNERS`, `LICENSE`, `ARCHITECTURE.md`, `BRANCHING.md`, `CONTRIBUTING.md`, `SECURITY.md`).
- Updated `.gitignore` and `scripts/check-no-agent-files.sh` to allow only the owner-governed official agent instruction files.
