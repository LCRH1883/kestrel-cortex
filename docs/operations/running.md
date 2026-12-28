# Running Cortex Case

Run these commands from the repository root. See [backup and restore](backup-restore.md)
and the [architecture overview](../architecture/overview.md).

## Development stack

For a new checkout, follow the [local development guide](../../README.md#local-development) to set up `.env`
and start PostgreSQL, Django, the worker and Vite. The web server listens on loopback at
http://127.0.0.1:5173 by default. Set `WEB_PORT` in `.env` to change the port.

For code changes use the Docker development image and mounted source files. Check `docker compose ls`
first. A running installation may already use the default Compose project name or port. Keep a distinct
project name, loopback port, database and vault for development. Use only synthetic fixtures. For example,
with a development-only environment already configured, run the following from the repository root.

```sh
WEB_PORT=15173 docker compose -p cortex-case-dev --env-file .env -f apps/legal/server/compose.yaml up -d --no-build
docker compose -p cortex-case-dev --env-file .env -f apps/legal/server/compose.yaml restart worker
```

Django and Vite reload mounted source files. Restart the worker after Python changes and run migrations
inside the development app when the schema changes. If the image is missing or Python dependencies have
changed, run `docker compose -p cortex-case-dev --env-file .env -f apps/legal/server/compose.yaml build app`
before starting the services. This builds `caseorg-legal-server:dev`. Keep the same project name on
subsequent commands. Release packaging and the production update script are separate operations.

Run the offline document parser check against the development container from the repository root.

```sh
docker compose -p cortex-case-dev --env-file .env -f apps/legal/server/compose.yaml exec -T -w /app app \
  python -I -B - --repo /app < scripts/ci/check_parser_runtime.py
```

It checks pinned dependencies, XML protection, file detection, English and Korean PDF text, spreadsheet
readings and the queue entry points using synthetic files and a disabled database. It also fails if spaCy,
LangExtract, Docling, PaddleOCR or Paddle can be imported, because those optional engines must stay out
of the default runtime. Desktop staging
runs the same check with its bundled interpreter, including when reusing Python. On macOS the app
sends a bounded sample to the system `file` command. Other platforms use libmagic. Check **File type
detection** in Health if imports fail.

### Stage local PDF review

The PDF review packs are an opt-in development pilot for native Apple silicon macOS. They are not
bundled into releases and are disabled by default. Do not install either pack into the app environment.
Set `LAYOUT_PACK` and `OCR_PACK` to separate absolute paths in trusted, dedicated directories outside
all evidence volumes. Create both virtual environments from the same Python 3.13 base interpreter that
runs the development app and its worker:

```sh
python3.13 -m venv "$LAYOUT_PACK/venv"
python3.13 -m venv "$OCR_PACK/venv"
"$LAYOUT_PACK/venv/bin/python" -m pip install -r scripts/pdf-review/requirements-layout.txt
"$OCR_PACK/venv/bin/python" -m pip install -r scripts/pdf-review/requirements-ocr.txt
python3.13 scripts/pdf-review/stage_models.py layout "$LAYOUT_PACK"
python3.13 scripts/pdf-review/stage_models.py ocr "$OCR_PACK"
```

Set `CASEORG_PDF_LAYOUT_PACK` and/or `CASEORG_PDF_OCR_PACK` to those absolute paths in both the app
and Django Q worker environment, migrate the development DB and restart both processes. The stager
downloads only public model artifacts, pinned by revision and SHA-256. Docling provides reading order
and table structure (Heron and TableFormer); PaddleOCR provides line detection and Korean/English text
recognition. They are separate optional dependencies so default processing does not require either
runtime. Transitive package versions still need a qualified lock before any release.

The worker launches with the macOS sandbox, reads one verified and detached page, cannot access the
network, and writes only to its disposable work directory. The pilot handles PDFs up to 20 MiB and 300
pages, one active preview at a time. OCR does not deskew or rotate the image independently; positions
are relative to the displayed crop after intrinsic PDF rotation. A layout with unmatched text is not
publishable. No automatic replacement is enabled. A discarded running preview stops publishing immediately
but holds its worker slot until the subprocess exits. If a job fails, check worker availability and pack
paths, then choose **Retry preview** in the Reader. A retry queues a fresh job; it never publishes a reading.
Preview results expire after 24 hours; published readings keep their history.

With the OCR pack available, a failed or incomplete standard OCR run can retain the original's page
geometry as a review baseline, without making it searchable. Retry older failed extractions to prepare
that baseline. In synthetic qualification, Docling went from zero to four correct column-order
checks versus the stored reading and found a two-column merged header. On a rotated, cropped
and skewed bilingual scan, PaddleOCR matched five of five checked strings versus three for
Tesseract on the same raster. PaddleOCR misread a zero as `O` on the low-resolution fixture;
review numbers before publishing.

### Measure statement processing

With the development image and PostgreSQL image already on this machine, run the
[synthetic recovery rehearsal](backup-restore.md#rehearse-statement-recovery-with-synthetic-data)
with the optional workload. Use a development image that includes the Python test requirements.

```sh
CASE_DEV_IMAGE=caseorg-legal-server:dev-di tests/integration/statement-recovery.sh --with-baseline
```

The script runs the same 50-page statement through two fresh Python processes in isolated containers.
The first uses Docker's available resources. The second caps the app at two CPUs and 2 GiB of memory.
Both use the same disposable PostgreSQL service. The second profile approximates constrained hardware
and cannot qualify a native desktop installation.

Compare the two **M0 statement benchmark** records. They include versions, timings, peak memory by
process, stored payload sizes and checks of 200 amounts against their original spans. For comparable
timings, close other heavy workloads. The repeated pages test correctness and throughput on one layout.

To rehearse recovery under load, run the two-worker test separately. It uses a disposable PostgreSQL
database and temporary vault, not the running app. Allow up to 30 minutes for the queue to drain.

```sh
CASE_DEV_IMAGE=caseorg-legal-server:dev-di tests/integration/statement-recovery.sh --volume
```

This imports 500 synthetic CSV statements in five batches of 100. It repeats submissions, interrupts
a claiming process, disconnects and reconnects a temporary drive, and cancels a separate overlapping
run. It checks review counts before and after acceptance, exact amounts and citations, case isolation,
duplicate decisions and original hashes. With the rollout switches at their defaults, the local
Compose rehearsal verified all 500 originals and decisions and cancelled 99 outstanding items in
the overlapping run. The two-worker queue drained in 44.1 seconds, excluding intake and review.
This is a recovery test, not a PDF throughput or search latency benchmark.

To qualify a vendor export, use original files exported from synthetic accounts. Set
`CASEORG_VENDOR_DEMO_MANIFEST` to a UTF-8 JSON manifest available to pytest, then run
`pytest -q modules/legal/caseorg_legal/analysis/test_vendor_exports.py` against a disposable
database. The synthetic test in that file gives a complete example of the manifest entries.
The manifest's `exports` array records vendor, version, locale, export method, file path, SHA-256
and independently labelled rows or messages. Keep the manifest beside its input files.

The [KontoBank test generator](https://developer.kontomatik.com/docs/#testing-pdf-statements)
produced an empty account history and a two-page, 19-transaction history. With PLN and
`credit_increases` selected, all 19 operation dates, signed source amounts, directions,
first-line descriptions, amount citations and private CSV entries matched the populated PDF.
The reviewed amounts netted PLN 6,206.98, the difference between the printed balances.
The empty history yielded zero transactions. New PDF jobs pin the updated grid rule.
Resubmit an incomplete PDF job from the older rule to process it with the new grid boundaries.
Completed reviews keep their original source locations.

An external [synthetic WhatsApp-style transcript](https://github.com/henryhale/whatsapp-analyzer/blob/6937eddb3c599c5fc3d844f27a5843820fd7a720/data/sample_chat.txt)
produced 823 records with the WhatsApp Android profile, day-first dates and UTC selected for
the test. Five labelled records verified message text, timestamps, line and byte ranges,
resolved citations and the original download hash. The sample's publisher identifies it as
synthetic. Its provenance does not establish a handset export or the sender's time zone.

The same benchmark test can run natively with a Python 3.13 environment built from
`apps/legal/backend/requirements.txt` plus pytest, against a disposable loopback PostgreSQL. Run the
parser preflight with that interpreter first. A staged desktop interpreter that fails the preflight is out
of date and must be restaged before it is measured or packaged.

### Check dictionary name matching

Document mention candidates use only names recorded for the current proceeding and bounded date
patterns, without any trained model. To compare spaCy phrase matching with that matcher on synthetic
English, Korean and mixed passages, run the following from the repository root.

```sh
CASE_DEV_IMAGE=caseorg-legal-server:dev-di tests/integration/mention-feasibility.sh
```

The script installs the hash-pinned spaCy set from `tests/integration/requirements-spacy-feasibility.txt`
into a temporary volume, which needs access to the package index. The comparison then runs with no
network, a read-only root and no database or vault. It fails on a mismatched offset, an installed trained
pipeline, a network attempt or a package licence outside the AGPL-3.0-compatible list. spaCy is not an
app dependency and no inference is enabled.

### Qualify local document fact extraction

On Apple silicon desktops built with the embedded runtime, open **Settings → AI models → On-device
document models**. Enable **Find facts** or **Meaning search** individually. The switches are local
to the desktop data directory. Each process reads them when starting work. The application uses the
Qwen 3.5 4B (`qwen3.5:4b-q4_K_M`, Apache-2.0) and BGE-M3 GGUF files in the local Ollama model store directly. It checks their
pinned hashes and uses the MIT-licensed llama-cpp-python Metal runtime without starting a model server.
The language model runs in a helper process that starts when needed, is in memory once, and ends after two
minutes without a question.
Meaning search runs its model the same way, with a copy (about 1.9 GB) for each app process that uses it.
The app does not download weights: run `ollama pull qwen3.5:4b-q4_K_M` once (3.3 GB). The plain `4b` tag can be
an MLX build on a Mac, which this runtime cannot read. The switches check that the runtime and model files are present.
Saved local Ollama profiles using Llama 3.2 3B or LFM3 1.7B move to the GGUF Qwen tag on upgrade. The deadline finder uses its structured output to select source sentences, then calculates dates locally.
Enabling a switch also runs a synthetic JSON or embedding request before saving the setting. A failed
check leaves the setting off. This checks runtime compatibility and output shape. Run the synthetic
fact qualification suite separately to check exact English and Korean spans. Embedded predictions
outside the supported action vocabulary are omitted. Human review still determines case relevance.
Existing authorisation and operator feature controls still apply. Rebuild the meaning index for each
case when switching runtimes. The two model indexes have different revision IDs.

Desktop staging verifies the runtime wheels and Korean OCR data. For an offline copy of the language
data, set `CASEORG_KOR_TRAINEDDATA` to the pinned Korean tessdata_fast 4.1.0 file before staging.
Word rendering requires LibreOffice. A local installation can be selected with `CASEORG_TOOL_SOFFICE`.
Oversized Word packages are kept as originals and reported for review without invoking the converter.
New Word readings expose referenced footnotes, endnotes and comments as separate searchable sections,
including table cells. The reader counts unavailable references. Fact extraction skips these annotations.
Search uses the accepted text of revisions, while the fixed Word rendering may still show review markup.
New HTML and Markdown readings preserve nested quote sections. The fact scanner skips those quotations
and preformatted sections. Reread older Markdown files to apply the updated section classification.
The optional Vision helper below gives a second reading of mixed-language pages for human review.

The earlier loopback Qwen configuration remains available for development. Prompt formatting is now
built into the application. It no longer requires the optional LangExtract package.

Use a dedicated Ollama daemon with `OLLAMA_NO_CLOUD=1`, listening only on `127.0.0.1`. The initial
qualification target is Ollama 0.40.13 on native macOS arm64 with the Apache-2.0 `qwen3.5:4b` MLX
artifact pinned in `analysis/services/fact_model.py`. Check the installed digest using Ollama's
`/api/tags`; a different artifact or a daemon outside Django's loopback namespace is not supported.
The worker will not download weights, use an AI profile, or fall back to a remote provider.

Set `CASEORG_FACT_OLLAMA_PORT` to that daemon's port for both Django and the worker. In a development
environment configured as above, run the synthetic qualification before enabling real input:

```sh
PYTHONPATH=apps/legal/backend:core:modules/legal DJANGO_SETTINGS_MODULE=config.settings \
  CASEORG_FACT_OLLAMA_PORT=11434 python tests/integration/qualify_local_facts.py
```

The worker probes schema support with synthetic input before sending a passage to the model.
If Ollama returns HTTP 501 for structured output, as the pinned MLX runner does, generation uses the
existing prompt. The schema, allowed fields, unique source spans and source permissions are checked
locally in either case. Short, unambiguous English and Korean payments, denials, attributed reports
and explicit commitments can produce rule proposals without generation. A dated commitment produces
separate promise and deadline proposals. A quoted assertion remains attributed, and a conditional
possibility stays hypothetical. The feature still requires the configured local model. Literal dates, amounts,
actors and conditional clauses are retained only as source wording. The review pane distinguishes
the recorded message sender from an actor named in the message.

For chat, the first window may include up to two immediately preceding, permitted messages of at most
400 characters each as context. A gap or excluded message stops that context. Only the target may
supply a quote. The worker checks the context again before publication. The timeline can link opposing
pending accounts with matching actor, precise day and action wording for review. It does not decide
which account is true.

The script checks synthetic English and Korean cases, including separate promise and deadline proposals.
The model can insert spaces into Korean numeric dates. Only differences in ordinary spaces within
a complete Korean month/day date (with or without a year) can be resolved to a unique source quote.
The saved text and offsets always come from that original quote. Changed wording elsewhere or an
ambiguous source match is refused. These checks do not qualify general Korean extraction or release
deployment. Setting the port does not enable processing of protected evidence unless the existing
local AI policy independently permits it.

For a larger comparison, run `tests/integration/benchmark_local_extraction.py` with the same interpreter
and environment as the qualification script. It reads 48 synthetic document excerpts and 48 chat targets
with previous messages, evenly split between English and Korean. The fixed JSONL fixture labels each
expected claim with kind, stance, field and literal wording. Each claim must match a different target,
and the count must agree, including cases that expect no claims. The JSON output lists status, timing
and rule use per case, followed by a summary. This measures extraction from text, excluding import
and OCR. The 32 reserved examples were set aside for the initial comparison. Treat them as regression
examples for subsequent work and use new material to estimate generalization.

### Benchmark complete synthetic sources

Use the same isolated development setup with PostgreSQL, pytest and the configured local model.
Choose a new log path for each run because the benchmark appends results.

```sh
FACT_BENCHMARK_LOG="$(mktemp)" && export FACT_BENCHMARK_LOG
python -m pytest -q tests/integration/benchmark_full_extraction.py
python tests/integration/summarize_full_extraction.py "$FACT_BENCHMARK_LOG"
```

The benchmark imports 11 complete HTML reports and nine WhatsApp text exports into the test
vault. Use pytest's `-k` option with one group name to run a subset. The fixed fixtures are
under `tests/integration/full_extraction_<group>.txt`.

| Group | Documents | Conversations | Total paragraphs and messages |
| --- | ---: | --- | ---: |
| `cases` | 5 | Four with 24 messages and one with 36 | 213 |
| `extended` | 3 | Two with 48 messages | 151 |
| `validation` | 3 | Two with 60 messages | 176 |

The validation group was held back from the original tuning run. All groups are now regression
material. Each line below a source header is one block or turn.
A pipe separates the text from each expected field. An unlabelled line expects no proposals.
Every permitted block is checked in order, including a paragraph spanning two overlapping windows.
Chat messages use the normal two-message context limit. No existing case files are needed.

The JSONL log has a `passed` result per source block using the same matching criteria as the short
benchmark. It also records each window, rejection, validated field and source offset. The scan
scores all blocks independently so that an early rejection cannot hide later failures. It then
replays the same replies through the worker, recording each four-window batch, proposal count
and any stop. A failed batch saves nothing and ends that source's replay. A passing pytest run
confirms the benchmark executed and its integrity checks held. Check the block and batch results
separately for extraction quality. The summary lists missed block positions, unexpected claims on
negative controls, rejected blocks, proposals saved and whether each source reached the end. A source
can finish with a missed claim or stop early despite many individually correct results.

A payment may follow a short accounting heading. Separate dated declarations in one paragraph
can produce individual quotes when each has a valid day and a unique, independent sentence.
Multi-sentence financial passages sent to the model include an additional payment example.
Korean witness accounts retain the reporting party, and conditional statements retain relative
time wording without converting it into a calendar date. A direct statement following a short
“When asked about” or “When questioned about” introduction keeps the speaker and reported action
separate. For simple dated Korean returns and deliveries, the action retains the original word
order, including any destination. An omitted actor stays empty even when the sender is known.
If every sentence in a paragraph is a simple attributed report with a unique quote, each
account retains its own speaker and wording, including negation. Mixed, repeated or qualified
accounts go through the local model and the same source validation.

### Check scanned PDFs and OCR

New PDF readings use the `pdf-v4` profile. Existing readings and citations do not change.
Use **Run OCR** on a selected source to create another generation. Check the OCR entry in
Health and run `tesseract --list-langs` in the worker environment. English and Korean scans
need `eng` and `kor` respectively. A system with only English data can still process English.
The app does not download missing language packs.

For image-only PDFs, the worker deskews a reading copy and uses the OCR transcript to recover
word spacing and paragraph breaks only when the complete page agrees with the PDF words in
rendered order. Highlight positions still come from the PDF. Wide, aligned lines can rejoin
within a paragraph. A missing or mismatched transcript falls back to geometric line grouping.
Automatic processing of PDFs containing both native and scanned pages still preserves native text.

On fully scanned documents of up to 20 pages, repeated wide gaps or an unusually sparse first
reading can trigger a second Tesseract pass with automatic page segmentation. The worker compares
page geometry and checks for loss of number strings, currency symbols, negations and longer words
before accepting a retry. The checks cannot guarantee that the new reading is complete. Aligned
labels and values are separated at large gaps. Short headings above a standalone declaration
can stay out of its fact window. Check reading order in tables, forms and columns before relying on it.

With the default bilingual profile, if every page has enough predominantly Korean prose, the
worker can retry at 350 dpi using Korean alone. This adds OCR time. Truncated retries and changes
to long digit sequences leave the initial reading in place. For shorter numeric differences the
worker checks the Korean reading again at 300 dpi. An unresolved disagreement requires review.
Always check identifiers, currency, names, mixed scripts and dates against the page image.
Paragraphs are separate fact windows when a sentence ends at a blank line or a short heading
introduces a standalone declaration. A vertical stroke in a simple denial or promise is not
evidence of who spoke. Citation checks use the original page offsets.

For regression testing, run `core/caseorg_core/extraction/test_pdf_ocr.py` and the legal
`test_fact_sources.py` and `test_fact_literals.py` tests. For a live comparison, use identical
synthetic image-only PDF bytes on both runs, pin the OCR data and verify the SHA-256 of each
original. Score character edits after collapsing whitespace, literal search by document and page,
and one-to-one label matches per page. Count failed worker batches separately. Check blank or
non-event controls too. Keep benchmark documents and logs outside the evidence vault used for cases.

Run `pytest -q -s core/caseorg_core/extraction/test_mixed_script_ocr.py` for a paired check of
an upright and a two-degree skewed bilingual statement. It reports character error rate and
checks the signed amount, date, reference, Korean labels, source coordinates and reading order.

### Offline page reader

This optional single-page worker supplements standard PDF extraction. Each installation runs its own copy
with its local Tesseract and English and Korean models. No cross-application service or data store is needed.
Case requires the alternate OCR feature and a local sandbox (macOS sandbox-exec or Linux Landlock).
OSINT uses the worker for new visual readings, including the background queue. If no worker is configured,
the usual page recognizer remains in place. An incorrect worker hash fails closed.

Build the MIT-licensed `page-ocr` workspace package in Dainvo PDF with
`cargo build --locked --release -p page-ocr` for each target architecture. Use the target Linux distribution
or a compatible toolchain such as Rust 1.95 on Debian Bookworm. Keep the source revision, binary SHA-256,
and the benchmark's engine and model fingerprints with build records. Set `CASEORG_PAGE_OCR_NOTICES` to
the folder containing LICENSE-MIT, NOTICE and THIRD-PARTY-LICENSES.txt from the same source revision.

- For the Mac desktop, pass the absolute signed binary as `CASEORG_PAGE_OCR` and the SHA-256 of that
  signed file as `CASEORG_PAGE_OCR_SHA256` to the desktop staging script. Verify the hash again on the
  packaged executable. Re-signing it changes the pin.
- For each Linux server image built from this tree, run
  `scripts/page-ocr-image.sh BASE_IMAGE WORKER SHA256 OUTPUT_IMAGE` with a separate output tag.
  This builds and checks a local image offline. Use the same image for the web service and its worker.
  The binary needs to be in the image filesystem for the Linux sandbox. Avoid host file mounts.
- For local checks set the same binary and hash variables, use a matching `TESSDATA_PREFIX` and run
  `PYTHONPATH=core python scripts/check-page-ocr.py /absolute/path/to/tesseract`. This requires Pillow and
  the bundled fonts. Run the same script inside each test image. It checks two fonts, the unmarked
  control, a marked number pair, 20 table cells and four invoice fields. It is a regression sample,
  not an accuracy estimate. Run the separate mixed-script tests above as well.

### Review handwriting with Apple Vision

For an opt-in local development setup on Apple silicon, use the Vision helper in the existing
**Alternate OCR** review slot. It replaces the PaddleOCR pack in that slot while configured.
It requires macOS with English and Korean Vision support and the Swift compiler for staging.
The helper uses Apple frameworks, needs no Python packages and is built locally. Choose a
new, trusted path outside all evidence volumes. From the repository root run

```sh
mkdir -p "$HOME/Applications"
python3.13 scripts/pdf-review/stage_vision.py "$HOME/Applications/VisionOCR.app"
```

Set `CASEORG_PDF_OCR_PACK` to the absolute path of that app bundle and
`CASEORG_PDF_VISION_SHA256` to the digest printed by the command in both worker and backend
environments. Restart both. A rebuild requires a new pin. Remove the settings to turn it off.
The operator switch `alternate-ocr` also applies. The backend verifies the binary hash, code
signature and App Sandbox entitlement set before use. The helper receives one detached page
on stdin with no network or user-file entitlement. System frameworks may cache models in the
app sandbox. The Python preview packs continue to use their original sandbox profile.

Use Alternate OCR on the page in the Reader and compare the proposed reading with the displayed
scan. Check handwriting, currency, dates, negations and reading order, even at high confidence.
For pages with up to six recognized lines, the helper compares three resolutions. When readings
disagree on an English line, it checks two more. Only a majority of aligned observations can
replace the original line. A disagreement flags the line for review even with a majority.
The same error can recur at every resolution and receive no flag.
The helper returns line boxes, so highlighting may span more than a single word. Confirm only
after checking the wording. Until promotion, the current text and search results stay unchanged.
Promotion creates a new reading with the helper digest. Existing citations remain pinned to their
previous reading. The worker never rewrites the original PDF.

#### Check a second local handwriting reading

The optional second reading is off by default. On the worker, set `CASEORG_PDF_NOTE_PORT`
to the port of a trusted loopback-only Ollama server with cloud features disabled, then
restart the worker. Use the pinned local Qwen 3.5 4B model listed in
`core/caseorg_core/extraction/pdf_handwriting.py`. Rebuild the Vision helper above and
update its digest. Remove the port setting and restart to disable this step.

For difficult English letters you can also set `CASEORG_PDF_CURSIVE=1` on the worker
and restart it. This replaces the cropped second reading with a JPEG of the entire
displayed page, including handwriting outside detected lines. It uses the same local
server and may retry once when the reply hits its length limit. Choose **Try alternate OCR**
then **Transcribe the entire handwritten page**. Review every word against the scan.
Drafts can invent names, amounts or negations. Type a transcript if the draft is empty.
Only a confirmed publication changes search. The new reading cites the entire page,
stores the original draft with any edit, and can be restored to the previous generation.
Unset the flag to return to line alignment.

For English previews with up to 32 initial lines and up to 40 including recovered lines the sandboxed helper may return a bounded
JPEG of the displayed text area. The backend sends that image to the configured local
model for transcription. It discards the image after inference. The model server is outside
the helper sandbox. Use a trusted installation without prompt logging. A missing model,
timeout or oversized crop leaves the initial reading available. The reader first matches similar
whole lines. When the model changes line breaks it can also use a unique sequence of matching
words to align the readings. On fragmented pages a local contrast filter can propose missed
rows between detected lines. A recovered row needs support from the second reading before
it appears. The displayed image remains unchanged. Check each flagged line against the image. Check
both against the displayed image, especially names, numbers, abbreviations and negations.
A confidence score describes the initial OCR only. An alternate reading can still be wrong.

In **Review page reading**, choose **Try alternate OCR**. Correct a line in the proposed
reading only when the scan supports the change. Each edit clears confirmation. Publication
retains the line boxes, recomputes citation offsets and search text and records the prior
transcription with the corrected line. The edit applies only to the new generation. It
cannot add missing lines or move highlights. A new preview of that same page carries forward
a previously confirmed correction only when the current reading has the same original OCR
text and identical line polygon. The earlier wording stays visible. Confirm again before
publishing. Leave unresolved readings unpublished.

Literal evidence lookup can match an English word split by a hyphen at a line break in OCR.
The excerpt and citation keep the original punctuation, spacing and offsets. This rule does
not join numeric identifiers, typed text or words separated only by an ordinary hyphen.

### Enable optional evidence search

**Similar spelling:** check `python apps/legal/backend/manage.py configure_trigram_search` in a
configured development environment. It reports extension availability, installation privileges, and
index readiness. To enable it, run the command with `--install` as the database/table owner, outside
any migration transaction. Measure index size and build time in a representative test database before
enabling it on a large database. It uses concurrent GIN builds and repairs invalid indexes from interrupted
builds on retry. **Health** reports whether the optional indexes are ready. The passage index covers
the first 32,768 normalized code points of each block; ordinary keyword and literal search do not
have that cutoff. No default installation or migration installs `pg_trgm`.

**Meaning and Combined:** provision the MIT-licensed `bge-m3:latest` model in a dedicated Ollama daemon
with `OLLAMA_NO_CLOUD=1`, listening only on `127.0.0.1` in Django's network namespace. The development
pilot expects digest `7907646426070047a77226ac3e684fbbe8410524f7b4a74d02837e43f2146bab` and 1,024
dimensions. Set `CASEORG_SEARCH_OLLAMA_PORT` to that daemon's port. The app never downloads the model
or calls a remote provider. Leave the port unset to disable meaning search; ordinary search does not
require Ollama, `pg_trgm`, or `pgvector`.

Indexing starts only when you choose it from search. The pilot streams permitted, current evidence
in pages across the entire case, eight new windows per request. Existing indexes can continue past
the former 512-window limit without rebuilding valid vectors. Chat date exclusions apply to indexing
and ranking. Only the first 128,000 code points per block are eligible, with partial coverage reported
when the block is longer or indexing is incomplete. Exact ranking scans the permitted vectors, so
runtime grows with the index. It
preserves original block offsets and excludes workbook rows. A changed reading or text hash never
reuses its stale vectors. Unusable vectors do not count toward coverage; running indexing again
rebuilds those windows without replacing usable ones. Revoked sources are excluded before ranking and
rechecked before hits are returned. The JSON vector index is disposable, not synced, and separate
from the assistant's existing retrieval index. This pilot uses exact cosine ranking; it does not
enable an approximate vector index. The settings and migration are development-only until qualified
through the release process.

### Measure evidence search at 10,000 pages

From the repository root, configure the [backend test environment](ci.md#running-the-same-checks-locally)
against a disposable PostgreSQL instance. The role needs permission to install `pg_trgm` and build indexes
in the test database. Do not use a production database server or reuse another test's database.

```sh
CASEORG_BENCHMARK_SEARCH=1 TEST_DB_NAME=test_search_volume \
  python -m pytest -q -s --create-db core/caseorg_core/search/test_search_volume.py
```

The test seeds 100 synthetic documents with 100 extracted pages each; it does not time PDF ingestion
or browser rendering. It sends 50 warm requests per language and mode through the search API:
25 narrow queries with known target pages and 25 broad queries. It checks case and grant scope,
target rank, exact references and fuzzy quote offsets. The report gives median, p95 and maximum
latency, extra fuzzy hits for narrow queries, index size and build time, and peak pytest memory.
The opt-in test requires warm p95 under two seconds in each group; it is not a CI timing gate.
Use the two-CPU, 2 GiB app profile described above for comparisons, and record the PostgreSQL locale.

On Apple Silicon Docker with that app limit and PostgreSQL 17.8 (`en_US.utf8`, libc), warm p95 was
0.22 s for English keyword, 0.28 s for English similar spelling, 0.24 s for Korean keyword and
0.23 s for Korean similar spelling. All narrow queries found their target in the top five, with no
extra fuzzy hits in these fixtures. The passage trigram index was 2.0 MiB; installing all four
trigram indexes took 0.20 s. Peak pytest memory, including corpus setup, was 243 MiB.

Meaning and Combined still need a separate 10,000-page measurement with a fully populated meaning
index. Indexing can continue past 512 windows. Record coverage with the latency result and measure
relevance separately using labelled queries.

In the disposable backend test environment, set `CASEORG_SEARCH_OLLAMA_PORT` to the port of the
local BGE-M3 service. Run `pytest -q -s core/caseorg_core/search/test_retrieval_qualification.py`
for the short check. Set `CASEORG_QUALIFY_RETRIEVAL=1` to include the labelled English/Korean
evaluation. The report includes top-one accuracy, top-five recall, query latency, and how often
an unanswerable query returned a passage. A returned passage is a search candidate.

On the 26-passage synthetic corpus, raising the BGE-M3 cosine threshold from 0.32 to 0.45
removed all results for four unrelated, unanswerable questions in both modes. Top-five recall
changed from 52/52 to 51/52 in English and stayed at 52/52 in Korean. Both modes ranked the
labelled passage first on 47/52 English and 50/52 Korean queries. Warm p95 in this run was
0.65 s (English) and 0.72 s (Korean) for Meaning and 1.12 s and 1.47 s for Combined.
The separate calibration set retained all 12 labelled positives at 0.45. Nine of its 12
closely related unanswerable questions still returned candidates.

For the separate volume measurement, set `CASEORG_BENCHMARK_MEANING=1` and run
`pytest -q -s core/caseorg_core/search/test_search_volume.py::test_meaning_search_volume`
with the same model and database prerequisites. This builds the full meaning index first. Record
first-request and warm timings separately. The warm p95 target for Meaning is under five seconds.

### Document intelligence rollout and rollback

Set `CASEORG_DOCUMENT_INTELLIGENCE_DISABLED` to a comma-separated list in the environment of **both**
the API and worker. For Compose, set it in the installation's `.env` and recreate both containers;
restarting existing containers does not reload their environment. On a native installation, set it in
the process supervisor and restart both processes. Unknown names stop startup rather than silently
leaving a feature on. An empty list preserves current defaults; these switches do not install or opt
into optional engines.

| Switch | What stops |
|---|---|
| `evidence-linking` | Stops selected evidence matching, new automatic matching, ledger credit proposals and suggested links from evidence uses to existing events. Existing decisions remain. Automatic matching also requires each user to opt in for that case on this installation. |
| `tables`, `entity-matching` | New statement-row analysis or names-and-dates scans, respectively. Queued work stops; retry it after re-enabling the feature. Existing results and review decisions remain available. |
| `spreadsheet-import` | New standalone CSV, XLSX and ODS imports. Mail and archive attachments retain their original bytes and links without a spreadsheet reading. Already imported spreadsheets remain readable and can complete normal extraction. To read a spreadsheet attachment stored without a reading during the stop, import its original as a spreadsheet after re-enable. |
| `fact-extraction` | New scans, continuations and queued local fact inference. Existing proposals, decisions and citations remain accessible. |
| `similar-spelling`, `meaning-search`, `combined-search` | The named search modes, independently; a disabled mode falls back to ordinary search. The shared meaning index can be updated while either Meaning or Combined remains enabled. No index is dropped. |
| `pdf-layout`, `alternate-ocr` | New or retried previews, queued engine runs and promotion for the selected PDF engine. Existing previews can still be inspected or discarded, and earlier readings restored as a new generation. Standard PDF processing is still available. |
| `comparison` | New PDF/Word comparisons and the comparison panel's matching candidates. Saved tasks, their pinned source links and ordinary readers remain available. |

Use the [upgrade procedure](updates.md) before introducing workers that use a new schema. Bring up
compatible workers before exposing new UI actions. Start with synthetic fixtures and the optional packs
absent, then enable only qualified features for an explicit pilot in selected cases. Run bounded work
from the case: select sources for table or mention scans, continue fact scans one batch at a time, and
stop meaning indexing between requests. Cancel active document jobs from their status view and discard
unwanted PDF previews. Updating does not start a corpus-wide backfill.

For rollback, stop new submissions and pause UI traffic; drain running work or use those cancellation
controls before recreating the API and worker with the affected switch disabled. A settings change
does not interrupt work already running in an old process. If rolling a local model back, verify the
previous pinned model and matching index revision before re-enable. Rebuild disposable indexes with the
supported index commands instead of editing source data. Keep compatible readers, accepted records and
every cited reading generation. Rehearse a [coordinated database and vault restore](backup-restore.md)
on a disposable copy before production rollout; do not use database downgrade or deletion of cited
generations as a feature rollback.

Local qualification covered fresh API and worker startup on an isolated Compose network without
optional packs, an upgrade from `7143d19` including recovery from an injected migration failure, and
a separate coordinated restore with every switch disabled. The restored case retained the accepted
payment, comparison task, both cited statements and the pinned PDF reading; all restored vault blobs
passed hash verification.

On Apple Silicon, the ad-hoc-signed debug bundle passed the parser preflight and a headless packaged
watchdog test: it served the bundled web app and recovered PostgreSQL through launchd, as well as
Django and the worker, after each was stopped. A separate loopback-only run used the direct PostgreSQL
fallback, without optional packs. It upgraded a disposable profile seeded by the `7143d19` backend
with the current bundled Python and PostgreSQL, recorded a pre-upgrade restore point, and reopened a
citation to an older spreadsheet reading with its exact quote and original SHA-256 intact. The same
citation and digest survived removing and restoring the app bundle; ordinary search worked offline.

These are headless tests of runtime startup, recovery and bundle replacement, not tests of a signed
or notarized installer, Gatekeeper, the updater, or OS-level uninstall. Windows and Linux CI build
the desktop shell without a standalone bundle. For the complete Linux app and its check, see
[Cortex Case on Linux](linux-desktop.md). Production rollout remains unqualified.

## Everyday commands

For an optional demo login, set `DEMO_USERNAME` and a unique `DEMO_PASSWORD` in the
development `.env` before starting Compose. Only run `seed_demo` in a disposable
development project. It creates a staff account or updates an existing account
with the selected name.

```sh
docker compose --env-file .env -f apps/legal/server/compose.yaml exec app python manage.py seed_demo --reset
docker compose --env-file .env -f apps/legal/server/compose.yaml exec app python manage.py makemigrations
docker compose --env-file .env -f apps/legal/server/compose.yaml logs -f app worker
docker compose --env-file .env -f apps/legal/server/compose.yaml exec app python manage.py verify_vault
docker compose --env-file .env -f apps/legal/server/compose.yaml down
```

`seed_demo --reset` removes only proceedings flagged `is_synthetic`. Reviews in those demo proceedings are removed,
including reviews of real evidence; the real evidence remains. A real proceeding's review of synthetic evidence
blocks the reset rather than deleting the real review. See [CI](ci.md#running-the-same-checks-locally)
for backend tests and web checks.

### An owner who lost the phone and the recovery codes

Two-step sign-in can be turned off on the server itself. The password stays the same and is then enough to sign in, so
set two-step sign-in up again right away in **Settings → Account**. The activity log records it.

```sh
docker compose --env-file .env -f apps/legal/server/compose.prod.yaml exec app python manage.py turn_off_two_step <username>
```

It asks before changing anything; `--yes` skips the question. Every browser signed in to the account must then sign in
again. The authenticator key is stored encrypted with a key made
from `DJANGO_SECRET_KEY`. If that value changes (a restore onto a server with another `.env`, for example), authenticator
codes stop working: use a recovery code, or this command.

## Production startup (`compose.prod.yaml`)

Before loading real correspondence or evidence, run the hardened stack instead of the dev `runserver`/Vite stack:

1. Add non-superuser runtime credentials to `.env`:
   ```sh
   POSTGRES_APP_USER=caseorg_app
   POSTGRES_APP_PASSWORD=<strong-random-password>
   ```
2. Build and start the stack. Compose waits for the database and the one-shot upgrade job.
   The app and worker also require a healthy backup exporter.

   ```sh
   docker compose --env-file .env -f apps/legal/server/compose.prod.yaml up -d --build
   ```
3. Verify the runtime role (`NOSUPERUSER NOBYPASSRLS`) and Row-Level Security on all 5 sensitive tables:
   `review_privilegeassessment`, `review_restriction`, `documents_usegrant`, `ai_mcptoken`,
   `correspondence_mailaccount`.
   ```sh
   docker compose --env-file .env -f apps/legal/server/compose.prod.yaml exec app python manage.py setup_db_hardening --check
   ```
   The Health screen (`/api/health`) also reports `database_security` (role privileges and RLS coverage).
   Standalone SQL is in `apps/legal/server/postgres/harden.sql`.
4. Security headers: Django sets the Content-Security-Policy and the other security headers on every `/api/`
   response (`core/caseorg_core/platform/headers.py`); Nginx passes them through and sets the same policy only on
   the web app files it serves (`location /` in `apps/legal/server/nginx.conf`), so no header is sent twice. A change
   to the policy goes in both places. Use `curl -fsS -D - -o /dev/null http://127.0.0.1:<port>/api/health/live`
   and `curl -sI http://127.0.0.1:<port>/`. Each response should show one `Content-Security-Policy`.
   The web image precompresses the bundled JavaScript and CSS. Nginx serves these files with
   gzip negotiation. HTML and API responses keep their existing compression behavior.

The web container uses [Docker DNS](https://docs.docker.com/compose/how-tos/networking/) to
[refresh the app address](https://nginx.org/en/docs/http/ngx_http_upstream_module.html#server)
for both `/api/` and `/mcp`. After an app and worker restart, check `/api/health/live` through the web
port and reopen an evidence passage. This checks the route the browser uses even if Docker reassigned
the app address.

## Updating

Follow the [update guide](updates.md) for your installation. The paired TrueNAS and Mac
installation uses its own updater. The checkout-based Compose stacks use `scripts/update.sh`.

## Disconnected hearing packs

1. In **Binders**, freeze a binder edition to lock leaf ordering and exact document versions.
2. Export a **private** or **shareable** disconnected ZIP pack. Shareable packs automatically refuse privileged
   or non-shareable restricted items. Shareable PDF checks also refuse comments, annotations and unapplied redactions.
   When page content cannot be verified as visible, the pack rebuilds it from rendered page images.
   The shareable pack leaves excluded pages blank to preserve source-page references. Offline text search uses the
   PDF in the pack, so image-only copies do not contribute searchable text.
3. On an offline hearing laptop (only Python 3 required, no Docker or network):
   ```sh
   python3 verify_pack.py     # verifies every file in the pack against its SHA-256 manifest
   python3 open_reader.py     # opens the local loopback-only offline reader in your browser
   ```

## AI providers and MCP

- Configure AI providers with API keys in environment variables, or save them in the desktop app (below). Never commit
  secrets or store raw keys in Git.
- **Which key is used:** first the environment variable, if it is set (the provider's key name, or `ANTHROPIC_API_KEY`,
  `OPENAI_API_KEY` and `GEMINI_API_KEY` for agents); then the key saved in Settings. The server edition reads
  environment variables only. On Linux saved keys go into the keyring (GNOME Keyring, KWallet or KeePassXC); it must be
  unlocked. Unlike the Mac's keychain, it lets other programs of the signed-in user read them while it is unlocked. On Windows they go into Credential
  Manager, which other programs of the signed-in user can read too.
- **Saved keys (Mac app)** are items named `Cortex Case AI keys` in the login keychain. An app with another
  `CASEORG_DATA_DIR` has its own. The server and worker ask the app's own program (`cortex-case --key-store`) over
  standard input, with an 8-second limit. It answers only processes the running app started, and never opens a keychain
  window: a locked keychain or a refusal is shown as a message.
  - macOS ties a saved key to the app's signature. Builds so far have an ad hoc signature, so macOS takes every update
    for a new program: **save the key again after each update.** Until then, calls and runs that need it stop with a
    message that says so. Only updates signed with the same Developer ID would keep access.
  - The key is read when a call or agent run starts. An agent gets it only in its environment, and it is blanked out of
    the run's transcript. Codex also gets a saved key as `CODEX_API_KEY`, the name `codex exec` reads.
- **Google Gemini** is a provider kind of its own (`ai/services/gemini.py`, the `google-genai` package). Its key name
  is `GEMINI_API_KEY`. Use a key from a paid Google AI Studio project: under
  [Google's terms](https://aistudio.google.com/docs/terms), what is sent with a free key may be used to improve its
  products and read by people.
- Cloud/hosted AI providers and `hosted_ai` MCP tokens are automatically refused:
  - items with active privilege assessments (`asserted`, `disputed`, `potential`);
  - items with non-shareable restrictions.

  The refusal comes from `review/policy.py`.
- To set up Codex, Claude Code and Hermes Agent over local stdio MCP (`python -m caseorg_core.ai.mcp_server`), see
  [mcp-setup.md](mcp-setup.md).

### Managed AI agents' folder (`AGENT_DATA_DIR`)

The command-line agents the app manages (Claude Code, Codex CLI, Gemini CLI) keep their sign-ins, settings,
caches and per-run scratch folders in `AGENT_DATA_DIR`. Both compose files set it to `/agent-data` on the
`agent_data` volume, beside the vault and never in it, so agent data is not in backups. Without the setting the
folder is `agent-data` beside `VAULT_DIR`.

- Agents refuse to start when `AGENT_DATA_DIR` is inside (or contains) the vault, the backup folder or a connected
  evidence drive. Health shows **AI agent data folder** and Settings › AI agents shows the reason.
- Older installs kept it at `VAULT_DIR/_agents`. It is moved once, the first time agent storage is used, or with
  `docker compose --env-file .env -f apps/legal/server/compose.yaml run --rm app python manage.py move_agent_data`. Sign-ins move
  with it; anything already at the new place is never overwritten (it stays in `_agents` and is listed in the log).
- An update keeps the version it replaces (Settings › Command-line agents sets how many, one by default). **Use v…** beside an
  agent switches to a kept version and back; nothing is downloaded and a run under way is not affected. A clean-up
  never removes the version in use.
- Health has a row for each agent: version, where it is, whether an API key is set and the last run that finished.
- Each agent runs inside a Linux Landlock sandbox (kernel feature, nothing to install): it and anything it starts
  can open only system program folders, its own home, the shared temp and cache folders, its installed versions
  and the run's scratch folder. Settings › AI agents says, per agent, how "case tools only" is enforced, or that the
  agent will not start. See [mcp-setup.md](mcp-setup.md#6-managed-agents-sandbox).

## Read-only mail connectors

- **Archive-only & read-only:** deleting or removing an imported email in the app never deletes or changes anything on
  the mail server, and a durable local archive ledger (`MailArchivedMessage`) prevents previously archived emails from
  being refetched.
- **IMAP** uses `BODY.PEEK[]` and `readonly=True` exclusively, so messages are never marked read, moved or changed on
  the mail server. Supports browsing personal and shared namespace folders, filtering by IMAP keywords/flags (or Gmail
  labels via `X-GM-LABELS`), and restricting collection to configured folders and tags.
- **Microsoft Graph** uses delegated `Mail.Read` for the signed-in mailbox and `Mail.Read.Shared` for a mailbox
  shared through Exchange. Register a public client in Microsoft Entra and enable public client flows for device
  sign-in. Enter the registration's directory and application IDs when adding the first Outlook account. Additional
  accounts can reuse the signed-in connection's registration. Microsoft Authentication Library (MSAL) handles token
  acquisition and renewal. The app also requests `User.Read` to bind the connection to the signed-in identity.
  See [Microsoft Authentication Library](https://learn.microsoft.com/en-us/entra/msal/python/getting-started/acquiring-tokens)
  and [shared folder access](https://learn.microsoft.com/en-us/graph/outlook-share-messages-folders).
- Set `CORRESPONDENCE_GRAPH_TOKEN_KEY` in the app and worker environment to a Fernet key generated inside a backend
  environment with `python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'`.
  Keep the key with the deployment secrets. Graph access and refresh tokens are encrypted in the local database.
  IMAP and existing manual Graph connections can use their configured secret environment variable.
- Desktop installs use the local desktop secret for Graph encryption by default. To carry over an existing
  desktop connection that used a custom key, keep supplying that key in the environment or save it as
  `graph-token.key` in the desktop data folder with owner-only permissions.
- For an Entra application connection, enter the directory (tenant) ID, application (client) ID, **client secret
  value**, and exact mailbox email in Mail accounts. Cortex Case encrypts the secret and renews application access
  tokens automatically. Use **Test** to verify access to that mailbox before selecting folders. In Exchange, use
  [Application RBAC](https://learn.microsoft.com/en-us/exchange/permissions-exo/application-rbac) to scope
  application Mail.Read to the intended mailboxes. The connector uses the
  [Microsoft client credentials flow](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-client-creds-grant-flow).
- A successful token request only confirms the Entra credentials. **Test** also asks Graph for folder metadata
  from the saved mailbox. If Graph denies access, the Exchange admin can run
  `Test-ServicePrincipalAuthorization -Identity <application-client-id> -Resource <mailbox-email>` and check
  for **Application Mail.Read** with **InScope = True**. When setting up Application RBAC, use the service
  principal object ID from **Enterprise applications**, and preview the recipient filter to confirm it matches
  exactly the intended mailbox. Unscoped Entra grants and Exchange-scoped grants are additive. The Exchange
  test bypasses the permissions cache, so Graph can take longer to reflect a change. See
  [Microsoft's scope and authorization checks](https://learn.microsoft.com/en-us/exchange/permissions-exo/application-rbac#testing-authorization).
- Each Graph connection is owned by the signed-in app user and selects folders from one mailbox. Use a separate
  connection for each additional mailbox. Folder sync follows Graph's folder-scoped delta pages and saves new mail
  to the Correspondence Inbox for later case assignment. Cursor checkpoints survive a failed page.
- Preview follows pages throughout the selected folder. Text search reads the subject, sender and body within
  that folder. Imports check required categories before requesting the original MIME and attachments. The Django Q
  worker checks enabled automatic connections every 15 minutes.
- Run `python manage.py review_legacy_mail_filing` to list mail with historical Evidence labels or conflicting
  placements for review. The report prints labels and current areas. Existing files, aliases and recorded evidence
  uses stay available for review.

## Court & trial calendar sync

- One-way push (`modules/legal/caseorg_legal/court_calendar/`) of **court and trial dates only** (trials, pre-trial
  conferences, application hearings, and court-ordered compliance deadlines — never evidence, correspondence, factual
  chronology, or privileged notes).
- Supports **Microsoft 365 / Outlook (Graph `Calendars.ReadWrite`, including shared mailboxes)**, **CalDAV (Apple
  iCloud, Fastmail, Nextcloud)**, and one-click **`.ics` export**.
- Users can load calendars from the server and choose a default target calendar per account plus an optional per-case
  override. Credentials stay in server environment variables (`secret_env_var`).

## Chat import folder

Chat exports can be read from a folder on the host instead of uploaded: exports over the 512 MB upload cap, and
whole unzipped export folders whose other files become linked attachments.

1. Set the host folder in `.env` (see `apps/legal/server/.env.example`):
   ```sh
   CHAT_IMPORT_HOST_DIR=/Volumes/Evidence/chat-exports
   ```
   Without it, `compose.yaml` uses `imports/` at the repository root (git-ignored).
2. `compose.yaml` mounts that folder **read-only** at `/imports` in `app` and `worker`, and sets
   `CHAT_IMPORT_DIRS=/imports`. `CHAT_IMPORT_DIRS` takes colon-separated absolute paths; empty turns path import
   off. The app opens only regular files inside these folders (symlinks are refused) and copies what it imports into the
   vault.
3. Recreate the containers: `docker compose --env-file .env -f apps/legal/server/compose.yaml up -d app worker`.

Keep an export folder in place until its attachments have finished importing in the background.
`compose.prod.yaml` does not mount an import folder yet.

## Speech models (voice-note transcripts)

Transcripts of voice notes are made by a Whisper model on the server itself (`faster-whisper`); sound is never sent
anywhere. Models are not in the image: one is downloaded from Hugging Face when someone presses **Download** under
Settings › Local AI: speech, and at no other time. Only the `worker` needs internet access for that, once per model.

- Models are kept in `SPEECH_MODELS_DIR`. Both compose files set it to `/models` on the `speech_models` volume, outside
  the vault (and so outside backups; a model can always be downloaded again). Without the setting the folder is
  `speech-models` beside `VAULT_DIR`. A folder inside the vault is refused.
- For a server that is never online, copy a model's files (`config.json`, `model.bin`, `tokenizer.json`,
  `vocabulary.*`) into `<SPEECH_MODELS_DIR>/faster-whisper/<name>/` and press **Check the folder**.
- Transcribing runs on the CPU in the `worker`, one file at a time. The larger models need a few GB of memory
  while they run (not measured for this app yet).

## External programs and fonts

OCR (Tesseract, OCRmyPDF with Ghostscript), Word → PDF (LibreOffice), Pandoc, qpdf and the PostgreSQL backup tools
(`pg_dump`, `pg_restore`) are separate programs. The server image installs them; a desktop install may bundle some
and find the others on the computer. The app finds each one (`core/caseorg_core/platform/tools.py`) in this order:

1. `CASEORG_TOOL_<NAME>`: the full path to that program, for example
   `CASEORG_TOOL_SOFFICE=/Applications/LibreOffice.app/Contents/MacOS/soffice`. Names: `SOFFICE`, `TESSERACT`,
   `OCRMYPDF`, `GS`, `QPDF`, `PANDOC`, `PG_DUMP`, `PG_RESTORE`. If it is set but wrong, the tool counts as not
   installed; the app does not look elsewhere.
2. `CASEORG_TOOLS_DIR` (setting `TOOLS_DIR`): a folder of bundled programs, `<folder>/<name>` or
   `<folder>/bin/<name>`.
3. `PATH`.
4. The usual install places: the LibreOffice and Postgres.app bundles on macOS, Homebrew (`/opt/homebrew/bin`,
   `/usr/local/bin`), `/usr/lib/libreoffice`, and `Program Files` on Windows.

What was found is remembered until the next **Check again** on the Health screen, which searches again and shows
each program's path and version, or "Not installed" and what stops working without it. OCR, Word → PDF, Pandoc
and qpdf are optional: without them files still import, and a file that needs the missing program is marked
**Needs review** with the reason ("LibreOffice is not installed on this computer …"). Install the program, then
**Retry** the file from Health. Word drafts still export to PDF from their text; freezing a Word revision needs
LibreOffice.

PDFs the app makes (chat exhibits and reports, email reading copies, binder indexes, notes, analysis exports) use
fonts shipped in `core/caseorg_core/platform/fonts/`, not the computer's: DejaVu Sans (regular, bold, oblique) and
DejaVu Sans Mono, and Noto Sans CJK KR (regular, bold) cut down to Latin, all of Hangul, kana and about 6,900 common
Han characters (14 MB together). Han characters outside that set print as empty boxes, like emoji. A missing font
file stops the PDF with an error naming the file; it never quietly falls back to a font without Korean.
`scripts/subset-cjk-font.py` rebuilds the Korean subset. Licences: `LICENSE-DejaVu.txt` (Bitstream Vera) and
`LICENSE-NotoSansCJK-OFL.txt` (SIL Open Font License 1.1) beside the fonts.

## Acceptance checks

The browser walk-through is `tests/acceptance/acceptance.mjs`. It uses Playwright, runs from the host
against the running stack, and uses synthetic data only; the comment at its top says how to run it.

Run `node tests/acceptance/evidence-chat-flags.mjs` with the same Playwright setup and a fresh
loopback stack seeded with `seed_demo`. Set `BASE`, `DEMO_USERNAME` and `DEMO_PASSWORD`, and
run the Django Q worker so the script can file and re-read its synthetic chat. The script checks
that the Importance view opens the original reading after a newer one is published and that the
proposition, event and claim link still cite the selected messages after reload.

The layout audit, `tests/acceptance/layout-audit.mjs`, runs the same way after any change to a panel,
dialog or form. It opens every screen at four window sizes, including 800×600 (a 1600px window at 200%
zoom). On each screen it walks the panel tabs, drags the details divider and opens the "…" dialogs. It
fails when a control is outside the window, cut off or covered. Pass `--quick` for two sizes only, or
`--only=<path text>` for some screens. The rules it checks are listed at the top of the script.

The document intelligence M7 walk-through uses a freshly migrated disposable database and vault.
Install `apps/legal/backend/requirements-dev.txt` in the test environment. With that stack configured,
set `DEMO_USERNAME` and `DEMO_PASSWORD` to test-only values, `BASE` to the loopback frontend URL, and
`M7_FIXTURE` to an absolute path in the scratch directory. Use the same Playwright setup as above
(`CHROMIUM_PATH` is optional).

```sh
python apps/legal/backend/manage.py shell < tests/acceptance/seed-document-intelligence-m7.py
node tests/acceptance/document-intelligence-m7.mjs
```

The script follows a timeline source, comparison task, and payment, then verifies reviewed allocation
and undo, a reference recheck after import, and navigation to a pinned comparison reading. Start
with a fresh disposable stack each time; the walk-through records decisions and imports evidence.
