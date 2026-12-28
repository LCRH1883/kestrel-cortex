# Running Kestrel Cortex OSINT

The Mac app and the local server use the same OSINT installation. The installation has its own local account, signing secret for sessions, PostgreSQL database, queue and product version.

## Install and open

Start Docker with the Compose plugin. Building the Mac window from source also requires the Xcode command line tools. From the repository root run:

```sh
apps/osint/install.sh
```

On macOS, open **Kestrel Cortex OSINT** in your user's Applications folder. On macOS or Linux, you can also open [the local workspace](http://127.0.0.1:5184). Create the first OSINT account in the setup screen. Sign in with that account on subsequent visits.

The installer builds the OSINT image, starts its database, web server and worker, and installs the runtime files. All three services run in the `kestrel-cortex-osint` Compose project. The only published port listens on the local loopback interface. Once installed, the checkout can be moved or closed. Docker must be running to use the app.

The backend builds Pillow from a checksum-verified upstream revision containing the
[ImageMath fix](https://github.com/python-pillow/Pillow/commit/f1d7ae17507a9131ee5f7599dd045a6ef4d40e08).
Docker needs access to GitHub and Debian packages for that step. The compiler and development headers
are removed before the image runs.

## Data and startup

| Item | Location |
|---|---|
| Mac application | `~/Applications/Kestrel Cortex OSINT.app` |
| Installed runtime and private service credentials on macOS | `~/Library/Application Support/Kestrel Cortex OSINT/` |
| Installed runtime on Linux | `$XDG_DATA_HOME/kestrel-cortex-osint/`, defaulting to `~/.local/share/kestrel-cortex-osint/` |
| Accounts, investigations, research, capture receipts, pinned readings, machine transcripts, citations, findings, saved PDF reports, searches, alerts and private reviews | Database `caseorg_osint` in Docker volume `kestrel-cortex-osint_pgdata` |
| Original evidence files | Docker volume `kestrel-cortex-osint_vault`, mounted at `/var/lib/osint/vault` and partitioned by investigation UUID |
| Optional speech models | Docker volume `kestrel-cortex-osint_speech`, mounted at `/var/lib/osint/speech` |
| Source and version for this product | [Product manifest](../../apps/osint/product.toml) and [VERSION](../../apps/osint/VERSION) |

The following commands run from the installed directory and work independently of the repository.

```sh
./osint status
./osint start
./osint url
./osint logs
./osint stop
./osint backup <file>
./osint restore <file>
./osint reset-password
```

Stopping the services retains records, files and credentials. Rerun the source installer to build an updated OSINT image and apply OSINT migrations. The installer retains existing database credentials.

Use `OSINT_INSTALL_DIR` for an alternate runtime directory, `OSINT_PORT` for a different initial loopback port, or `OSINT_SERVER_ONLY=1` to install just the local server. To change the port of an existing installation, edit its `OSINT_PORT` in its private `.env` and run `./osint start`.

## Back up and restore

In the Mac app choose **File → Back Up…**, or select your username at the top right and choose **Back up…**. Enter and repeat a separate password of at least 12 characters. Store the password separately. Resetting your account password cannot recover a lost backup password. You can keep working while a backup runs. It holds the investigations, preserved originals, transcript lines, saved reports and your account in one `.osintbackup` file. OSINT reads the finished file back and verifies every original before reporting success. If an original in the workspace is missing or damaged, the backup leaves it out and says so.

Mac backups use password-based encryption. Restore with the same password. Leave the password blank only for older unencrypted backups. Keep the runtime on a private disk with space for temporary unencrypted copies during backup and restore. The safety copy made before an encrypted restore uses the same password.

For the command line, use `./osint backup-encrypted <file>` and `./osint restore-encrypted <file>`. Supply one newline-terminated password on standard input from a private pipe. The older `./osint backup <file>` command **writes an unencrypted file**. The older `restore` command accepts unencrypted files only. Restore only your own trusted archives.

**File → Restore a Backup…** replaces the whole workspace, including the account and its password. On a new computer, install OSINT and restore from the setup screen before creating an account. A restore works in this order:

1. OSINT checks the entire backup. A damaged or incomplete file, one from another product, or one from a newer version is refused with the workspace unchanged.
2. It saves the current workspace to `backups/before-restore-<time>.osintbackup` in the installed runtime directory. Restore that file to undo. If the copy cannot be made, the restore stops. `--skip-safety-copy` continues without one and keeps the earlier database under another name.
3. It loads the backup beside the current database, then switches. If any step fails, OSINT reopens the previous workspace.

Restoring never removes originals already in the vault. A damaged original is set aside and replaced by the verified copy from the backup. Safety copies stay until you delete them. An older backup is upgraded when OSINT opens it.

A backup includes the Trash. It also keeps everything you delete permanently afterwards, and so do the safety copies. To erase something everywhere, delete those older files too. Permanent deletion waits while a backup is being made.

## Transfer one investigation

With the investigation open, choose **Export investigation…** on Overview in the Mac app. Choose a file and confirm a separate password of at least 12 characters. On your other Mac, open **Investigations → Import investigation…**, select your own trusted `.osinttransfer` file and enter its password. Use matching versions and a workspace with one active owner. Import creates an independent investigation with new local record IDs, even if an investigation with the same title exists.

This is a private migration. It includes readable originals even when report sharing is off, private notes, review history, citations, map layers and saved reports. Do not send it to a report recipient. A trashed or unreadable original blocks transfer of the whole investigation. Attachments and report citations point at the new copies. Existing frozen PDF bytes are preserved. Ownership and analyst references move to the receiving account. Review decisions tied to old record IDs may need reconfirmation. Page monitoring pauses and unfinished transcription and OCR jobs stop. Shared checklist templates, account credentials and unrelated investigations stay behind.

For a running local workspace, `./osint export-investigation <file> <id>` and `./osint import-investigation <file>` accept the password over a private pipe as above. The investigation ID is the number after `/investigations/` in its URL.

## Move files and investigations to the Trash

Choose **Move to Trash** on an original file or an investigation. The item and every record that cites it disappear from lists, search, alerts and reports. Nothing is erased. Open **Trash** in the side menu and choose **Restore** to bring everything back. The Trash is never emptied automatically.

**Delete permanently** erases the file, its readings, all its transcripts and its citations. The confirmation first lists the effect:

- Entities taken from the file are deleted, along with their relationships and details.
- Relationships, events, places and entity details that no other evidence supports are deleted.
- Findings, research entries, tasks, leads and hypotheses stay and lose only that citation.
- The stored file stays if another original in the investigation has identical contents.

An original that a saved report cites cannot be deleted permanently, and neither can an investigation that has a saved report. Both can stay in the Trash.

## Change or recover your password

Select your username, enter your current password and choose a new one. Other signed-in windows are signed out. If you have forgotten it, use **Set a new one** on the sign-in screen or **File → Reset Password…** in the Mac app, which first asks for Touch ID or your Mac password. Elsewhere run `./osint reset-password` on the computer that runs OSINT.

## Start an investigation

Choose **All investigations → New investigation** and enter a title. **Blank** starts with an empty research question and scope. Three optional templates suggest a question, a scope and three tasks.

| Template | What to check |
|---|---|
| **Person** | Distinguish people with similar names, verify professional roles and review gaps in the timeline. |
| **Company** | Confirm the registration, trace changes in ownership and management, and check the latest status. |
| **Website** | Preserve page versions, compare changes and verify the publisher and dates. |

Edit or clear the question and scope. Uncheck any tasks you want to leave out, including all three. You can switch between templates without losing your edits while the window is open. **Create investigation** saves only the selected version.

The tasks appear on **Overview** and in **Tasks & leads**. Open one to edit it, schedule it or attach a citation. Templates run locally and collect no evidence. Each new investigation gets its own tasks. Editing an existing investigation leaves its tasks untouched.

### Reuse a checklist

In **New investigation**, enter a question and scope and open **Manage reusable checklists**. Name your template and enter one task title per line, up to 30. **Save as template** saves those prompts and the typed list to your account immediately, even if you cancel the new investigation. Leave private details out of reusable prompts. Select the template and confirm **Remove selected template** to remove it from the library. Existing tasks stay independent.

Use **All investigations** to search titles, questions and scopes. Filter the list to open or closed investigations, or those with pending review alerts.

### Search and compare from All investigations

Use **Search across investigations** for a name, phrase or identifier. Choose a record type to narrow the search. **Search all** checks successive groups of five local investigations automatically and lists the ones with matches. Expand a title to inspect the matches or open its full results. Records in the Trash and evidence you cannot read are excluded.

Open **Compare investigations and check for contradictions**. For connections, select two investigations. The comparison looks for shared names, aliases, identifiers and contact details in cited entities and their attributes. It ignores case and repeated spaces and compares phone numbers without punctuation. A shared name may refer to different people. Follow the citation links before drawing conclusions. The app leaves the two investigations separate.

For possible conflicts, select one investigation and leave **Compare with** on the internal check. It flags different day dates for events with the same title, differing values for one profile field, conflicting identifiers under a shared name and different statements under the same finding title. It also shows opposing citation roles. These rules can flag a change over time, a recurring event or a difference in wording. They do not determine which source is correct. Each comparison checks up to 500 records per type and investigation.

## Start from Overview and search the investigation

Open an investigation to see its question, scope and dashboard. Select a total to open that register. **Tasks & leads** shows the next five active items by due or follow-up date. The overdue, due today and follow-up links open the corresponding filters. **Review** separates new local alerts, alert follow-ups, evidence flags and findings due for review. A task with both dates can appear in more than one filter.

**Needs attention** lists active leads, overdue tasks and leads, findings with citations marked as contradicting, uncited findings and non-rejected hypotheses with recorded gaps. Each group shows the count and links to the newest three records. These are analyst-entered signals. The app does not infer contradictions from text.

**Recent activity** opens the eight most recently created or updated records with known dates. Each record appears once. Older records without an edit date still count toward totals. A timeline event’s historical date stays separate from when you last edited it.

Use **Search** in the sidebar, the field on **Overview**, or **⌘K** on Mac and **Ctrl+K** elsewhere. Enter a name, phrase or identifier. The search is case-insensitive and treats punctuation literally. It starts inside the current investigation. Choose **Search all investigations** after entering a query to check your accessible investigations in alphabetical batches of five. Choose **Next** to search the next batch, even when the current one has no matches. Open an investigation title for all its results. It searches file metadata, readable text and machine transcripts, every imported CSV column, citation excerpts, research notes, evidence references, entities and aliases, attributes, relationships, events, places, findings, hypotheses, tasks, leads, private flag notes and saved report text. It sends no queries to outside services.

Results are grouped by record type. Each group shows up to three matches. Use **View all** or choose a type to page through its matches. An original opens on its first matching page when available. A row, citation or attribute opens at the saved location. A file, a passage and a finding can each match the same words. If a file fails verification, the affected excerpt stays hidden and other results remain available.

### Review the audit log

Both logs open with the 50 most recent actions, newest first. Choose **Older actions** to page back or **Latest actions** to return to the newest entries.

Open **Investigation audit log** on Overview or **Account and backups → Workspace audit log**. Each successful investigation write, review decision or download request records a time, action and numeric record references. The workspace log also covers personal investigation transfers and permanent deletions. It starts at upgrade time and does not reconstruct earlier edits. A download entry means the server accepted the request. It cannot confirm where the file was saved.

The log belongs to the local account. It survives permanent deletion of a file or investigation and is included in whole-workspace backups. Single-investigation transfers leave the log behind. Entries omit filenames, excerpts, search terms and notes. The database blocks edits and deletion of individual entries. This log covers application actions, not direct database administration or every background worker step.

## Keep a research journal

Choose **Research → Add entry**. Record a query or activity, URL, notes, outcome and next step. Filter by outcome to revisit negative or inconclusive results. Older notes start with **Not recorded**. Add up to twelve saved citations, or use **Add journal entry** beside an existing citation.

A saved next step offers **Create task** and **Create lead**. Review the proposed title and citations before saving. Use **Linked tasks and leads** to see follow-ups. Editing the journal leaves those items unchanged. Removing an entry unlinks its work and preserves the work’s own citations.

## Browse the source directory

Open **Evidence → Source directory** to group sources by publisher or website. Filter for unassessed captures or bookmarks with no linked file. **Add bookmark** saves a reference locally. Open a bookmark and choose **Save original file** to link evidence to it. A matching URL alone does not establish that link. Check **Capture details** for the assessment and fingerprint of a specific version.

## Track tasks and leads

Choose **New lead** to record something worth checking or **New task** for a specific action. Set priority, status, next step, notes, a due date or a follow-up date as needed. Dates use your local calendar. Work can start without evidence. From a saved citation, **Add lead** and **Add task** preselect the source. Each item can keep up to twelve citations.

Open a lead and choose **Convert to task** to keep its notes, deadlines, links and record ID. Conversion is one way. **Mark done** and **Dismiss** move items out of active work. Choose **Closed** in the status filter to find an earlier item and **Reopen** to return it to active work.

## Compare explanations

Open **Hypotheses** and choose **New hypothesis**, or use **Start a hypothesis from this finding**. Give each explanation a title, status, confidence, rationale and open questions. Add up to 40 cited findings. For each finding choose **Supports**, **Contradicts** or **Qualifies** and record why. The same finding can support one explanation and contradict another. This assessment is separate from the role of each citation within the finding.

Open an explanation and use **Compare with** to line up the two assessments. Follow the finding or a source link to inspect the underlying record. If a finding changes, review its current evidence and the earlier citations before confirming the revised assessment. Withdrawing read access to an original used by either version hides the dependent hypothesis. Working assessments and task notes stay out of the PDF.

## From original evidence to a cited report

1. Open an investigation and go to **Evidence → Save original file**. Choose a local file up to 32 MiB, or an audio or video recording up to 1 GiB. You can record a source URL, publisher, dates and capture limitations. Select **Preserve file**. To attach a file to an existing evidence reference, open that reference and choose **Save original file** there.
2. Open **Capture receipt** to see the SHA-256 digest, collector and capture time. **Download original** retrieves the verified bytes. For a later edition of a source, use **Save another capture**. Each capture has its own receipt, and existing citations continue to point to the version originally cited.
3. Select a passage in the reading and choose **Cite selected passage**, or choose **Cite entire file**. Passages can cover up to 2,000 characters on one page or text section. The reader handles PDFs with embedded text, Word (`.docx`), Excel (`.xlsx`), email (`.eml`, `.msg`), UTF-8 text, Markdown, CSV, TSV, JSON, XML and saved HTML. Images and scans also support region citations and local OCR. For a long or partially readable source, the reader indicates when its text coverage is partial.
4. Choose **Use in a finding**, enter the finding and select how the citation relates to it. A citation can support, contradict or qualify the finding. To include the finding in a report, enable **Allow citations from this original in shared reports** on each cited original. New originals start with sharing off.
5. In the investigation’s **Reports** tab, select findings, choose **Preview report**, and review the text and source appendix as the recipient will see them. Choose **Create PDF report**, then **Download PDF**. In an offline PDF reader, follow a numbered citation to its appendix entry for the filename, version, locator, digest and selected excerpt. **Saved reports** retains the exact PDF for each revision.

Withdrawing report permission blocks future downloads of saved reports that cite the original. PDFs already downloaded remain readable offline. If a selected passage contains a character the bundled PDF fonts cannot render, export reports the problem and preserves the original citation. The investigation’s Research journal and Evidence references remain available for private notes and leads.

### Import a folder or multiple files

In **Evidence**, expand **Folder & multiple file import**. Select one folder or multiple files and review the queue, including relative paths, before choosing **Start or resume**. Each accepted file becomes an original with the usual size limits. Folder paths appear in the capture notes. For searchable public-record columns or website replay, use the dedicated CSV and WACZ importers instead.

OSINT uploads one file at a time while you work in the same window. The queue stays attached to the original investigation when you navigate. Identical bytes already readable in that investigation link to the verified original. To intentionally preserve a second copy, use **Save another capture**. Pause, retry failed files or discard the remaining queue. A file in progress may finish when you pause. Reloading, closing or signing out loses the pending selection. Reselecting the folder skips saved duplicates.

### Queue work that can finish after closing the window

Choose **Queue uploads for background import** before selecting files. Keep the window open until each upload says **Staged**. The local database holds the pending bytes until the worker saves a verified original, finds a duplicate or you discard the upload. Files still waiting to upload must be selected again if you close the window. Allow room for both the staged copy and the original.

Open **Evidence → Background work and batch processing** with the search cleared. Select up to 50 saved files and queue OCR, transcription with an installed model and automatic language detection, or entity suggestions. The worker skips incompatible files. Docker must be running. Queue entity suggestions after OCR or transcription finishes to include the new text. Each file returns up to 500 suggestions for manual review.

Open an original to inspect its results or stop active recognition. Use **Resume** for interrupted jobs. Putting the investigation in the Trash pauses its queued work. Restoring access does not automatically resume it. A full backup includes staged uploads and job history. After restore, resume pending work manually. A single-investigation transfer excludes local queues and report drafts.

### Verify evidence and review suggested entities

Clear any file search and open **Evidence integrity**. Start verification to read each accessible original and compare its size and SHA-256 digest with the receipt. Unavailable files may be missing, unreadable or changed. A failed check indicates that the request could not finish. Unchecked files have no result yet. Open the original to inspect its capture details. Verification does not repair files or establish the truth of a source.

Open **Find entities in saved text**. Choose document text, recognized text or machine transcripts, then optionally select one original. Local patterns suggest people, organizations, street addresses, email addresses and telephone numbers. The patterns favour Latin-script names and English address formats. Expect missed matches and false positives. Each batch covers up to 25 pages or transcript lines and 40 suggestions. Continue with **Next batch** even if the current one has no matches.

Read the source before choosing **Approve and cite**. Approval creates an entity and pins the exact passage. For OCR, check the image first. For speech, listen to the recording first. Confirm your review to pin the image line or recording interval. Machine text stays separate. **Skip** hides a suggestion for this view only. Repeated independent observations can be compared under **Entities**.

### Save and restore report drafts

Edit the title, summary, template or findings in **Reports** and wait for **Saved** before closing the window. **Saved drafts** reopens a draft. Use **New draft** for a blank selection, **Save as copy** to branch a report, and **Move up** to change finding order. If another window saved changes, save your edits as a copy or reload the latest draft.

**Restore version** copies an earlier selection into a new version. Each draft keeps its latest 30 versions. The draft links to current findings and respects current access. A frozen report preserves the exact approved content. Full workspace backups include drafts.

### Choose a report template

In **Reports**, add an optional executive summary and select **Standard brief**, **Brief with timeline** or **Illustrated report with timeline, map and graph**. The standard format contains findings and their sources. Chronology adds the first 30 dated events in chronological order. The illustrated template can also show 12 mapped places and 12 relationships in record order. Map numbers identify coordinates on a north-up chart. The graph key gives relationship direction. Offline street layers and private notes stay out.

Only observations fully supported by citations in the selected findings qualify. For example, a relationship needs its own citations and those of both endpoints. A second citation on the same file is still a separate citation. Check every diagram, location and summary in **Preview report**. If the included data changes before you save, preview again. Once saved, the recipient view and PDF retain the approved content.

### Ask the local model about a citation

Start Ollama on the Mac with a local `qwen3.5:4b-q4_K_M` or `qwen3.5:4b` model installed. The OSINT server uses Docker Desktop’s host connection on port 11434. Keep Ollama local. The app does not install a model or use a hosted fallback.

Open a saved text passage or quoted CSV cell. Under **Local AI**, choose suggestions or a translation language and select **Run locally**. Only the selected quote goes to the model with the instructions. Suggestions include a matching excerpt. Check the meaning and context before opening an entity, event or relationship form with the citation attached. A matching excerpt cannot establish that a suggestion is true. Answers are temporary and do not enter reports automatically.

### Read Word, Excel and email files

OSINT reads these files on this computer and never opens linked content. A note above the text says what the reading leaves out. Check it before you rely on a passage.

| File | What the reading contains | Citation |
|---|---|---|
| Word `.docx` | Paragraphs, tables, footnotes, endnotes and comments. Tracked insertions are kept. Tracked deletions, hidden text, headers, footers, text boxes and images are left out. | Part of the document and characters |
| Excel `.xlsx` | Each sheet, with one line per row and tabs between cells. Hidden sheets, rows and columns are included and labelled in the note. Formulas show the result saved in the file. | Sheet, row and characters |
| Email `.eml`, `.msg` | Sender, recipients, date, subject and message. The note lists attachments. | Characters in the email |

Password-protected files, macro workbooks, workbooks with external links and older `.doc` or `.xls` files are preserved without a reading. Word and Excel readings have no printed page numbers. A file preserved before this feature keeps its earlier reading. Use **Save another capture** with the same file to add a readable version.

### Save email attachments as evidence

Open a preserved email. **Attachments** lists the attached files and emails. Choose **Save as evidence** on one, or **Save all**. Each becomes its own original with its own fingerprint, and records the email it came from. Report sharing starts off. Saving the same attachment again opens the copy you already have. Outlook emails attached inside an Outlook file are rebuilt rather than copied exactly, and their record says so.

### Check the details stored in a photo

A JPEG, PNG, TIFF, WebP or iPhone HEIC image shows the camera, lens, software, date and location stored in the file. If no time zone is stored, the date is the camera's own clock. These details can be wrong or edited, and many apps remove them. Choose **Add location to map** to start a place with the coordinates filled in and the photo cited.

### Play a recording and cite a moment

Open a preserved audio or video file to play it. Pause where the moment begins and choose **Start here**, then **End here** where it finishes, or write the times, such as `5:24.5`. **Play moment** checks the choice. **Cite this moment** saves a citation such as "Recording 5:24.0–5:31.5" that works in findings, events, places and reports like any other. Opening the citation returns the player to its start. A report shows the file, the times and its fingerprint. The recording and machine transcript stay out of the PDF.

The player uses what this computer can play. MP3, M4A, WAV, MP4 and MOV work in the Mac app. Older formats such as WMA, WMV and AVI are preserved and can be downloaded. Backups contain every recording in full, so they grow with them.

### Transcribe audio or video locally

1. Open an audio or video file in **Evidence**. Older preserved recordings work too. Under **Machine transcript**, choose **Base** (about 141 MiB, faster) or **Small** (about 464 MiB, often more accurate). Choose the spoken language or leave **Detect automatically** selected.
2. If the model is missing, choose **Download Base** or **Download Small**. This requests the model files from Hugging Face and verifies them against the checksums included with OSINT. You can pause and resume the download. The request contains no recording, filename, investigation details or search terms.
3. Choose **Transcribe recording**. The worker listens to the first audio track on this computer. With the model installed, transcription works offline. You can leave the page. For long recordings, each finished section is saved and becomes searchable. **Stop transcription** keeps those sections. **Continue transcription** resumes from the last saved position.
4. Use **Find in transcript** to look for a word or phrase within a line. Choose a line to cue the player and fill in **From** and **To**. Shift-click a second line on the same page to extend the selection. On long transcripts, **Follow playback** keeps the current line in view. Scrolling the list by hand pauses following.
5. Use **Play moment** to check the words and timing, adjust the range and choose **Cite this moment**. Speech recognition can miss words, mishear names or invent speech. The citation points to the original recording and time range. The app never treats machine text as a verified quote.

**New transcript** lets you try another model or language. Use **Saved transcripts** to switch between readings. A finished reading for the same settings opens again without reprocessing. Each version stays attached to that original. Moving the file or investigation to the Trash or withdrawing read access stops processing and hides the readings. Restoring access lets you choose when to continue.

A video needs a readable audio track. Silence can yield no lines. Transcription supports recordings up to the player's 48-hour time limit. If processing is interrupted, reopen the recording and choose **Continue transcription**. If the worker stopped unexpectedly it may take four minutes for that option to appear. If the computer repeatedly runs out of time, try Base or try again when it is less busy.

Backups include saved lines and progress. Speech models and pending queue tasks are excluded. A restored transcript is readable and searchable without a model. To resume an unfinished one on another computer, download the same model there first.

### Review speakers and export subtitles

Select one transcript line, listen and choose **Review selected line**. Enter a speaker label manually or reuse one shown on this page. Add a correction if needed. Clearing both fields restores the original display. The machine text and timestamps stay intact. **Find in transcript** includes labels and corrections. Investigation-wide search and saved search alerts still use the original machine text.

**Export transcript** downloads every saved line of that transcription, even if you are filtering or the job is incomplete. Choose TXT for notes with the file fingerprint, SRT for subtitles or VTT for web captions. Select **Machine text only** to omit labels and corrections. Exports leave the workspace and can contain private information.

### Cite a page or an image region

**Redact several PDF pages.** Enable report sharing, open the PDF viewer and expand **Find sensitive text and export redacted pages**. Search embedded text and existing OCR to locate candidate pages. Search can miss content. Draw each mask and choose **Redact selection**. Marks stay as you page through this PDF. Only marked pages are included unless you explicitly include a reviewed page without masks. Closing the viewer discards the selections.

Review the page list and boxes, then choose **Prepare redacted PDF** and download within five minutes. The copy contains newly rendered page images in original page order. Original text, attachments and metadata are omitted. Export at most 20 pages and 40 million rendered pixels per PDF, with up to 40 masks per page. Use smaller batches for large pages. Check the resulting file before sharing.

**Redact a page for export.** Open an image, PDF page, scan or browser screenshot with report sharing enabled. Drag a box or enter its pixel coordinates, then choose **Redact selection**. Repeat for each sensitive region, up to 40. Review the black boxes and select **Download redacted PNG**. Check the downloaded image before sharing. It contains only that rendered page at preview resolution, with the marked pixels replaced. It contains no hidden original text, image metadata or other pages. The original, existing citations and reports still contain their original information. Changing pages discards unsaved masks.

Open the preview on a PDF, JPEG, PNG, WebP still, TIFF, HEIC or captured browser screenshot. Choose a page, drag across the preview or enter pixel coordinates from its top left. **Select full page** includes the entire rendered page. Check the selection and choose **Cite selected region**. The saved citation retains the page, coordinates, rendering fingerprint and crop. A shared PDF includes the selected pixels and receipt. Check the report preview for sensitive details before sharing.

The reader accepts still images up to 50 megapixels and renders previews up to 2,048 pixels on the longest edge. Download the verified original for full resolution.

Choose **Recognize text locally** on an individual page to run the bundled Tesseract engine with English and Korean recognition. The reading stays in this installation. File search, investigation search and active file alerts can find the recognized text. Select a recognized line to inspect its image, adjust the box and cite the pixels. Recognition can misread names and numbers. Machine text stays separate from embedded passages and report quotes.

With the [offline page reader](running.md#offline-page-reader) installed, new readings include word positions,
confidence and possible strike-throughs and underlines. Highlighted words need checking. **Read line again**
shows a second reading from the original area. It limits the extra space around the line using nearby
text boxes. When boxes overlap, the reader keeps the selected area intact and trims the margin
on the affected sides. Check numbers against the image if a box already contains parts of another column.
**Check tables and invoice fields** offers values you can
select to see the original image area. Both checks leave the stored reading and alerts alone.
Existing readings stay available when you switch engines.

For a scanned PDF or TIFF, choose **Recognize text in the whole file**. It runs in the background, skips pages that already have text and checks up to 2,000 pages. You can leave the page, stop it and continue later. The result shows how many pages have text, how many had none and how many could not be read.

### Compare preserved files

Open **Evidence → Compare files** or choose **Compare files** from an original to start with its previous version when available. Verify the baseline and comparison order. Inspect the file fingerprints and differences between saved text pages. Spacing and layout are ignored. If a page was inserted, align the two page selectors manually. **View pages side by side** opens supported visual files. A byte difference alone cannot identify what changed.

Choose **Add changes to report**, review the proposed findings and select changes together. Each finding keeps both originals. A missing or oversized passage uses a whole-file citation. Review the sharing permission of each source before creating a PDF.

### Find where evidence was used

Open a file and expand **Records citing this original**, or select a saved citation and expand **Records citing this citation**. **Include all citations from this original** widens the view without losing the selected passage. Links open the related journal entries, entities, attributes, relationships, events, places, findings, hypotheses, tasks, leads, private flags and saved reports.

Follow a finding link to see the matching citations highlighted. A saved report opens its frozen text with a list of the findings that used the evidence and their numbered sources. Follow a number to the appendix or choose **Open source citation** to return to the exact original. Editing a live finding leaves the earlier report’s sources unchanged. A report disappears from the list, results and backlinks if any of its originals loses report permission.

## Assessing sources and recognizing repeated evidence

Open a preserved file and choose **Source reliability → Edit assessment**. Rate this capture **High**, **Medium**, or **Low**, or leave it **Unassessed**. Record the basis in **Private rationale**. If two differently worded accounts draw on the same interview, press release or other upstream source, enter the same **Common evidence origin** on both. Each capture keeps its own assessment. A finding has a separate confidence rating, rationale and optional review date.

**Repeated evidence** links to other readable originals in the same investigation and explains each match. The app checks for identical file bytes, matching complete readings, substantial common passages, versions of a capture and analyst-identified origins. It indexes up to 512 distinct substantial passages per readable capture. A changed filename, different layout or copied paragraph can still produce a match. Common wording is a reason to inspect the sources. An absence of matches leaves their independence open. **Search original files** looks in filenames, titles, publishers and readable source text and can open the first matching page.

While composing a finding, compare its selected citations. In a report preview or PDF, the source appendix shows each cited capture’s reliability and flags relationships among the included sources. Passage comparisons use the selected excerpts or the indexed reading when the entire file is cited. Select the numbered references to inspect the evidence. The assessment rationale, origin label and reviewer stay private. Existing saved PDFs retain the assessments and warnings shown when they were created.

## Save a local search and review alerts

1. In an investigation, open **Review → New saved search**. You can also run a search in **Evidence** or inside a CSV edition and choose **Save search** beside the search button.
2. Enter a name and a phrase or identifier. **Original files** checks titles, filenames, publishers, extracted text, OCR and machine transcripts, including available browser and WACZ readings. It returns one match per file version and opens the first matching text page when available. **Public records** checks the mapped label, identifier and date of each imported CSV row. Choose all datasets or one dataset and its related editions. Import subsequent editions through **Import another edition** to maintain that connection.
3. Save the search. Matching is case-insensitive and treats the search text as a literal phrase. Existing results appear under **Existing** unless you opt to put them in **New**. Subsequent versions and editions can produce new alerts even when text repeats. An import retry using the same receipt does not duplicate an alert.
4. In **Review → Alerts**, filter by saved search and status. Select a title to verify the file, inspect the highlighted match and enter a private note. Choose **Reviewed**, **Follow up** with an optional date, **Dismiss** or **Return to New**. **Save and next** opens the next match on this page. Select several rows or the current page to change their status together. Bulk changes preserve individual notes.
5. Choose **Open original** to inspect the file, page or row. For a transcript match, choose **Open at this moment** to check the audio. A new transcript can trigger an existing search even if the recording was imported earlier. The matching passage or CSV cell can also seed a new finding. A match in file metadata offers a whole-file citation. Check the wording and citation before saving the finding. Report sharing still requires separate permission for the original.

The **Review** badge and the alert link on **All investigations** count new matches and due reminders. Counts follow the local calendar day. The app only checks material saved in this investigation. It never refreshes websites or contacts a data provider to run a saved search. Alerts appear in the app. Under **Saved searches**, pause a search to stop checking new imports, then resume to catch up. **Refresh** also resumes unfinished checks. Removing a search removes its alerts and their notes, leaving the source files, saved citations and findings intact.

## Review findings and flagged evidence

Open an original and choose **Flag original**, or use **Flag citation** beside a saved passage, file or record citation. Add an optional note and date. In **Review → Review queues → Flagged evidence**, select the title to reopen the exact version and citation. **Mark complete** moves the flag to **Completed flags**, where you can reopen it.

**Findings to review** lists new, changed and due findings. Open **Review finding** to check its citations, reliability and any conflicting or repeated evidence. Finish with **Mark reviewed**, or choose **Review again on** to schedule a reminder. A finding's review date sets its initial schedule. Personal reminders and review notes stay out of reports. Changing the finding, its cited evidence or the reliability shown for a citation brings it back for review. Withdrawing source access hides dependent items and their counts.

**Possible matches** opens pairs of entity observations with matching normalized names, aliases or identifiers. Compare the cited records before deciding whether to join them or keep them separate. Reviewing one suggestion can reveal another. The remaining queues lead to unassessed originals, unresolved places and undated events. As you rate a source or supply a supported location or date, it leaves that queue.

## Capture a browser page

1. In Chrome or Edge, open **Extensions**, enable **Developer mode**, and choose **Load unpacked**. Select the installed OSINT runtime’s `browser-helper` folder. On macOS it is at `~/Library/Application Support/Kestrel Cortex OSINT/browser-helper/`. You can also download the helper ZIP from **Evidence → Browser capture → Capture a browser tab** and unpack it.
2. Visit the page and scroll to the area you want pictured. Open **Kestrel Cortex OSINT Capture** from the toolbar and capture the page. The helper records the current address, capture time, simplified page structure and, if selected, a PNG of the visible viewport. The screenshot can include anything visible there. The capture records limitations such as unloaded images or excluded frames.
3. Choose **Open in OSINT** for a one-time transfer to the local workspace, select an investigation and review the preview. Choose **Save browser capture** to preserve it. Alternatively, choose **Save capture file** in the helper and select that `.osintcapture` file under **Evidence → Browser capture** in the Mac app or browser. The workspace port defaults to 5184 and can be changed in the helper.
4. Open the capture under **Original files** to inspect the locally saved page, screenshot and capture receipt. Replay displays the saved headings, tables and text offline. Scripts, interactive behavior and remote resources are excluded. Cite a passage or the whole file using the existing finding workflow. The downloaded original contains the exact preserved packet.

### Monitor a public page

Open a saved browser capture and expand **Monitor this page**. Check the exact URL and only enable checks where you have permission. **Start monitoring** requests that page immediately, then daily or weekly while the local server and worker run. The website receives the request and can see your IP address. Checks support public IPv4 HTTPS pages with UTF-8 HTML up to 2 MiB. No credentials, explicit ports, queries, fragments, redirects, cookies or JavaScript are supported.

The first check compares response bytes with the saved browser HTML, which can differ from the rendered page. A byte change preserves a separate HTML file with report sharing off. Later changes add versions. On **Overview**, choose **Compare versions** beside a change, then **Mark reviewed** after checking the snapshots. A changed timestamp or markup can trigger an alert even when visible text stays the same. Failed checks keep the previous snapshot.

Pause before removing a monitor. Snapshots remain as evidence. Closing or trashing the investigation, withdrawing access to the source or latest snapshot, or restoring a backup pauses checks. Resume explicitly after restoring access. Saved searches remain local.

## Import and replay a WACZ web archive

1. Under **Evidence → Import WACZ**, choose a single WACZ 1.x file up to 32 MiB. Review the archived pages, enter an evidence title and choose **Import archive**. **Download original** returns the exact package you supplied. Its SHA-256 appears in the capture receipt.
2. In **Offline replay**, use **Captured page** to choose a URL and capture time in UTC. **Links in this capture** opens other archived pages. Browser Back returns to the previous capture. The viewer can also discover HTML pages in the recorded responses when the archive leaves them out of its page list. A package can list up to 200 pages. The evidence receipt records the separate import time.
3. Review **Missing resources** and **Replay limitations** alongside the page. The viewer reconstructs static text, supported styles and captured raster images. Scripts and interactive forms are inactive. Replay uses the local OSINT server and never contacts the archived website to fill a gap.
4. Use **Source text** to select and cite a passage from the displayed capture, or choose **Cite entire file**. To add a later package, open **Capture receipt → Import another archive version**. Earlier citations keep their original version and page.

A valid `.wacz` previously saved using **Save original file** can be replayed from its existing record. The dedicated archive importer also prepares a page-by-page reading for passage citations. [Webrecorder WACZ format](https://specs.webrecorder.net/wacz/1.1.1/)

### Compare two captures

Open a page in **Offline replay** and choose **Compare captures**. The page you opened is the baseline. Choose another visit to that URL in the same archive, or select another archive and capture from the investigation. The selectors show the archive version and capture time in UTC. Use **Swap captures** to reverse the comparison.

Review the before-and-after text, changes to linked addresses, and missing or changed resources. The readable text comparison ignores spacing differences. The response fingerprints also detect changes in the underlying bytes. For two different archives, expand **Archive page lists** to see which page addresses appear in only one package and open the visits recorded there.

Choose **Open baseline capture** or **Open comparison capture** to inspect the preserved page and cite a passage. Browser Back returns to the same pair. The comparison runs locally from the two verified originals.

### Add archive changes to a report

1. In **Compare captures**, choose **Add changes to report**. Check the text, resource, link or response changes you want, or use **Select all**. Expand **Review finding** to read the wording. Review the two capture times, then add the selection in one step. A report can contain up to 40 findings. When the remaining changes exceed the available space, **Select up to limit** fills the available places.
2. The report builder keeps your title and earlier selections. Each new change appears as a separate finding with a baseline citation and a comparison citation, even when both visits came from one WACZ. Choose **Add more archive changes** to return to the comparison. Changes already in the draft are marked.
3. If an archive needs sharing permission, choose **Allow report citations** beside it in the report builder. This permits citations from that original in shared reports. Choose **Preview report** to review the change with its two numbered citations. Follow either citation to the source appendix, then **Open source citation** to replay that visit.
4. Choose **Create PDF report** to save the reviewed revision. In the PDF, the baseline and comparison references link to appendix entries with the archived URL, capture time, archive version and SHA-256. The draft stays open for revisions. Choose **Start a new report** to clear the selection.

## Import a public-record CSV

In **Evidence → Public records**, start a CSV import and choose a UTF-8, comma-separated file with a header. Preview the columns and sample records, enter a dataset title and edition, and choose the column containing the record name. You can also map identifier and date columns and record the publisher and source URL. **Import dataset** preserves the original bytes, including leading zeros and quoted multiline values. Each import supports up to 8 MiB, 25,000 data records, 100 columns and 250,000 data cells.

Open the dataset to browse records or search the mapped columns. Select a cell to cite one value or choose the entire record to cite all its columns. The appendix identifies the edition, file hash and CSV record number, plus the column name and position for a cell citation. The header is record 1. A quoted line break stays within its record. Import a later edition from the original’s **Import another edition** action to keep earlier citations attached to the earlier file.

## Match entities and trace relationships

1. Open a saved citation and choose **Create entity**. Enter a name and type. Add any known aliases and, if available, an identifier and its issuing namespace. You can cite a second passage for the identifier. For a CSV, open a row and choose **Create entity from this record**, or select rows on one page and choose **Add selected records as entities**. The app cites the mapped name and identifier cells in that edition. Adding the same rows again returns their existing entities.
2. Open an entity to review **Suggested matches**. The app looks for records of the same type with matching normalized names, aliases or an identifier in the same namespace. An identifier retains its leading zeros. For example, two organizations called *Fir Example* with different registry numbers will show an identifier conflict. Compare the cited cells side by side, follow either citation to its original, record a reason and choose **Confirm match** or **Keep separate**. Use **Compare another entity** to review a pair you found yourself. **Undo decision** in the match history reverses a review.
3. From a supporting citation choose **Link a relationship**. Select the source and target entities in the direction the assertion reads, enter the relationship type, choose a confidence level and save. Each relationship needs at least one citation. You can include other passages, files or CSV cells, edit the assertion or retract it. Matching or separating the endpoints later keeps the same relationship and evidence.
4. Follow a relationship citation to its exact original version and locator. In the reader, expand **Records citing this citation** to go back to the assertions that use it. Open the original without a selected citation to see links across the whole file. Withdrawing read access to an endpoint’s source or a relationship citation hides the affected relationship.

### Record independently cited attributes

Open an entity and choose **Add attribute** under **Profile attributes**. Enter a name and value, set confidence and add an optional note. Link one to twelve original citations. If two sources disagree, use **Add another value**. The profile shows both values with their own evidence and flags the difference. Select a value to inspect, edit or retract it. Each attribute stays with its originating observation when identity matches are confirmed or undone.

## Export selected records

Use **Investigation → Export CSV** to choose entities, relationships, timeline events or places. Select up to 80 records and 80 distinct citations. Selections survive filters and paging within the same record type. **Preview CSV** shows one row per citation, including citations for linked records. Inspect the IDs, uncertainty, source locations and fingerprints. A leading apostrophe protects spreadsheet cells that look like formulas.

Every underlying original needs report sharing enabled. Review the blocked originals and choose **Recheck access** after any permission changes. **Download CSV** checks the preview, source permissions and evidence again. If a record changed, review a new preview.

## Explore a relationship graph

Open **Investigation → Graph**. Select an arrow or its label to see the asserted direction, confidence, analyst note and original citations. Open a citation to read the exact passage, CSV cell or file version. Browser Back returns to the selected relationship. You can also reach it from a relationship record with **Show in graph**.

Use **Confidence** or **Focus on an entity** to narrow the graph. An entity record’s **View entity graph** shows its connections. The graph shows up to 20 relationships per page. Use the page controls for more, or expand **Relationships on this page** for the same connections in a table. Tab to an arrow and press Enter to open its evidence. Use **Fit to view** to see the current page together.

A confirmed entity match draws the reviewed records as one node. If both ends of an assertion resolve to that node, the arrow loops back to it. The evidence panel still identifies both original records. Each assertion keeps its own arrow and citations, including parallel and reverse relationships.

Open **Analyse connections** for the ten most connected entities and all connected groups. This uses the selected confidence level across pages, up to 2,000 readable relationships. The focus filter supplies a starting entity. Choose a second entity for one shortest path and any common neighbours. Each distinct neighbour counts once. Self-loops are excluded. Paths can travel either way along an assertion. Select a step to inspect the original direction and evidence before drawing conclusions.

**Suggested communities** looks for densely linked subgroups within the readable graph. It uses local modularity improvement on distinct undirected connections. Shared neighbours and group membership suggest questions for review and do not establish affiliation.

**Relationship timeline** shows up to 200 dated events linked to those connections, ordered by start date. **Recent analyst changes** lists up to 50 creation and edit receipts for currently visible connections, including confidence changes. Follow the links to inspect the current assertion or a dated event. Analyst edit times are distinct from event dates.

## Build an investigation timeline

Open **Investigation → Timeline → New event**, or choose **Add timeline event** beside a saved citation. Give the event a title, choose a date precision and select the original evidence that supports it. You can enter a day, month, year or range, mark a known date as approximate, or leave an event undated. Confidence describes the event assertion. The capture receipt separately records when the file was collected.

For a public record, open the CSV row and choose **Create event from this record**. Review the mapped name and date before saving. A value such as `2024-02` proposes February 2024. A value such as `02/03/24` stays undated until you interpret it. Saving pins the nonempty mapped name and date cells to that edition. From a relationship record or a selected graph arrow, **Add timeline event** starts an event with that relationship and its evidence.

Select an event, or tab to it and press Enter, to see its date, confidence, notes and **Original evidence**. Follow a citation to the exact passage, CSV cell or preserved file. Browser Back returns to the event. Events appear in chronological order, with undated events at the end. Use **Edit event** to correct an entry or **Retract event** to remove it from the timeline while preserving its sources. Withdrawing access to a required original or linked relationship hides the event and its backlinks.

## Map a place and inspect its evidence

Open **Investigation → Map → New place**. You can also choose **Add place to map** from a saved citation, a place entity or a timeline event to start with its supporting evidence.

Enter a name and choose the location precision. For a **Point**, enter latitude and longitude in decimal degrees. For an **Approximate area**, enter a center and a radius in kilometres. Choose **Unresolved location** when the evidence names a place but does not establish its coordinates. It stays in the places list until you can locate it. Record your confidence and the basis for the location, select the supporting citations and save.

Select a marker or a place in the list to open **Place evidence**. Under **Original evidence**, follow a filename and locator to the preserved file, highlighted passage or cited CSV cell. The link keeps the file version and dataset edition used when the place was recorded. **File fingerprint** shows the original’s SHA-256. Browser Back returns to the selected place. If the observation links to a timeline event, its date appears beside the event link.

The map shows up to 20 places per page. Use the page controls to see more, or tab to a marker and press Enter to inspect it. **Edit place** updates the observation. **Retract place** removes it from the map and keeps its original files and citations.

### Use offline street maps and evidence overlays

The world view uses bundled [Natural Earth land outlines](https://www.naturalearthdata.com/downloads/110m-physical-vectors/110m-land/). At street scale the coarse coastlines disappear. Street detail comes from your own files. The map sends no coordinates or searches to outside services.

1. In **Offline layers**, select a local file and choose **Import region**. This preserves a copy in the investigation’s Evidence. You can also tick a previously saved map file. Up to three layers can be visible at once. **Zoom to layer** fits a region. Unticking hides it. To remove it, open the original and use Trash.
2. Search for a named street, landmark or mapped place and choose a result to zoom. Search covers active layers and the visible places on the current page. Use **All evidence** to switch between points, approximate areas, event or entity links, or hide the pins. These filters leave the list below the map unchanged.
3. Choose **Drop pin** and click a location to start a place with coordinates filled in. Check the location and attach a supporting citation before saving.

Use a GeoJSON FeatureCollection with longitude then latitude in decimal degrees. Points, lines, polygons with holes and their multi-part equivalents are supported. Use `name` for labels and `kind` for building, park, water or measurement features. Plain OpenStreetMap XML (.osm) supports named nodes and ways for streets, paths, buildings, parks and water. Relations and compressed extracts are omitted or unsupported. Keep the [OpenStreetMap attribution](https://www.openstreetmap.org/copyright) when sharing. Each file is limited to 8 MiB, 10,000 features and 100,000 geometry vertices. OSM files also have a 100,000-node limit.

### Measure distances and draw areas

Choose **Measure** and click two or more points, or **Draw area** and click at least three corners. Click a marker to use its recorded coordinates, including the centre of an approximate area. You can also pan with the arrow keys and press Enter at the crosshair. **Undo** removes the last point. **Clear** discards the drawing.

The readout estimates straight-line distances over a spherical Earth. Areas close automatically and show the perimeter. Distances exclude terrain and road routing. Name the drawing and choose **Save drawing** before leaving the map. This creates a GeoJSON original labelled as an analyst drawing. Reopen it from **Offline layers**. A drawing alone does not establish where an event occurred.

### Find nearby evidence and compare event locations

Choose **Nearby**, set a radius in kilometres and click a centre. **Draw area** lists places inside or on the boundary after the third corner. Both tools check all mapped observations in the investigation, regardless of page or marker filter. Approximate locations use their reported centres. The analysis supports up to 1,000 mapped places and stops if their evidence cannot be verified.

Choose **Sequence** to connect observations with dated timeline events. Narrow by event or place name and date range. **Fit matches** frames the results. Open a place or event below the map to inspect its evidence. Lines join observations in order of event start date. They cannot establish that someone travelled between them. Overlapping dates and ties may have no definite order.
