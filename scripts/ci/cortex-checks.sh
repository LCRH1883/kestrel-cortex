#!/usr/bin/env bash
# Shared by push checks and manual release verification. Keep artifact generation
# in the manual workflow alone: the Mac operator trusts the cortex.yml run ID.
set -eo pipefail

test "$(git rev-parse HEAD)" = "$GITHUB_SHA"
scripts/check-no-agent-files.sh
python3 scripts/check-boundaries.py
python3 scripts/ci/test_boundaries.py
python3 scripts/ci/test_parser_runtime.py
python3 scripts/ci/test_release_manifest.py
python3 scripts/cortex/test_update.py
python3 scripts/cortex/test_package.py
python3 scripts/cortex/test_desktop_update.py
bash -n scripts/cortex/release
bash -n scripts/cortex/launcher.command
for script in scripts/cortex/*.sh; do bash -n "$script"; done
python3 scripts/ci/test-shards.py 4 --check
python3 -c 'import pathlib,json; assert pathlib.Path("apps/legal/VERSION").read_text().strip()==json.load(open("apps/legal/desktop/src-tauri/tauri.conf.json"))["version"]'

# Type-check this standalone project without TypeScript build mode or output.
npm ci --ignore-scripts --no-fund --no-audit
./node_modules/.bin/tsc --project apps/legal/web/tsconfig.json --noEmit
npm run test:web

export DJANGO_SECRET_KEY="$(openssl rand -hex 40)"
export PYTHONPATH="$PWD/apps/legal/backend:$PWD/core:$PWD/modules/legal"
python -m venv --system-site-packages "${RUNNER_TEMP:-/tmp}/cortex-venv"
export PATH="${RUNNER_TEMP:-/tmp}/cortex-venv/bin:$PATH"
python -m pip install -q --only-binary=:all: -r apps/legal/backend/requirements-dev.txt
python -I -B scripts/ci/check_parser_runtime.py --repo .
python apps/legal/backend/manage.py makemigrations --check --dry-run
python -m pytest -q -p no:logging --create-db \
  core/caseorg_core/ai/test_embedding_safety.py \
  core/caseorg_core/citations/test_sheet_sync.py \
  core/caseorg_core/citations/test_spreadsheets.py \
  core/caseorg_core/documents/test_links.py \
  core/caseorg_core/documents/test_media_type.py \
  core/caseorg_core/extraction/test_csv_reading.py \
  core/caseorg_core/extraction/test_pdf_fonts.py \
  core/caseorg_core/extraction/test_reader_sample.py \
  core/caseorg_core/extraction/test_recovery.py \
  core/caseorg_core/extraction/test_sheets.py \
  core/caseorg_core/extraction/test_tables.py \
  core/caseorg_core/extraction/test_workbook_review.py \
  core/caseorg_core/extraction/tests.py::test_pdf_region_keeps_displayed_copy_across_ocr_runs \
  core/caseorg_core/platform/test_backup_export.py \
  core/caseorg_core/platform/test_tools.py \
  core/caseorg_core/platform/test_upgrade.py \
  core/caseorg_core/sync \
  modules/legal/caseorg_legal/test_matter_upgrade.py \
  modules/legal/caseorg_legal/analysis/test_decision_sync.py \
  modules/legal/caseorg_legal/analysis/test_document_jobs.py \
  modules/legal/caseorg_legal/analysis/test_document_layouts.py \
  modules/legal/caseorg_legal/analysis/test_document_recovery.py \
  modules/legal/caseorg_legal/analysis/test_review_capabilities.py \
  modules/legal/caseorg_legal/analysis/test_statement_holdout.py \
  modules/legal/caseorg_legal/analysis/test_transactions_api.py \
  modules/legal/caseorg_legal/arguments/test_overview.py \
  modules/legal/caseorg_legal/binders/test_sync.py
