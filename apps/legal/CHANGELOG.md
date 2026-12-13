# Changelog — Cortex Case (Legal)

All notable changes to Cortex Case are documented in this file.

## [Unreleased]

### Changed
- Reorganised repository into modular monorepo layout (`apps/legal/`, `core/`, `modules/legal/`, `shared/`).
- Rebranded application UI to **Cortex Case**.

## [0.9.10] - 2026-12-10

- Bundled Outlook sign-in, folder sync, and inbox improvements in the desktop and server builds.
- Included the correspondence migrations needed to open databases previously used with the Outlook development build.

## [0.9.0] - 2026-12-06

### Added
- Legal-research workspace (CanLII offline link parser, opt-in A2AJ case-law search, bookmarklet capture, AI tools with exfiltration guard, citing-case treatment checks, federal & provincial legislation library, McGill-style citations and TOA, AI research memo drafts).
- Analysis workspace (relationship maps, proof outlines, chronologies, matrices, worksheets, deterministic SVG/PDF/HTML/ZIP exports).
- Updater core (`manage.py upgrade` with automatic restore points) and sync identity map and label blocks.
