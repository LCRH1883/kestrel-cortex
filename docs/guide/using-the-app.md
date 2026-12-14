# Using the app

How the main workflows behave. The rules behind them are in
[../architecture/overview.md](../architecture/overview.md) §4.

## Finding your way

- **The left rail** groups the screens: Case (claims, chronology, analysis) · Sources (evidence, correspondence,
  chats, inbox) · Law (arguments & law, legislation) · Output (notes, binders) · Follow-up (tasks, AI & review).
  Search is the box in the header (⌘K); pressing Enter opens the full search screen.
- Use **Import** for files and mail. Open **Chats** to review a chat before filing it.
- **Right panels** scroll below their tabs or title. Select a section heading to collapse or reopen it.
  Drag the divider to resize the panel. Labels move above values when space is tight. On a phone, an open
  panel can take the full work area. Use **Hide right panel** or press `]` outside a text field to return.
- **Screens open on something.** Notes, incidents, the proof and relationship maps, correspondence, legislation and
  arguments & law reopen what you last used there (or the first or newest item), once per visit; clearing the
  selection leaves it cleared.
- **Right-click** a row, list item, message, map node or timeline item for its actions: open (also in a new tab),
  the screen's own actions (edit, archive, link, retry …), copy label, text or link, and delete last. The same menu
  opens with the context-menu key or Shift+F10 on the focused item, and from the **⋯** button that appears on hover
  (always shown on touch screens). Text boxes keep the browser's own menu for copy and paste.
- **Analysis** tabs share one **Compare** control and one **Coverage incomplete** warning, to the right of the tabs.
  Comparing other cases applies to the views that can show them; the others keep the choice for later.

### Linked records

Hover over the chain icon beside a record or tap it to open **Linked records**. With the keyboard,
focus the icon, then press Tab to enter the card. Escape returns to the icon. Choose a name or title
to open that record. Use Back to return. A reference beside the title helps distinguish similar records.

- The card groups direct connections by section. For example, a person's card can lead to their claims,
  correspondence, timeline entries and chats. A chat message shows the passages and copies that include it.
  Use the icon in the chat header for the whole conversation.
- **Manage links** lets you choose a type, search by name or reference, and select **Link**. Both records
  show the connection in this case. Linking a document to a claim this way creates a shortcut. Use the
  evidence workflow to cite a specific passage or explain how it supports the claim.
- Under **Manual links**, choose **Unlink** and confirm to remove the shortcut from both records.
  Automatic links come from their source records. For example, a cited passage stays linked until its
  citation is removed. Removing a shortcut leaves evidence, citations and frozen editions intact.
- Links involving private imports stay on the import owner's device. They do not add messages to evidence.
  The picker only offers your own active notes and drafts. Links to records you cannot access are hidden.
  **Other cases** shows existing connections. Manage case relationships on the case screen.

### Finding evidence by spelling or meaning

- **Similar spelling** finds likely OCR typos in source passages and variations of recorded names or aliases.
  Hits show the spelling in the original. Quoted terms, amounts, and exact references still use ordinary search.
- **Meaning** finds related wording, including across English and Korean. In the search sidebar choose
  **Index permitted passages** first. Only the current case's permitted readings go to the on-machine model.
  **Combined** ranks keyword and meaning results together, with exact references first.
- The sidebar counts eligible text windows, not documents, up to the local pilot limit. You can stop indexing
  between batches. A new reading can make coverage partial until you run it again. If the local model is
  unavailable, search falls back to ordinary results. None of these modes adds evidence, changes a reading,
  or makes a finding about a case.

See [optional search setup](../operations/running.md#enable-optional-evidence-search) for development use.

## Starting and running a case

- **Start case** (the **+** in the header) needs only a name for the case. Court details, parties and the file
  number can come later. The case's web address is made from the name; if you change it, old links still work.
- **The Case page** (header button, or the rail) holds everything about the case:
  - **All cases** (at the top, above the case's own sections): every case with its file number, registry, status,
    parties and claims. Choose one to open it, or **Start case** to begin a new one.
  - **Deleting a case** (right-click it in All cases, or **Delete case…** at the foot of Court details, one
    confirm with an optional reason) moves it to **Deleted cases**, under All cases. There it is hidden
    everywhere (case list, header, links from other cases) until you **Restore** it. Its code and court file
    number stay taken while it is there.
    - **Erase…** removes the case for good after you type its name. The dialog says what goes first, including
      filed pleadings and frozen binder editions; erasing is allowed with them. A backup of everything is made
      just before (Settings › Backups); if it can't be made, nothing is erased.
    - Evidence the case shares with another case stays in that case. The activity log keeps a record of the erase.
    - When no case is left, the start screen still lists Deleted cases.

    API: `POST /api/proceedings/<code>/move-to-trash` (`reason`); `GET /api/case-trash`; `POST
    /api/case-trash/<code>/restore`; `GET` (preview) and `POST` (`confirm`: the case name) `/api/case-trash/<code>/erase`.
  - **Overview:** the case so far (evidence, pleadings in the case and how many are ours), a suggested next
    step, and the two ways to start (Add evidence, or Add a pleading). A pleading added before the parties
    points you to its **Suggestions** first; a response to a claim served on us comes before a claim of our own.
  - **Parties:** listed by role in title order. Each party's panel shows its details, contact details and
    addresses, linked people (with **Make a party**), lawyers, and what refers to it. **Move up / Move down**
    changes the order in the title. Removing a party that something refers to marks it **Removed**; it is
    never deleted.
  - **Groups:** the role groups (Plaintiffs, Defendants…) and your own groups.
  - **Relief sought:** each remedy as `R1`, `R2`…, either general or linked to claims.
  - **Lawyers** and **Other people:** who acts for whom, and since when.
  - **Witnesses** are recorded under **Other people** (role Witness, with their side), not as parties: Parties
    lists only the parties to the claim. A witness recorded as a party in an earlier version was copied there
    once, on upgrade, and is listed only there.
  - **Court details**, **Case notes** (free notes about the case, also shown on the Overview) and **Linked
    cases**.
- **Choosing parties:** choose **All plaintiffs**, **All defendants**, a custom group, or particular parties
  when selecting who filed a document, addressing correspondence, or choosing a side of a claim, relief item,
  or application. The Case documents and both chronology views can filter by any selected party or group.
  You can edit a document's filers from its details. A whole group follows changes to its membership.
  In fields that store named people, such as service recipients and the parties a lawyer acts for, choosing
  a whole side selects the current members individually, so you can remove individual names.
- **Our pleading:** **Draft pleading** on the Overview builds a Word draft of a Notice of Civil Claim from the
  case, with a checklist of what is still missing; each item opens the place to fix it. **Rebuild from the case** adds a new revision.
  **Record filing** adds the stamped copy and fills in the court file number.
- **A pleading served on us:** add it under **Add a pleading**, choosing **Who filed it**. **Suggestions** then
  offers the court details, parties, sides, address for service and the lawyer who signed it (with the firm
  from the address for service) that it found. Nothing is saved until you click each one; **Add lawyer** records
  the lawyer acting for the filing party. **Start response** makes a Response to Civil Claim draft. **Answer the claim** records each
  paragraph as Admitted, Denied or Outside knowledge, and each item of relief as Consents, Opposes or No
  position. The draft is rebuilt from your answers.
- **Linked cases** (Case page → Linked cases) are separate cases that can share evidence. Use an item in a
  linked case with **Also use in** (right-click an evidence row, or tick several rows and use **Also use in** in
  the toolbar) or **Use it there**. For several items, check the destination and review the whole list,
  including any items outside the current filters, before allowing access. The **Linked cases** tab of an item shows, read-only, how the other case
  uses it, and marks **Differs** where it is used the opposite way or a passage is dated differently. **Read
  there** opens the other case's passage in a read-only reader: nothing can be linked, commented on or cited
  from it. Unlinking ends that view; evidence already used stays.
- **Revoking use of an item in a case:** in the item's **Details**, under **Sources and permissions → Permitted in**, choose
  **Revoke use in this case…**, give a reason and confirm. The item leaves this case's evidence lists, searches and
  AI tools (unless another permission still covers it), and exhibit copies made from it in this case warn that a
  source was taken out of the case. Nothing is deleted: frozen binder editions, court exhibits, exhibit copies and
  filed court documents that already used it stay as they are, and you are told which. Each permission shows its
  latest change and reason. To use it again, assign the copy to the case from the Evidence Inbox; that is logged
  as "approved again" with your reason.

- **Evidence, court documents and correspondence are kept apart.** An item's kind is fixed when it is imported and
  never changes. Using one as another kind always makes a separate copy and leaves the original where it is:
  - **File as court document…** (right-click an evidence row) opens **Add document** with the item chosen. The
    court document gets its own CD- copy; the evidence stays in the evidence list with its number.
  - **Convert to evidence…** on a letter, an email or a court document makes an EV- copy.
  - A copy reuses the text already read from the file, so it is searchable straight away.
- **Moving an item to another case or the Inbox** (right-click → **Move to**): **Another case…** and **Inbox…**
  take a reason. The item leaves this case, with each permission here revoked and logged as with **Revoke use in
  this case**. **Another case** approves it there first; **Inbox** leaves it to be sorted again. Records here that
  already used it keep it, and you are told which.
- Files uploaded in **Add document**, **Add version** or a letter's upload go straight to their own kind, never to
  the evidence list.

- **Replacing a file** (right-click → **Replace file…**): the chosen file becomes the item's new current
  version. Earlier versions are kept. Choosing the same bytes as any version already available in this case
  leaves the current version and source records unchanged, even if the file has a different name.
  Once the new file's text has been read, each passage you used (with a
  note, tag, comment or evidence link) is looked for in it. Where the same text is found, the passage and what
  hangs off it move to the new version. Where it isn't (or the passage is a picture area), it stays on the
  earlier version, and the item's details list it under **Passages** so you can check it. An evidence link
  moves only in a case that may use the new file.
  A file on the court record (a filed court document, its stamped copy) can't be replaced: add a corrected
  version of the court document instead.
- **Deleting an item** (right-click → **Delete…**, one confirm) moves it to the **Trash** at the foot of the
  left panel. This hides it in every case, along with its passages and evidence links, until you **Restore** it.
  To move the item out of just this case, choose **Move to** instead.
  - **Erase…** removes it for good after you type its label. That includes its versions, copies, extracted text,
    cited passages and its stored file (unless another item has the same bytes). The dialog lists what goes first.
  - Notes, arguments, letters and court documents that referred to it stay, without the link.
  - Backups made earlier still contain it.
  - If a filed court document, a frozen binder edition or an exhibit uses it, the Trash says so.

  API: `POST /api/proceedings/<code>/evidence/<label>/trash`; `GET …/trash`; `POST
  …/trash/<label>/restore`; `GET` (preview) and `POST` (`confirm`: the label) `…/trash/<label>/erase`;
  `attach_to` on `POST /api/imports` adds a version.

  API: `POST /api/proceedings/<code>/evidence/<label>/move` (`to`: a case code or `inbox`, `reason`). `PATCH
  /api/proceedings/<code>/evidence/<label>/placement` never changes an item's kind (400). `GET
  /api/proceedings/<code>/evidence` lists evidence only; `?area=all` lists every kind (file pickers).

## Archive a webpage as evidence

1. Sign in to the server app in your browser. Open **Import → Files and documents → Archive a webpage**.
   Drag **Archive to evidence** to the bookmarks bar, or copy the bookmark address into a new bookmark.
   The bookmark points to this installation. Recreate it if the server address changes.
2. On an HTTP or HTTPS page, expand the sections you need and wait for them to load. Click the bookmark
   and leave the source tab open. The snapshot passes between tabs. The server never visits the site.
3. Check the source address, browser time (UTC) and title. **Inspect HTML before import** shows the actual
   markup as text. Private links, hidden text and personal information can be present. Close the drawer to
   discard the capture. Editing the intake fields does not redact the HTML or its embedded source details.
4. Choose the case or leave **Inbox — decide later**, check how you obtained the page and click **Import 1 file**.
   Open the resulting label to check the reading. The vault keeps the submitted HTML read-only with its SHA-256
   hash. The app uses its sanitized HTML reading for preview and search.

The bookmark copies the loaded document and some readable images. It removes scripts and common form controls.
External styles, frames, media and unloaded content may be missing. The source page can change the capture,
and the browser clock supplies its time. The hash identifies the saved bytes. It cannot verify the site's
authorship or publication time.

If the site blocks the bookmark, the tabs cannot communicate, or you need more styling and images, use
[SingleFile](https://github.com/gildas-lormeau/SingleFile) to save an uncompressed HTML file. Drop it into
**Import** on desktop or the server app and enter the source and capture details manually. For a visual
record, also consider saving a screenshot. The separate **Send to Cortex Case** bookmark for legal research
continues to send only the address, title and selected text.

## Importing files

Choose **Add files** in Evidence or **Import → Files and documents** in the header. Both open the same form
for PDF, Word, Excel (.xlsx), CSV, HTML, Markdown, images and saved email.
**File as** chooses **Correspondence** (letters and other correspondence, COR-) or **Evidence** (EV-). It starts on
Correspondence on a correspondence screen or when every file is an email. Emails (.eml, .msg, .mbox) are always
correspondence. Under **Use in proceeding**, choose either:
- **a proceeding**, which approves use of the copy there; or
- **Inbox — decide later**, which leaves it in the Evidence Inbox, visible in no proceeding until you assign it
  from **Inbox**.

If the same bytes are already available as evidence in this case, even under another file name, the import
pauses for that file. Open the existing label, **Remove** the file from this batch, or choose **Import separately**
to record another item with its own source and permissions. A bulk retry skips saved files and unresolved matches.
Each file keeps its request ID across retries. For API imports, send `check_duplicate=true` to get a 409
`duplicate_evidence` response with matching labels before saving a separate item. This check applies to new case
evidence only. Inbox files and replacements keep their existing workflow.

API: `POST /api/imports`, multipart with `file`, `request_id`, `proceeding` (a code, or `inbox` or blank for
the Inbox) and `placed_in` (`correspondence`, or blank for evidence). The answer's `area` says where it was filed.

**Dragging files in** sends them to the screen you are on; the overlay says where they will go:
- **Court documents:** opens **Add document** with the file chosen, or adds it to an open **Add version** form.
- **Mail** and **Correspondence:** opens **Import into Correspondence**. Emails and any other file (a PDF letter, a
  scan) become correspondence in this case, or in the Correspondence inbox when no case is open.
- **Chats** opens a private review for a dropped chat file.
- **Notes:** each Word (.docx) file becomes a note.
- Anywhere else: the evidence import above.

### Reviewing statement transactions

1. Import a PDF, CSV or macro-free Excel workbook into **Evidence**. Tick up to 100 statements in one
   proceeding and choose **Analyze selected**. The background worker reads each selected version locally.
   Open **Analysis → Documents** to return to recent runs on this machine.
2. The list shows possible transactions from tables with a recognized date column and a debit, credit or
   amount column. Check the list against the statement. A missing row may mean the layout or heading was
   not recognized. Check scanned numbers carefully. A blank result does not establish that no activity occurred.
3. Use **Adjust layout** to inspect a sample of the first and last rows, including headings, wrapped
   lines and possible footers. Choose a header row and date order. To override automatic mapping, enter
   column numbers starting at 1 for a date and either a single amount or separate debit and credit columns.
   Specify any other columns you want to use. A PDF crop uses left, top, right and bottom percentages of the
   displayed page. Enter dividers from left to right as percentages of the full page width. The same layout
   applies to every page. Check other pages before accepting rows. PDF samples show page breaks and mark
   rows that may cross a divider. Text labelled **Outside table** is for comparison only. A possible
   continuation stays separate from the preceding entry. Check the original page for omitted rows or
   shortened text before deciding.
4. Choose **Analyze with layout** to start a separate run for that document. Give the layout a name to reuse
   it in the same case for the same file type. Named layouts omit statement balances, periods and account
   references. Use **Older runs** to find earlier runs and decisions while their sources are permitted.
5. Select a row to inspect its source cells. On desktop use the up and down arrows between rows. Choose the
   amount cell and verify the transaction date, positive amount, three-letter currency code and debit or credit
   direction. A dollar sign alone does not identify a currency. Check the description, posting date, account
   reference and running balance when available. Check corrections, signed amounts, potential subtotals
   and formula results against the original. A warning identifies rows containing hidden Excel cells.
   Verify those rows before confirming. When one of the debit and credit cells contains a literal zero
   and the other contains a nonzero amount, the proposal uses the nonzero cell. Both cells stay visible.
   **Needs more sources** flags a row locally for later review.
6. Choose **Accept transaction** or **Reject row**. Decisions are final. Open **Original proposal** to
   compare it with the decision. The review shows the time and the username recorded when it was made.
   Older decisions may say **Reviewer unavailable**. Follow an accepted amount to its cited page or cell.
   After a new reading, analyze again. Identical source rows keep their decisions and earlier citations.
   If a new layout interprets a reviewed row differently, a warning shows the earlier and new proposals
   side by side. Check changed source rows for duplicates. Earlier readings open in read-only mode.
7. Each completed document shows how many proposed transactions you have accepted or rejected.
   Choose **Awaiting review** to see all undecided rows, including those marked **Needs more sources**.
   Select a document to narrow the list. **Cancel** stops outstanding work. A waiting item resumes after
   its reading finishes or the worker finds its drive online again. Reconnect a missing drive first.
   **Retry** restarts only eligible failed items and keeps completed results. For a locked PDF, obtain
   an authorized, readable copy and import it separately. If a source changes or access is withdrawn,
   start a fresh run with the remaining permitted documents.
8. Open **Accepted transactions** to see the case's decisions even after you rerun analysis or sync from
   another device. Filter by source version, date range, exact account or amount, or a person whose
   reviewed name occurs within the cited row. Credits and debits are grouped
   by currency across all matching pages. Select a source link to check the original page or spreadsheet
   cell, including the physical line numbers for a CSV record.
9. Choose **Private CSV** and check the selection before choosing **Download CSV**. The download includes
   all matching accepted rows, their quoted amounts, review flags and source hashes. The flags identify rows
   containing cells hidden in the original workbook. Reviewer names stay out of the CSV. The file may
   contain privileged material. Keep it private. If access or the list changes, refresh and review the
   selection again. Exports are limited to 20,000 rows and 16 MiB. Import account references as text to
   keep leading zeros. The CSV prefixes formula-like text with an apostrophe. The original evidence
   stays unchanged.

If the app cannot write the activity log, it stops the review or download. Retry after logging is available.

### Reconcile invoices and review discrepancies

- In **Accepted transactions → Reconcile invoices**, add a reviewed invoice from a Reader passage link.
  Check the cited wording, date, reference, currency, and amount before saving. Select transactions
  from the ledger or review the bounded suggestions. An equal amount is a lead, not a duplicate decision.
- Choose each transaction, enter its allocation amount, then select **Preview amounts**. Check the
  cited sources and the before-and-after invoice and transaction balances before confirming. If a
  balance changes or the preview expires, preview again. You can confirm multiple payments for one
  invoice, or split a payment across invoices without exceeding the accepted amount. For a refund,
  select an opposite-direction transaction and the original allocation it reverses. Undo retains
  both entries in the history. An unallocated amount is not evidence of non-payment.
  Invoice and allocation review records stay on this installation; they are not synced.
- In Reader, choose **Compare versions**, then select another PDF or Word version. **Find similar
  versions** lists byte-identical originals separately from sampled text matches. Differences open
  the exact stored reading; PDF links highlight lines where word positions exist. Word links show
  the cited passage and open the fixed page when one was recorded. A partial comparison does not
  establish that unmatched passages are absent from the full document.
- **Referenced material** checks the names of attachments, reports, photos, or earlier messages in
  a cited passage. It shows the current scope and import period. Once a chat's media is listed,
  confirmed attachments can link to the cited message and reading even if the file has not been
  added as separate evidence. Check text leads and named matches before drawing conclusions. If
  unresolved, create a linked search task. Use **Recheck after import** after importing or listing
  chat media to refresh the review without changing the original evidence.
- The suggestion rules can flag opposite first-person invoice receipt wording for the same attributed
  person, event, recorded date, and invoice reference. The rule checks the full source paragraph or
  message and skips clipped statements and marked quote blocks. Accepting a suggestion creates a
  task with both source links, not a finding of contradiction. **Reviewed source links** on the analysis
  timeline connects accounts to cited transactions, reviewed mentions, comparison tasks, and relevant
  common-origin leads or groups. The original and the forward remain separate sources and accounts.
  A proposed group records a lead only; it does not change how sources are counted.

For a single account, enter the opening and closing balances, currency and account convention under
**Adjust layout**. The residual is the stated closing balance less the closing balance calculated from
accepted rows. Rejections are excluded. Check unreviewed rows, other currencies and missing entries
before relying on a zero difference. A matching total alone cannot establish completeness.

To check coverage, enter both period dates and the same account reference and currency on each statement.
The app shows gaps between declared periods in your completed, permitted runs in this case. Days without
transactions do not establish a missing statement. The app never creates entries to fill a gap.

In the spreadsheet reader, select a cell in **Grid** to cite it or use **Reading text** to select a passage.
Search opens the matching cell when the result has a precise address. Spreadsheet citations show the
worksheet and cell, such as **Transactions!D2**. A quoted CSV record can span several physical lines.

The reader starts with visible Excel cells. **Workbook settings** lists counts for hidden rows, columns,
sheets and Excel's separate **Very Hidden** sheets. Select each group you need. A hidden row on a hidden
sheet requires both selections. Choose **Review selection**, confirm the effect on other cases, then
choose **Start new reading**. The review shows counts without revealing cell values. The app records
the choice for this reading and labels the included cells **Hidden in workbook**.

Older readings may combine hidden and Very Hidden sheets in one count. In that case, review and
confirm **Use visible cells only** first. When the reader finishes, reopen **Workbook settings**
to see the separate counts, including hidden rows and columns on sheets that were skipped.

The new reading applies to every case with access to this version. Included text can appear in search,
analysis, sync and permitted exports. To return to visible cells, clear all selections and repeat the
review. This replaces the current reading even if the grid becomes empty. Earlier citations still open
their original readings. Copies already exported remain unchanged.

The reader labels workbooks that use Excel's 1904 date system. A merged range shows only the value
in its top left cell. Formulas are shown without recalculation. Check missing, unverified or erroneous
stored results against the source. The reader keeps those notes separate from the cited cell text.
The original workbook remains unchanged.

The first reader supports CSV files up to 8 MiB and XLSX packages up to 32 MiB compressed and expanded.
Limits include 32 sheets, 20,000 rows, 256 columns, 200,000 cells and 4 million visible characters.
Encrypted files, macros, external workbook relationships and embedded files are unsupported.
In a CSV reader, open **CSV settings** to check the encoding, delimiter and quoting. Use single or double
quotes when fields wrap onto a second line or contain a delimiter. Choose **No quoting** when the quotes
are literal text. **Preview** shows up to ten nonempty records with their record numbers and physical lines.
Blank records still count towards the record number. Highlighted dates could be read in either order. The
reader preserves the text. Choose the date order under **Adjust layout** when reviewing transactions.
**Apply settings** records the encoding, delimiter, quoting choice and new reading number in the activity
log, then queues a reading of the original bytes. If you change an option, preview it again.
The most recent usable grid stays available if the new attempt fails. Preview again if the source changes
or the preview expires after 15 minutes.

### Reviewing names and dates in documents

1. In **Evidence**, tick up to 100 PDF, Word, HTML, Markdown or email documents and choose **Find names and
   dates**. The worker scans each pinned reading locally against the names and aliases already approved in this
   case and checks for date patterns. It never uses AI, never merges people and never changes case records until
   you decide. It does not identify unknown people or establish who sent or received an email. Open
   **Analysis → Documents → Names and dates** to return to recent scans, or choose **Older scans** to see more.
2. Groups on the left separate single-person matches, shared names, ruled-out matches, unambiguous dates,
   ambiguous dates and any blocks that could not be scanned. URLs use opaque group and row IDs so written names
   never appear in browser history.
3. Select a match to inspect its highlighted passage and open the source document. For a name, choose **This is
   [Person]**, **None of these people**, **Not a person's name**, or **Create new person** (which adds the
   written name to this case without merging anyone). Optionally expand **Rule out this name in this case** to
   stop matching that spelling to selected people in future scans; use **Allow again** on ruled-out people to
   withdraw a rule-out.
4. For a single-person group with pending rows, you can select shown rows and record **This is [Person]** or
   **None of these** in one step. Bulk **None of these** does not add a name rule-out. Shared names are always
   decided one by one.
5. For a date, choose one of the offered readings, **Keep wording, decide later** (which preserves the literal
   text so you can choose a reading later from **Decide later**), or **Not a date**. Use **Next to review** to
   jump to the next undecided item across pages and groups. If a document is selected, the button stays
   within that document. Choose **All documents** to continue with the rest of the scan.
6. Decisions are final and cite the exact text through an anchor. If a newer reading exists, start a new scan.
   Carried links whose person is no longer offered return under **Changed** for a fresh decision.

For a completed scan, **Preview other candidates** checks one source block at a time for common email addresses,
labelled phone or fax numbers, labelled invoice references, single-line addresses labelled `Address:` or `주소:`,
and simple amounts on lines labelled `Amount:` or `금액:`. It does not join address lines, validate addresses,
or infer an amount's currency or transaction meaning. Unsupported or mixed-format amount lines are skipped.
Use **Next block** to inspect the rest of the
document. These matches are unverified, may be incomplete, and are not saved as case records or decisions.

For email, the preview lists reported senders and recipients separately on the first block. It matches stored
From, Sender, To, Cc and Bcc addresses only when an address is verified for exactly one person in the case.
Display names, Reply-To and text in the body are not used to assign roles. A match does not authenticate the
message, verify delivery or change anyone's case role.

### Reviewing document facts with local AI

In a [configured local pilot](../operations/running.md#qualify-local-document-fact-extraction),
open **Analysis → Suggestions → Find document facts**. Select a document and start the scan.
If there is more text after a batch, choose **Scan next windows**. Review the original passage,
field wording and attribution before accepting or rejecting a proposal. Use **Edit then accept**
to write a proposition in your own words. A promise and its deadline are separate proposals;
neither means the promised act happened. Message timestamps are shown separately from dates in the text.

For a reported occurrence, **Review as chronology** can propose an event or a date assertion on an
existing event. That proposal still needs explicit acceptance. The case timeline's **Table** view
shows pending fact proposals alongside recorded events, with same-date entries flagged for possible
duplicates. Dates without an unambiguous year and calendar reading are not placed on the timeline.

### Numbers: evidence, court documents, correspondence

Court documents and correspondence are not evidence. Each kind has its own numbers:
- **EV-0001**: evidence.
- **CD-0001**: a court document (one number for the document; its versions show as CD-0001 v2).
- **COR-0001**: correspondence (emails, their attachments, letters).

**Mark as evidence** (right-click, or the button in the details) copies a court document, an email, an
attachment or a letter into Evidence as a new EV- item that says "Evidence copy of CD-0003 v2". The original
stays where it is. The two are separate files from then on (the bytes are stored once). Marking the same version
again finds the copy already made.

A pre-0.9.5 file explicitly placed in Court Documents or Correspondence can get its CD- or COR- number when
the app is updated. Letters wrongly filed as evidence by an older version are refiled as correspondence with
`manage.py refile_as_correspondence <labels> --apply` (dry run without `--apply`). Its old EV- number still finds it (search, links, the address bar). A file already used as
evidence (passages marked on it, an exhibit, a frozen binder) keeps its EV- number, and the court document gets a
CD- copy instead.

**Settings → Numbering** sets the prefix of each kind (for example `EV-`, `CD-`, `COR-`), for the whole app.
Prefixes must differ. A new prefix applies to new numbers only.

API: `GET`/`PATCH /api/settings/numbering` (`{prefixes: {"": "EV-", "court_documents": "CD-", "correspondence":
"COR-"}}`); `POST /api/proceedings/<code>/evidence/<label>/mark-as-evidence` (`version`, optional; answers 400 for
an item that is already evidence).

### Court documents: names, versions, drafts and files

**One row per document**, named after its newest version (an amended notice of civil claim reads "Amended Notice
of Civil Claim"; the earlier name is kept as another name). The arrow at the start of a row opens its thread,
newest first, like an email chain: the earlier versions, each with its drafts and its other files.

Select a register row to open the right panel, even if you hid it while viewing that same document.
In **Details**, the current version and source file appear first. Open **Filing details** to check the
classification, branch and filers. **Versions, drafts and files** groups amendments, drafts and comparisons.
Use **⋯** beside a version, draft or file for its own actions. **Procedural events** groups filing and service
records with **Record event / service**. **Delete document…** is separate at the bottom.
You can also right-click a register row or a line in its thread.

- **Add amended version…** titles the new version "Amended …" ("Further Amended …" when it is already amended) and
  renames the document to it. Type over the title if the amendment has another one. The file can be an upload, an
  existing file or one of the document's drafts. **Add a corrected version** fixes a filed version: the filed one
  stays on the record as it was.
- **Rename…** changes the document's name (and its newest version's title), sets a short name (e.g. "NOCC") and
  lists other names. Search finds it by any of them, and by its CD- number or an old EV- number.
- **Drafts** are working files kept with the document, beside the version they lead to, and never filed. **Add
  draft** keeps one; **Replace file…** saves a new copy and keeps the earlier ones; **Make it a version…** turns it
  into the next version.
- Each version can hold **more files**: Word source, blackline, filed or stamped copy, exhibits (**Add a file to
  this version…**). Each has **Open**, **Replace…** and **Delete…**.
- A version also has **Record service…**, **Make current**, **Edit details…** (kind, date, status, title,
  summary, where it was received, its file) and **Move to another document…** (the moved version becomes that
  document's newest version; moving a document's only version merges the two documents).
- **Make it a version of another document…** on a document with one version merges it into the other one.
- **Delete…** (document, version, draft or file) is one confirm. The files go to the **Trash**, where you can
  restore them. Deleting a document's only version deletes the document.
- Each procedural event has **Edit…** (its date, version, who was served, how and when) and **Delete**.

API (under `/api/proceedings/<code>/documents/<id>`): `DELETE` (the document); `PATCH …/names`; `POST …/drafts`,
`PATCH`/`DELETE …/drafts/<did>`, `POST …/drafts/<did>/make-version`; `POST …/versions/<vid>/files`, `DELETE
…/versions/<vid>/files/<fid>`; `GET`/`POST …/versions/<vid>/remove` (answers `deleted_document`); `POST
…/versions/<vid>/move` (`family_id`); `PATCH …/versions/<vid>`; `PATCH`/`DELETE …/events/<eid>`. On `POST
…/versions`, `display_label` is the version's title. Replacing the file of an item on the court record
(`attach_to` on `POST /api/imports`) answers 409.

### Correspondence

For a letter written here, use **Versions** to open or download an earlier copy.
A version without an attachment uses the text saved at the time. Addresses and
other letter details come from the current entry. Historical copies open read-only.
Use the main **Open in Word / default app** action to edit the current text.

Everything imported through Correspondence (emails, mailbox exports, their attachments, PDF or scanned letters)
and mail synced from selected Outlook folders is correspondence, with COR numbers. It is never evidence until you
convert it, which makes a separate EV copy. A letter opens with its preview and **Open**, **Download**, **Send to**
and **Remove from case**. Text and chat exports retain their evidence records and can be opened in the Chats reader.

- The first button in the left rail opens **Correspondence inbox**: mail and letters not yet sorted to a case.
  Choose **Unsorted** (in no case yet), **Sorted** (in at least one case) or **All**, then **All**, **Received**
  or **Sent**, and optionally an Outlook folder. Mail you sent shows **Sent ·** before the sender. Attachments are listed inside their email, not as separate rows. **Case correspondence**, directly below
  it, shows the active case's correspondence.
- Open **Correspondence inbox → Mail accounts → Add account**. For Outlook, enter a display name and the shared
  mailbox address, or leave the mailbox address blank for your own account. Choose **Connect Outlook** and approve
  access at Microsoft. Cortex Case opens **Selected folders** for a new connection when approval completes.
  Advanced settings hold the Entra registration and application credentials. Save the exact folders to collect.
  A parent folder selection applies to that folder alone. A connection with an empty selection imports zero messages.
- Under **Sent mail**, tick each selected folder that holds mail you sent (usually **Sent Items**). A selected folder
  named Sent or Sent Items is ticked for you; you can untick it. Mail synced from a ticked folder is recorded as
  **sent by you** on the day it was sent, whatever address it was sent from. Ticking or unticking a folder also
  updates the mail already imported from it.
- Use **Preview messages** to search a selected folder by subject, sender or message body. Choose **Next results**
  for more matches. Import selected messages or use **Sync selected folders** to collect Outlook mail in the
  background. The sync shows progress and messages appear in the Correspondence inbox as they arrive.
  Use **Since** on the first sync to choose a starting date. An empty date on subsequent runs continues with the
  saved cutoff. Automatic sync is available for signed-in Microsoft connections.
- In **Correspondence inbox**, click an email to read it in plain text or formatted view, preview supported
  attachments or download the original files. Click a letter (PDF or scan) to see its preview with **Open** and
  **Download**. Choose **Reader right** for a compact message list beside the reader, or **Reader above** for the
  reader over a full-width message table. The inbox remembers the layout in this browser. On a narrow window,
  the compact list moves below the reader.
- If an email has an unnamed CSV or Excel attachment, the importer uses the attachment's file type to
  suggest a name. The app checks the contents before opening the spreadsheet. The original email
  stays unchanged.
- Use **Move to case** in the **Message details** sidebar or in a row's menu. Tick several items to move them
  together. An email's attachments always go with it. Messages stay in their Outlook folders.
- **Remove from case** (on the row menu, in the inbox's **Message details** sidebar, or on a letter or message in Case
  correspondence) takes the item and its attachments out of that case. When no other case has it, it returns to
  **Unsorted**.
- Messages open with the newest **Sent** date at the top. Use **Sort** beside the compact list or click a column
  header in the full-width table. **Search messages** matches senders, subjects, dates, statuses, case codes and
  flags. Drag a table header's right edge to change its width. Double-click the edge to restore the default width.
- **Send to** (a button on an email, a letter and each attachment, and **Send to ▸** on their right-click menus)
  takes correspondence into the rest of the case. The original always stays in Correspondence:
  - **Court documents…** opens **Add document** in Case documents with the file chosen and the email as its source
    (its deemed receipt date fills in as **Received**; for mail you sent, the day you sent it fills in as
    **Served**). The court document is a separate CD copy.
  - **Calendar date…** adds a court date or deadline (type, title, date, time or all day, courthouse). It links
    back to the email or letter it came from, shown as **From MSG-…** in the court calendar, and syncs like any
    other court date.
  - **Task…** makes a follow-up task linked to the item.
  - **Binder…** (an email with a fixed PDF) places it in a binder.
  - **Evidence (a copy)…** makes a case-scoped EV copy; **Evidence, with attachments…** also copies the email's
    visible attachments. The resulting EV label links to Evidence.
- Case correspondence shows mail you sent as **To …** with **sent** beside it. The **Sent / received** filter
  shows only one or the other.
- Case correspondence also lists **Letters written here**, the letters drafted in Cortex Case. Use **New letter** to
  draft one and **Templates** to manage letter templates. Old `/c/<case>/letters` links open this screen. **Track**
  on an email records its From/To parties, classification and deemed receipt date.

A court date takes an optional `source_label` (`POST /api/proceedings/<code>/court-dates`); it must be an item the
case can see.

The mail import endpoint (`POST /api/imports/mail-files`) always files as correspondence; `in_evidence=true` (or
the older `destination=evidence`) also makes evidence copies in the chosen case.
To copy a mailbox entry, send `PATCH /api/proceedings/<code>/correspondence/<label>/evidence-status` with
`in_evidence: true` and optional `include_attachments: true`.
`GET /api/inbox?correspondence=1` lists emails and letters (never their attachments) with `sort_counts`; add
`no_case=1` for Unsorted or `sorted=1` for Sorted, and `direction=sent` or `direction=received` (also on
`GET /api/proceedings/<code>/correspondence`). A mail account's `sent_folders` must be among its `allowed_folders`;
the folder list (`GET /api/correspondence/accounts/<id>/folders`) marks each folder `sent` and `looks_sent`. A
message's detail gives `sent_date`, the day it was sent in the receipt settings' time zone. Assigning correspondence (`POST /api/inbox/bulk`, action `assign`)
and `POST /api/proceedings/<code>/evidence/<label>/move` carry the email's attachments with it.
`GET /api/correspondence/inbox-messages/<id>/file` serves a letter inline (`?download=1` to download).

### Running OCR

Scanned pages are OCR'd automatically. If a PDF's text still can't be selected or searched, or reads garbled, use
**Run OCR** in the PDF toolbar of any preview (or in the evidence details). Every page is read again with OCR as a
new processing run; the original file is never changed, and earlier passages keep pointing at the text they were
made from. Images get the same button. The page list then shows **OCR text** for those pages.

API: `POST /api/proceedings/<code>/evidence/<label>/versions/<n>/ocr` (PDFs and images; 409 while processing).

For a PDF page whose text mixes two columns, open **Compare page layout** in the Reader. It shows the stored
text beside a suggested reading order when the stored word boxes show a clear gutter. The preview does not
run OCR, save text, change search results, or affect any citation. Check the original page for tables and
irregular layouts; the preview may not find a usable split.

With the [optional local PDF review packs](../operations/running.md#stage-local-pdf-review) enabled,
open **Review page reading** in the Reader. **Analyze layout** tries a different order on pages that already
have word positions. **Try alternate OCR** reads the current page again in Korean and English. Compare the
stored and proposed text, positions and detected table cells. Check uncertain OCR lines and amounts against
the source page shown alongside them. Choose **Locate** on a recognized line or table cell to highlight
its position in that page. OCR highlights lines with numbers for review even when confidence is high.
If a preview fails, fix the reported problem and choose **Retry preview** to queue a fresh attempt
for the same page. Previewing, retrying or discarding does not change search or citations.

After reviewing, confirm and choose **Publish reading**. This changes the current text for the selected page,
not the PDF bytes or other pages. Existing citations still open their original reading. For newly recognized
text on a scan, use **Passages** to select lines; the highlight covers the detected lines, not individual words.
To undo publication, choose an earlier generation and **Restore reading**. This makes a new current
generation without altering any historical reading. Keyword search uses the new text immediately.

### Allegations from a notice of civil claim

1. Add the notice of civil claim to the case's documents (**Add**), with the plaintiff as its party.
2. Open it and choose **Paragraphs & claims**. **Find paragraphs in the document** reads the stored text and lists
   each numbered paragraph under its Part (sub-items such as "(a)" stay inside their paragraph). Running it again
   only adds paragraphs that are missing, each placed where it sits in the PDF. Anything it missed can be added with
   **Add by hand** (choose where it goes), or by selecting the text in the PDF and choosing **Add as paragraph**. If
   the selected text is already part of a paragraph, that paragraph is split so the selection becomes its own
   paragraph in place; otherwise it goes in by its position in the PDF, and a printed number at its start ("9.",
   "(c)") is read off (the selection still matches when the stored text lost that number). If nothing is found, use
   **Run OCR** first. When the PDF numbering jumps (¶1, then ¶10), ¶1 is flagged: the missing paragraphs are
   probably inside it. The same **Add as pleading paragraph** is on the selection bar and right-click menu of the
   full reader when the file open there is a pleading's. See [Correcting paragraphs](#correcting-paragraphs).
3. Tick the paragraphs (**Tick all** per Part), open the **Allegations** tab and choose **New allegation for each**.
   Each paragraph becomes its own allegation (next A-number), titled from its first sentence, and linked as a
   material fact. You can instead make one allegation from all ticked paragraphs, or link them to an existing one.
   If the case has no parties yet, name the party advancing it and say whose side they are on.
4. Add the response to civil claim the same way, with the defendant as its party. Its related document is
   preselected as the newest notice of civil claim; change it if it answers another one. Find its paragraphs, then **Suggest matches**: each response paragraph that refers to "paragraphs 1
   and 2 of Part 1", "3, 4 and 6 to 8" and so on is matched to those claim paragraphs with a suggested stance
   (admits, denies, outside knowledge). Check each one, then **Apply** to record the defendant's position on the
   allegations.

If a response has no related document and the case holds more than one claim of the same type (for example a
duplicate import), it is matched against one of them: the one its paragraph references fit, preferring the one
whose paragraphs already carry allegations, then the newest.

When a document's current version is paper only, its **Source** tab shows the newest earlier version that has a
file, and says so.

Any passage selected in a PDF can also become an allegation directly: **Link to allegation**, then **New allegation**.
The **Claims** page also has **New allegation** for one not yet tied to a passage.
The allegation page lists the linked paragraphs under **Pleaded**, with a link to their page.

API: `POST /api/proceedings/<code>/documents/<family>/versions/<id>/paragraphs/detect`;
`POST /api/proceedings/<code>/claims` (`title`, `advanced_by_id`).

#### Correcting paragraphs

When OCR or the text layer gets the paragraphs wrong, fix them in the list on the right. Right-click a paragraph
(or focus it and press the menu key) for **Edit paragraph**:

- **Split.** Right-click in the text and choose **Split paragraph here**, or select a passage and choose **Make the
  selected text its own paragraph**. **Split…** (or Enter on a focused paragraph) opens the text with a cursor:
  click where the new paragraph starts and press Enter. After a split the cursor moves to the new piece, so a
  run-together paragraph can be cut into many in a row. Backspace at the very start joins it to the paragraph above.
- **Join** with the paragraph above or below.
- **Sub-paragraphs.** **Make a sub-paragraph** (Alt+→) indents it under the paragraph above; **Back to a main
  paragraph** (Alt+←) outdents it. Sub-paragraphs are shown indented, and the first main paragraph after them is
  marked "main numbering". **Move up / down** (Alt+↑ / Alt+↓).
- **Numbering is automatic.** After every change the paragraphs after it are renumbered: main paragraphs count
  1, 2, 3 across a Part; sub-paragraphs restart at (a) under each paragraph, sub-sub-paragraphs at (i), so labels
  read 2, 2(a), 2(b), 2(b)(i), 3. Allegation links and responses stay with their paragraphs when they are
  renumbered; a message lists what changed, and each renumbering is recorded in the activity log.
  Where the number printed in the PDF differs, the paragraph shows "printed ¶ 10".
- **Type a label** (or double-click the ¶ number) for one that doesn't follow the pattern, such as 8A. It is kept,
  and the paragraphs after it count on from it (8A, then 9). **Number automatically** undoes that.
- **Numbering style per Part.** The button beside each Part name sets main numbering (1 / A / a / I / i),
  sub-paragraphs ((a) / (i) / (1) / (A)) and sub-sub-paragraphs, and whether the Part continues the numbering of
  the Part before it.
- **Treat as a heading** for a line such as "Share discussions and background": it groups the paragraphs after it
  but takes no number. **Change Part…** moves a paragraph (and, by choice, the ones after it) to another Part.
- **Page.** A paragraph's page is the PDF page its text sits on, worked out from the text (a split piece gets the page
  where it starts; a paragraph that runs over a page break shows "pp. 2–3"). **Correct the page…** sets it by hand;
  a hand-set page is kept when paragraphs are found again. **Reset to the PDF page** goes back to automatic.
  "page unchecked" means the text could not be found in the PDF text.
- **Delete** (Del). Its allegation links, responses and relief items move to the nearest paragraph above (or below,
  when it was first), never to a heading. The PDF itself is never changed.

API (each accepts `"dry_run": true`, which returns the label changes and saves nothing), under
`/api/proceedings/<code>/documents/<family>/versions/<id>/`: `POST paragraphs` (`text`, optional `after_id` or
`page` + `offset`, `level`, `label`, `parse_label`); `PATCH paragraphs/<pid>` (`label`, `level_delta`, `kind`, `part`
+ `following`, `page`, `corrected_text`); `DELETE paragraphs/<pid>`; `POST paragraphs/<pid>/split` (`offsets`);
`POST paragraphs/<pid>/merge` (`with`: previous / next); `POST paragraphs/<pid>/move` (`direction`);
`PUT paragraph-styles` (`part`, `main`, `sub`, `subsub`, `restart`).

### Binders shared with the court

A binder shared with the court may only print copies cleared for sharing in the case. A copy that isn't cleared
can still be mapped: its leaf is flagged with a warning in the leaf map, and the Edition panel counts the flagged
leaves. Freezing the edition is refused until each one is cleared for sharing (Evidence inbox) or its leaf removed.
Privileged items are refused outright.

### Dates and times

Dates and times are shown in the app's time zone (Vancouver) as `YYYY-MM-DD HH:mm`, using the server's time zone
rules rather than the browser's, so they read the same on every computer (an older browser would still put BC
winter times an hour earlier). Hearing times are entered and shown in court time. Chat timelines keep their own
zone setting. API: `GET /api/time-zone` (the zone and its UTC offsets).

## Chat exports

Open **Chats → Import chat for review** or drop a transcript onto Chats. Choose one transcript or ZIP up to
16 MiB and check its date order. The original and review decisions stay in your account on this installation.
Private imports are outside the evidence register, case search and sync.

Open **People & colours** to check the **Export owner**. The owner's messages appear on the right, other people
on the left and system notices in the centre. If the export provides sent and received markers, the viewer uses
them. Otherwise choose the owner for this chat. Until then, messages without a direction stay on the left.
Changing the owner of a filed chat queues a new reading.

Link each sender to a person in the case, then pick a pastel colour. For example, link “Sam”, “S. Lee” and
“Sam Lee” in three imports to the same person. Changing that person's colour updates all linked chats in this
case. The owner can be different in each chat. Unlinked senders get automatic colours. Private links stay
with the review. The colour belongs to the case person. These choices leave original messages and evidence
transcripts unchanged.

Right-click a message and choose **Link as a person**. Select an existing case person or choose **Add a new
person to the case**. A new person is recorded as mentioned with proposed status. Check the sender and count
before confirming. The link applies to every message by this sender in the export, including those outside
the current search. It does not restore excluded messages or put message text into the person's record.

Right-click inside a selection and choose **Add to evidence** to name and file the section. Right-clicking
outside the selection uses just that message. In the evidence item's **Details**, **Open private chat at message**
returns the import owner to the first included message on the same installation. If it has since been blocked,
the link highlights the collapsed section. For a chat already filed as an original, the action creates a named
PDF. Follow **Open chat** under **Made from** to reopen the original at that section.

Messages included in a transcript or PDF copy show **In evidence**. Hover over the link icon or
open it with the keyboard to see **Linked records**. Choose a title to open the evidence or a name to
open the sender in **People**. The card groups available links by section, including claims, timeline,
correspondence and other cases. Private imports are visible only to their owner. Older private bookmarks
that recorded only the starting message show the badge on that message alone.

Choose **All people** above a private conversation or **People** under **Find in this chat** in a filed chat.
Search by the person’s name in the case or the original sender name, or right-click a message and choose **Filter by this person**.
Check one or more names and choose **Apply filter**. Searching the checklist keeps earlier selections.
Messages from any selected person appear in conversation order, including their linked aliases.
Unlinked senders remain separate. Reopen the picker to remove individual names or choose **Show all people**. In private review, date ranges and **Select all matches** respect the
person filter. Use **Show in chat** to see replies from others before returning to the filtered results.

Use **Search across chats** to choose several people and conversations in this case. Leave the chat
picker empty to include all your private imports and visible filed chats. To carry an existing people
filter over, choose **Find across chats**. You can also right-click a message and choose **Find this
person across chats**. Link aliases to the same case person first. Identical unlinked names stay
separate. Search results omit blocked private messages, system notices and flagged evidence.
Results are grouped by chat in source order. **Open in chat** jumps to the original message.
Use Back to return to the same filters and page.

To create **one evidence item from multiple chats**, check individual messages in **Search across chats**.
The checkbox beside a conversation selects its visible results on the current page. Selections carry
across filters and pages, including messages no longer on screen. Choose **Add to evidence** to name
the PDF and review the full text. Remove any message or whole conversation you don't want, then choose
**Create evidence**. Each chat starts on its own page with the source filename or title, file digest,
original sender names and timestamps. Gaps are marked. Attachments are excluded. Each PDF can contain
up to 2,000 messages. If a chat has changed or a selected message is blocked, refresh and select again.

Open the new evidence item to follow its source links. Private bookmarks are only available to the
import owner on this installation. Anyone able to read the PDF can see the selected text and the
source names printed there. Later changes to the chats cannot change that PDF.

In **Private imports**, choose **In evidence** or **Not yet filed** to filter eligible messages by
their recorded evidence links. Older bookmarks may leave later messages in **Not yet filed**.
Search the current view by message, date, sender, linked person, evidence name or reference.
**Select all matches** includes matches on every page. Choose **Show in chat** to read surrounding
messages. Use the arrows to move between matches. **Back to results** restores the filter and search.
If you select messages outside those results, the return button tells you it will clear the selection.
The evidence preview warns when messages already have recorded evidence links. Right-click a message or a selection to ignore it or mark it confidential or privileged.

- Highlight text to select the whole messages it touches, check individual messages, or choose **Start here**
  and **Finish** on two messages. Both endpoints count. Ranges include only matches in the current view.
- Choose **Select by date** and set **From** (inclusive), **Before** (exclusive), or both and choose **Select matching dates**.
  Date selection uses the dates in the export and skips messages without a readable date.
- **Ignore** collapses a section and removes it from normal search. **Expand** shows it temporarily.
  Use **Restore section** to put it back, or search **Ignored** and restore selected messages.
- **Confidential** and **Attorney–client privilege** hide the text from the conversation. Review or restore
  either label in **Confidential**. All three exclusions prevent filing until restored.
- **Add selection to evidence** files only the selected messages. **Add full eligible log** includes every
  unblocked message, even outside the current search. Read the exact transcript in the preview and confirm the included and excluded counts before filing. The text transcript
  records the source hash, message numbers, timestamps, senders and gaps. Attachments stay out.
  Changing a draft later leaves existing evidence intact.

**Original exports already in evidence**

**Chats → Import chat for review → Original file and folder imports → File original chat directly as evidence** retains the original-file workflow, including folder
imports. This bypasses private review and files the entire original. On a narrow screen, use the buttons
at the edges to open the list of chats or the details panel. Close the panel to return to the messages.
Selecting another chat or jumping to a search hit also returns you to the messages.

**Formats read today**
- **WhatsApp**, Android or iPhone (**Export chat**): the `.txt` file or the `.zip` export.
- **SMS Exporter** (Android app): its `.txt` file.
- **KakaoTalk**, English or Korean app: the chat's `.txt` file. The date comes from the day lines
  ("--- Wednesday, October 9, 2024 ---"); each message carries only its time. The first line is read as the chat's
  title and "Saved Date" as the export time.
- **Microsoft Teams** transcripts from a Purview eDiscovery export ("Organize conversations into HTML
  transcripts"): one `.html` transcript, or the whole export folder (below). Times come from the record Teams keeps inside each message
  (UTC, to the millisecond), so the chat is marked UTC with nothing to confirm. The time shown in the transcript is
  kept as written; when it differs from Teams' record (usually an edit), the chat warns you. Replies show
  "Reply to message N". The Teams format's rules can't be changed yet.

**The same Teams message in several files.** Purview exports overlap: one chat is split across files by time
frame, and folders are sometimes copied twice. Each file stays its own evidence item and its own chat. Copies must agree on the Teams message ID, sender identity, text and creation time.
Conflicting conversation IDs or message details keep the messages expanded.
- In the side-by-side timeline, a message that is already in a column further left is shown as one line,
  "Also in <chat> message N", with **Show** to open that copy (and **Hide** to close it). It keeps its place and its
  number, and can still be selected, noted and cited. Column order decides which copy counts as the first.
- Search across chats lists every copy and marks the later ones the same way; the count includes them. The density
  strip also counts every copy.
- A single chat's **Source** tab has **Also in other chats**: how many of its messages are in other chats of the
  proceeding, and which chats. Chats the proceeding can't see are never counted or named.

**Who sent a Teams message.** The sender's account is read from the email beside the name (or, without one, the
account id inside the message) and shown under **Participants** and **Names**. A name or party you give a sender
under **Settings → Names** belongs to that account: it also applies when the same account appears under a different
display name, in this chat and in the other chats of the proceeding. A name set in a chat itself wins there. If two
accounts share one display name in a file, the chat warns you and those senders are matched by name only. A Teams
chat imported before this was added has no accounts until it is read again; there is no button for that yet.
WhatsApp, SMS and KakaoTalk exports have no accounts; their names work as before, per chat.

The format is detected from the file; you can choose it yourself in the chat's settings.

**Which case does an Inbox chat belong to.** A chat imported to the Inbox belongs to no case yet. Open it in the
**Evidence Inbox** and the right panel shows **Suggested cases**: each case with its reasons in words, marked
strong (a sender has the same phone number or account as a sender of a chat already in that case) or weak (the same
name only, a sender named like a party of the case, or a party's name in the export's title or file name). The
phone's owner and labels such as "Me" are never compared by name. The panel also offers a title you can change,
the scripts the text is written in (Korean letters, Latin letters, other; a count of letters, not a detected
language) and who produced the export: the owner's own export when the file marks an owner, otherwise "Not known".
**File into <case>…** first shows what filing does and any warnings; nothing is filed until you confirm, and filing
is the same as **Assign to proceeding** (for litigation, private). The suggestions are worked out on your computer;
no AI is asked, because material in no case is never sent to an AI. "No suggestion" means nothing matched: choose
the case yourself under **Assign to proceeding**.

**Translations.** Open a chat and its **Translation** tab on the right. **New translation** makes a translation
layer: the language to translate into (a code such as `en`, `ko` or `fr-CA`) and how it is made: **Local AI** (on
this computer, the default, also allowed for privileged chats), **Hosted AI** (outside this computer; refused when
the chat may not be shared outside, the same check as any other sending) or **Typed by hand**. **Translate with AI**
sends the messages in batches of about 40, each with a few messages before and after for context, and shows how
many are done; **Stop** ends the run after the batch it is on, and starting again only asks for what is missing. If
the AI leaves a message out, answers twice for one or answers for a message it was not asked about, the tab says
which, and nothing is saved for those messages. The translated text appears under each message, labelled in words,
for example "Translation · Local AI · To review"; the original message stays as it is and is never changed. What
an AI wrote is a proposal until you decide: **Approve all**, approve or reject a range of message numbers, or
select a message and use **Approve**, **Edit** or **Reject** in the **Message** tab, where you can also type or
paste a translation yourself. Every decision and edit is logged with the text before and after. Translations stay
with their messages when the chat is read again.

In **Side by side**, each chat's column heading has a **Translation** list once that chat has a translation: choose
one and its text appears under each message of that column, with the same label in words and the original above it.
Each column has its own choice, and it is kept in the page's address, so a link or Back brings it back, and a saved
view keeps it too (a translation that was put away since is left out when the view opens). **Copy text** in that view adds the translation shown under each message as its own line,
marked "[translation · how it was made · checked or not]"; a rejected translation is not copied.

The Purview folder importer keeps likely translation files ending in `_trans.html` as ordinary evidence.
Review them in the Translation tab. A single matching Purview record in this case is reused.

**Earlier translation file.** For a Microsoft Teams chat, the Translation tab can bring in a translated transcript
from a Purview export (a file ending in `_trans.html`). The file is stored unchanged as its own evidence item of
the case, and becomes a translation labelled "Imported file" that names the file and the evidence item it came
from. Each translated message is put on the chat message with the same Teams message id and on no other basis: a
message with no id, an id the chat does not have, or an id that occurs twice is listed as not matched, and nothing
is guessed for it. The translations arrive as approved, or as "to review" when you untick "already checked". The
same file can't be brought in twice for one chat, and a file with no message of this chat is refused and not
stored. If this case loses access to the imported file, the layer disappears from the viewer and saved
timeline views. Restoring access makes it available again. The original messages stay readable while the chat
is in the case. Start AI translations from the current reading.

**Upload or import folder.** Either way, choose a proceeding or **Inbox — decide later**, as for other files.
- **Upload** takes up to 50 files at a time, each up to 512 MB.
- **Import folder** reads from a folder the server has been given read-only
  ([../operations/running.md](../operations/running.md)). Use it for:
  - exports larger than the upload limit, such as WhatsApp zips with media;
  - a whole unzipped export folder. The chat `.txt` becomes the chat, and every other file in the folder (photos,
    voice notes, documents) is stored in the background as its own evidence item, linked to the chat as an
    attachment. Sub-folders are skipped and listed. Check **Folder files** on the Source tab for the
    imported, previously stored and failed counts after the background job finishes.
  - a whole **Purview eDiscovery export** folder (the one holding `Reports-…` and `Items.…_files`). The folder
    picker marks it and offers **Import Purview export**. Each original Teams transcript becomes its own chat.
    Translations named `*_trans.html` or `*_trans.htm` stay separate as evidence. Use the Translation tab
    of the original chat to match the translated messages. HTML files that are not chat transcripts (meeting items and similar) are kept as ordinary
    evidence and listed as "not a chat transcript". The export's item report (`Items_0_….csv`) supplies each chat's
    conversation name, ThreadId, participants and custodian, kept with the chat together with the export's name
    and date. Items the report says Purview could not retrieve ("Retrieval error") are listed as **known gaps**
    with their conversation name. Importing the same export again stores nothing twice. Pictures and other
    attachments in the export are counted but not imported yet.

**Photos, voice notes, videos and files in an export.** The files inside a WhatsApp `.zip` stay part of the chat's
evidence: they are read from the stored zip, which is never unpacked, and nothing becomes a separate evidence item
by itself. After a chat is read, its files are listed in the background (size, what the file is from its content,
sha256); the chat's **Media** tab shows the state of that list in words and has **List the files** for chats
imported earlier. Under the message that sent it, a photo shows a small preview (iPhone HEIC included), a voice note
or video a player, and any other file a link to save it. Each says "part of EV-0123 (chat), file IMG-….jpg".
- A file is tied to a message when the message names it ("IMG-…-WA0001.jpg (file attached)"). When the export says
  "Media omitted" but still holds files, a day with as many such messages as files dated that day is paired in
  WhatsApp's own numbering order. That is only a **suggestion**: **Confirm** or **Not this message**. Nothing else is
  guessed: the Media tab lists the files no message names and the names whose file is not in the export.
- Placeholders are explained: "Media omitted" = the export was made without media; "null" = no longer available
  (view-once or expired); a named file that is missing = named but not in this export.
- **Save as separate evidence**, on one file or on a selection in the Media tab, makes the file an evidence item of its own
  (own label, flags, notes, binder use), linked back to the chat like an email attachment. Doing it twice adds
  nothing. There is no "remove": the store is write-once; put the item away like any other.
- Until it is added, a file follows the chat's "not for court" tag. Once added it has its own tag: tagging it never
  tags the chat, and tagging the chat never tags it. Photos, sound and video are never sent to hosted AI.
- Left out, with the reason shown: a file whose path points outside the export, a password-protected file, an
  archive inside the export (never opened), and a file that would expand unreasonably. A zip with too many files is
  refused whole. If the same path occurs twice, both entries are excluded. A chat transcript must have
  a unique path. The files of an unzipped export folder are already items of their own and are listed as added.
- If the case loses access to a folder file, its preview, download and transcript disappear from the chat.
  A ZIP still contains its original file if the separate item's grant is withdrawn. A seal or moving that item
  to Trash hides the file from the viewer as well.
- Previews are small derived pictures kept outside the evidence store and made again when missing. They are never
  evidence. Comparing two exports checks the SHA-256 hashes of confirmed attachments on both sides.
  Differences appear in CSV and PDF reports even when the messages match. When a linked file is unavailable,
  **Attachment not checked** replaces **Identical** on the matching messages. New saved comparisons keep
  the attachment check. A saved comparison that depends on a hidden file is unavailable until access returns.
  Older comparisons without a saved attachment check use the currently confirmed files.
- Not yet: attachments of a Teams Purview export.

**Transcripts of voice notes.** A speech model on this computer can write down what is said in a voice note. The
sound never leaves the computer; there is no hosted speech-to-text.
- First download a model once, under **Settings › Local AI: speech**: `small` (about 0.5 GB, quick, weaker on
  Korean), `large-v3-turbo` (about 1.6 GB, recommended) or `large-v3` (about 3 GB, best and slowest). Nothing is
  downloaded unless you press **Download**; the page shows the progress, a stopped or failed download goes on where
  it stopped, and the app records the sha256 of every model file. After that, transcribing works offline. Models are
  kept in a folder outside the evidence store (shown on the page; `SPEECH_MODELS_DIR` changes it). On a computer that
  is never online, copy a model into `faster-whisper/<name>` in that folder and choose **Check the folder**.
- **Transcribe** under a voice note does that one file. **Transcribe … without a transcript** in the chat's
  **Media** tab does every voice note that has none, one at a time in the background, with progress and **Stop**;
  running it again only does what is still missing. Videos are included only when you tick **Also the sound of
  videos** (or choose **Transcribe the sound** under one). You can set the language (a code such as `ko`) or leave
  it to the model, and you can choose particular files.
- A file that can't be read (damaged in the zip, on a drive that is not connected) or holds no sound the model can
  decode is skipped and listed with the reason; the rest goes on.
- Under the voice note the transcript is labelled **Transcript · model · not checked**. Click a piece of the text
  to play the sound from that moment. **Correct** keeps your text beside what the model wrote (which is never
  changed); **Mark checked** and **Reject** say what you decided. Every correction and decision is logged.
- A transcript is a proposal, not evidence: the recording is. It is never part of the message's text, so comparing
  two exports ignores it. **Search** finds the displayed transcript under "Voice-note transcripts" and opens
  the matching reading at that message. Rejected and superseded transcripts are excluded.
- **Find in this chat** and **Find in these chats** (side by side) also look in the transcripts of that chat's
  voice notes. Such a hit is listed apart from the messages, as "in the transcript of *file*", and opens the
  message that sent the voice note; it is never shown as the message's text. Rejected transcripts are not searched.
  In an older reading, the jump uses that reading’s message number. A voice note with no linked message is
  listed without a jump in a single chat and left out of the side-by-side timeline.
- **Translating a transcript.** Once a transcript is marked checked and a translation is chosen in the chat's
  **Translation** tab, its translation into that language appears under it, labelled like a message's translation
  ("Translation · Local AI · To review"), with **Approve**, **Edit** and **Reject**, or a box to type one. An AI
  translation run translates the checked transcripts after the messages. The same rules apply as for messages: a
  hosted AI is refused for a chat that may not be shared outside, and never gets the transcript of a voice note
  whose message is marked not for court (the run lists those voice notes). If you correct a transcript afterwards,
  its translation is marked "made from an earlier text"; a not yet reviewed AI translation is made again by the
  next run, anything you approved or typed is kept.
- **Approve all** in the Translation tab covers that translation's messages and its voice-note transcripts still to
  review. Before anything is approved it asks, saying how many messages and how many transcripts it covers, and
  afterwards it says how many of each were approved. Every approval is logged, as when you approve one at a time. A
  transcript translation made from an earlier text of its transcript is left out, so you look at it under the voice
  note yourself. Approving or rejecting a range of message numbers is of messages only.
- **In Side by side**, a column that shows a translation also shows, under a message that sent a voice note, the
  checked transcript ("Transcript · model · checked", with the file's name) and its translation in that column's
  translation ("Translation · how it was made · checked or not"). A transcript nobody checked and a rejected
  translation are not shown, and a transcript is never shown as the message's text. **Copy text** adds them as
  their own labelled lines. Check, correct and review them in the chat itself.
  An exhibit PDF can print them too (see **Make exhibit PDF…**).

**Languages in chats.** After a chat is read, the app works out on this computer which language each message is
written in (nothing is sent anywhere). It chooses among the languages listed under **Settings → Chat languages**
and the languages the chat is translated into.
- **Settings → Chat languages** lists every language the detector can tell; choose the ones your chats are written
  in (at least two) and **Save**. Until you choose, the installation's default is used: Korean and English, plus
  what `CHAT_LANGUAGES` (for example `fr,ja`) adds. **Use the default** goes back to it.
- A language that is not in the list is never named: a message in it is read as one of the languages that are, or
  as too short to tell. Add every language your chats use; leave out the ones you do not expect, because a short
  list is quicker and more often right on short messages.
- Changing the list changes nothing by itself. The screen says how many chats carry language marks made with
  another list; **Detect again** there works through the chats already read and replaces those marks. No message
  is changed.
- Each message carries its language as a word ("Korean", or "Korean + English" for a message in both). A message
  too short to tell (a word or two, a name, a link, numbers, emoji) carries none: it is never guessed.
- **Find in this chat** has a **Language** list: only messages in that language, in more than one, or too short to
  tell.
- The **Translation** tab lists how many messages are in each language and how many still need translating. An AI
  translation run does not send messages already written in the language it translates into: they are counted
  ("already in English") and no "translation" is stored for them. You can still type one. Unknown and mixed
  messages are sent as before.
- For a chat read before this existed, or after another language was added, choose **Detect languages** (or
  **Detect again**) there. It only does what is missing. Because only the listed languages are told apart, text in
  another language is read as the nearest listed one: add it under **Settings → Chat languages** if a chat uses it.
- If the detector is not installed, the tab says so and everything else works as before.

**Marking messages not for court.** A chat can hold a few messages you don't want in front of the court (a talk
with your lawyer in the middle of a family chat) without tagging the whole export. Right-click a message, or select
a run of messages (Shift+click) first, and choose **Mark not for court…**; a reason is optional. It works the same
in the single chat and side by side.
- Marked messages show the same lock and the words **Not for court** as a tagged item. Nothing is hidden from you:
  the chat, search, notes, the timeline and comparisons are unchanged.
- Papers for the court leave them out or are refused, and say which messages: an exhibit PDF, a passage placed in a
  binder shared with the court, and analysis exports for others. Unmarked messages of the same chat are not
  affected.
- A hosted AI is not sent them: a hosted translation run skips them and says how many and why, and Ask AI questions
  (format sample, timezone, new names) and the general AI search leave them out. A local AI still gets everything.
- A photo or file sent by a marked message follows the mark until you add it as evidence; then it has its own tag.
- The mark stays on the same messages when the chat is read again with other settings.
- **Remove not-for-court mark…** takes a mark off whole. Every setting and removal is kept in the chat's log with
  who and when (`GET /api/proceedings/<code>/chats/<label>/marks`).

**Making an exhibit PDF.** To put chat messages in front of the court, make a fixed copy of them: on a kept excerpt
in the side-by-side timeline, or on a run of messages selected in one chat (Shift+click), choose
**Make exhibit PDF…**.
- Every page states the chat's evidence label and version, the sha256 of its original file, the reading used, the
  timezone the times were read in and the clock correction. Each chat of an excerpt has its own pages. Each message
  is printed with its number and its line numbers in the original file, the time as written and the time in UTC.
- **Print translations under the messages** lets you choose one translation per chat. Each is labelled
  "Translation · how it was made · checked or not", and an AI's also says "machine translation, not certified".
  Rejected translations are left out; the original is always printed.
- Photos confirmed as sent by a message are printed small with "part of EV-x (chat), file NAME" and the file's
  sha256, or with their own label once added as evidence. Voice notes, videos and other files are listed.
- **Print checked transcripts under voice notes and videos** prints a transcript only when you marked it checked,
  labelled "Transcript · machine transcription (model) · checked by … · not certified" (and "corrected by hand" if
  you corrected it). The recording stays the evidence; transcripts not yet checked are left out.
- **Also print translations of the transcripts** can be ticked once you print both a translation and the transcripts.
  Under each printed transcript it prints that translation's version of it, only when the translation was approved
  (or typed or edited by hand) and made from the transcript's text as printed. It is labelled "Translation of the
  transcript · into <language> · how it was made · reviewed by … on <date> · not a certified translation" (an AI's
  also says "machine translation"). One made from an earlier text of the transcript, a rejected one and one still to
  review are left out; the copy's notes say how many and why. **Binders → Exhibit copies of chats** counts them as
  "transcript translations".
- It is refused, with the reasons listed, when the chat is tagged not for court (or restricted), when a file added
  from it is tagged, or when a message in the run is marked not for court. Choose a run without them, or change the
  tag first.
- The PDF is saved as a new evidence item of the case ("Made in this app from EV-x" under Sources and permissions) and never changes:
  reading the chat again leaves it as it is, and **Make exhibit PDF…** again makes another item. Place it in a
  binder like any item; like any item it is private until you clear it for sharing.
- **Where a copy came from.** In Evidence, the copy's details show **Made from**: each chat with its version and the
  messages printed, as a link that opens the chat at those messages (in the reading the copy printed, if the chat
  has been read again since), and the excerpt if it was made from one. A chat's details show **Exhibit copies made
  from this chat**, each a link to the copy.
- **If a source is tagged or marked later.** The copy itself never changes, but it warns you: "Since this copy was
  made, message 5 of EV-x was marked not for court" (or the chat, or a file added from it, was tagged). The warning
  is shown with the copy in Evidence and in the chat's list of copies, and it goes away if you remove the mark or
  tag. Until then a binder for the court refuses the copy with the same reason (placing it, and freezing an edition
  that already holds it), and so does naming it a court exhibit; a private binder still takes it. Make a new copy
  without those messages instead.
- **Imported translations and folder files.** A court copy requires access to the files used in it. A restricted
  or privileged translation file can prevent making a copy with that layer. If access changes later, the existing
  copy shows a warning and the court binder checks it again. The saved PDF stays unchanged.
- **Changed attachment matches.** New copies keep the attachment matches they printed. Rejecting one
  flags the copy for review. Confirming the same file for the same message clears that warning.
  Confirming a new match does not add a file to an existing PDF.
- **Other changes that warn the same way.** If the chat (or a file added from it and printed in the copy) is later
  put under a restriction, sealed, or taken out of the case, the copy says so ("Since this copy was made, EV-x (the
  chat) was sealed") and a binder for the court refuses it until the change is undone. A file added from a chat that
  is restricted or sealed now also stops a new copy from being made, like a tagged one. If the copy is used in a
  linked case that can't see the chat, it says only "a source of this copy changed; it is in a case you can't see".
- **The flag in Evidence.** A copy with any such warning shows a warning mark and the words **Source changed** in
  the Evidence list below the title, and **Review flags → Source changed** on the left counts and filters them. The
  flag goes away when the change is undone.
- **All copies in one list.** **Binders → Exhibit copies of chats → List of copies** lists the exhibit copies made
  in this case that you can still open, newest first. Each row shows its evidence label (a link to the item), title, when and by whom it was made, the
  chats it was made from (links that open the chat at the messages printed), pages, whether translations,
  transcripts and files were printed, and its warnings. It is in Binders because that is where copies are placed
  for court, and where a changed source stops one from being used.

**Settings that matter.** They are set at import and can be changed later in the chat's **Settings** tab, which
previews the first messages with the new values before you save.
- **Phone timezone.** Exports write the phone's local time with no timezone. Choose the timezone of the phone or
  account that made the export (the default is UTC), then **confirm** it.
- **Date order.** Detect, year-month-day, day-month-year or month-day-year. Detection takes a four-digit year
  first, then any day above 12, then the order that keeps time moving forward.
- **Phone owner.** The sender name that means the owner. WhatsApp shows the owner under their profile name.
  SMS Exporter never names the owner, so their messages show as "Me" unless you set a name. The owner's messages
  are marked sent and everyone else's received.
- **Format**, and for a zip with several text files, which one is the chat.

Changing any of these re-reads the original into a **new version of the working copy**. Older versions are kept,
so anything that points at them still resolves. Changing only the title re-reads nothing.

**Changing the format.** Under Format, **See or change the format…** shows the rules that read the chat: how a
message starts (built from pieces such as `{date}`, `{time}` and `{rest}`), what separates the sender from the text,
system lines, file header lines, the date order to use when the file can't tell, and special messages (attachments,
deleted messages, calls …). As you change a rule, the right side re-reads the chat with it, saving nothing, and
shows:
- the share of lines explained, and the lines nothing explains, by line number;
- the messages found, and the count the file states, where it states one;
- the first and last times, and any place where time goes backwards;
- the senders found, and the first messages.

Built-in formats can't be changed: **Make a copy** and change that. **Save version** keeps your rules as a new
version; a version already used to read a chat is never changed. **Use for this chat and re-read** (or **Re-read
this chat with it**) reads the chat again with the newest version. The chat's Source tab shows the format and
version each reading used.

**Ask AI.** When no format reads a chat well, **Ask AI…** (next to the format) asks an AI set up under **Settings →
AI providers** to propose rules. What it gets is a **masked sample**: the first lines of the file and the lines the current
format can't read, with every letter shown as `a` and every digit as `9`. Only format words stay as written (month and
weekday names, a.m./p.m., fixed labels, and words that stand in the same place on most lines). Names and message text
are never sent. A hosted AI gets even this only if the chat may be shared outside (the same check as any other
sending), so privileged and restricted chats are refused.

The AI may only write templates from the named pieces. It can't write patterns, so special messages, system lines and
header lines come from the format it starts from. The app's own parser then reads the **whole file** with the proposal
and shows its checks next to the current format's checks (lines explained, messages, times, time order, senders). A
proposal that is malformed, uses a regular expression or finds no messages is marked as failing the checks and can't
be accepted. You decide:
- **Accept and re-read this chat** keeps the proposal as your copy of a format and reads the chat with it.
- **Accept and change…** keeps the copy and opens it in the format editor.
- **Reject** keeps nothing.

An accepted copy's first version is marked as proposed by AI, with the run it came from. Each run keeps a record of the
AI and model asked, the masked sample (shown under **What was sent**), the sha256 of the whole request, the proposal,
its checks and the outcome. The AI never writes or changes messages.

**Which timezone?** Under the timezone, **Which timezone? Ask AI…** shows messages by hour of the day, worked out
by the app with no AI. People mostly sleep around 01:00–06:00, so quiet hours far from that suggest the clock is not
the senders' own time. An AI can then read the messages that may say something about time or place ("it's 9 pm
here", flights, cities). This sends those messages **as written**, so local AI is the safer choice, and the sharing
check applies to any AI. The answer names a timezone with its reasons, each pointing at a message. **Fill in** only
puts it in the timezone field; nothing changes until you save the settings.

**People of the case.** A sender is shown as a person of the case when that person has the sender's phone number,
email or Teams account as a **verified** identifier (Case › Parties). The Names panel says so: "Shown as … matched by
phone number". The same name, or a number or account that isn't verified, is only listed as **Maybe …**. A number
that two people share links to neither. **This is them**, or **Recognise as a person of the case…**, adds the
sender's number, account and chat name to that person as verified identifiers, and links the sender in this chat.
In other chats the same number or account is then recognised at once, while the same chat name alone stays a
suggestion. A name you type for a sender always wins. Only the people of this case are considered.

**The same person in other chats.** Under Names, **Same person in other chats…** lists senders here who are also
in other chats of the case. The same phone number (last ten digits) or the same account is a match. The same name
alone is only a suggestion, and the phone owners of two exports (or a label such as "Me") are never matched by name.
**Ask AI for more** sends the sender lists (names, numbers, accounts and message counts, but no messages) of the
chats that pass the sharing check. The AI's suggestions show their reasons. **Same person** gives both senders the
name you type (or a party) in their own chats, and **Not the same** is recorded on the run.

**People named in messages.** **Names…** at the top of the Chats list looks through the text of every chat of the
case for the people of the case: their names, short names and aliases as recorded under Case › Parties. Nothing is
guessed. A first name alone, or another spelling (Kim / Gim, Seoyeon / Seo-yeon), is found only after you add it as
an alias. Korean names are found with particles and honorifics after them (서연씨가, 서연 언니), but not inside a
longer name (서연 in 김서연). An alias recorded with an honorific (서연씨) is looked for without it. Each hit waits
for you: **This is them**, **Not them**, or **Review again** later. A name recorded for two people asks which one it
is. Looking again adds only new hits, and a hit you rejected is not offered again. The search runs on this device,
with no AI, and only over the chats this case can see.

A confirmed attachment with different bytes appears in the comparison and discrepancy reports even when
the message wording matches. Existing exported PDFs remain unchanged.

**Comparing your export with their copy.** **Compare…** at the top of the Chats list opens two chats of the case
side by side: your export as A and the copy the other side produced as B. The app proposes how far B's clock is from
A's (from messages that are long and unique on both sides); you can use it or type your own. Each message then gets
a status, with a mark and a word: identical, text differs (with the changed words shown), time differs, sender
differs, order differs, only in A, only in B, outside the other copy's dates, or uncertain. Placeholders for photos
and deleted messages are compared the same whichever app wrote them. **Previous** and **Next** step through the
differences, and the left panel lists runs of missing messages, telling a gap between matched messages from one at
the start or end. **Discrepancy report (CSV)** lists every row that isn't identical with message numbers, line
numbers in the original files and their hashes, so each one can be checked against the originals. Senders are
compared by the names you gave them, so map "Me" and "You" to the people they are first. Nothing is saved until
you save it; chats of more than 20,000 messages aren't compared on request.

**Saving a comparison and reviewing its rows.** Message links open the reading used in the comparison.
If a reading or result changes before saving or downloading the live CSV, reload and review the updated rows.
**Save this comparison** in the left panel keeps the comparison as a
record: the reading of each chat it used, the offset and tolerance, and every row as it was found. A saved
comparison never changes, also when a chat is read again later; comparing again with other settings and saving makes
another one, and **Saved comparisons** lists them all. Open one, select a row, and in the right panel **Confirm** or
**Reject** what was found, or **Match by hand** to another message number on the other side, each with a note.
Reviews are only added, never changed: the newest is the row's state and the history shows the rest. The report of
a saved comparison also has each row's review. A saved comparison also has its report as a **PDF** (A4 landscape):
what was compared, with each chat's evidence label, version and file sha256, the offset and tolerance used, the count
of each status and the runs of missing messages, then every difference and every reviewed row with message numbers,
line numbers, times, senders, text, the changed words, the review and each message's sha256, and at the end the
review history. **PDF without notes** is the same report without your review notes, for sharing; the decisions
stay. Korean, Chinese and Japanese print; emoji print as empty boxes (the CSV and the originals keep them). A
comparison with more than 10,000 differences has the CSV report only. For one chat on its own, **Source › Integrity checks › Run the
checks** lists times that go backwards, possible duplicates (same sender, time and text close together) and silences
much longer than is usual for that chat, with the rule used and links to the messages. They are places to look at,
not conclusions: a clock change, a phone that was offline or a quiet period explain most of them.

**Names nobody has recorded yet.** In the same dialog, **Ask AI for names** sends the next batch of one chat's
messages (about 20,000 characters, after the sharing check for the AI you choose) and asks which people are named
in them. The names of the case's people are not sent. Each name the AI gives must be written in the message it
points at, or it is left out. Names already recorded, or rejected before, are left out too. What remains appears
as **New name: …**, with the AI's note on who it seems to be. **Add as a person of the case** records them as
"mentioned only" (proposed) on the Case page, **Add as alias** adds the name to someone already there, and **Not a
person to record** rejects it so it isn't proposed again. **Ask about the next messages** continues where the last
question stopped. People with a case role (lawyers, witnesses, people mentioned) count as people of the case for
names and senders, not only the parties to the claim.

**The same person recorded twice.** On the Case page, a person's details have **Same person as…**. Choose the other
record and which one to keep. The preview lists what will move (contact details, roles in cases, chat names and
mentions, links) and what stays where it is: rows the kept record already has, a link between the two, and records
that are never edited, such as decision logs. Nothing is deleted. The merged name becomes an alias of the kept
record, so it is still recognised in chats. **Undo this merge** puts back exactly what moved.

**People across cases.** **People (all cases)** in the left rail lists everyone who is a party to a claim or has a
case role in any of your cases; a record merged into another is listed as the one that was kept. Search by name,
short name, number, email or alias, and narrow by case, role, side, or person or organization. Choosing someone
shows what they are in each case (role, side, status, connection, and who a lawyer acts for), and then, case by
case, where they appear in the chats: the messages they sent, with the first and last date and a count by month, and
how often they are named in messages, with confirmed names and names still to review counted apart. Messages count
only when the sender is linked to the person: a sender name you linked, or a verified number or account. A case
counts only the chats it can see, so a chat still in the Inbox, or one that belongs to another case, is never
counted or named. **Open** goes to the chat, at that sender's messages. Their names, numbers, addresses, links and
**Same person as…** are on the right.

**Copies and parts of the same chat.** In the Chats list, **Find copies and parts…** shows which chats of the case
are one conversation. The app works this out from the files, with no AI: the same chat file (also a zip and its
unzipped copy), Teams files with matching messages or a shared Purview conversation (ThreadId), and text
exports with at least three messages in common (same minute, sender and text) that make up a fifth or more of the
smaller chat. Each group shows why, with the counts and dates. Exports made on phones in different timezones, or
that name a sender differently, are not found this way. **Ask AI for more** sends one line per chat (label, app,
title, names of the people, first and last time, number of messages, file name; no messages) for the chats that
pass the sharing check. Each AI suggestion is checked against the files and says what that check found.
**Save group** puts the name you type as a heading over those chats in the list; **Not the same** stops them being
offered together again. A group is only a label: no chat is merged or changed, a chat is in one group at a time,
and you can remove a group or a "not the same" note in the same dialog.

**What changed.** After a re-read, **Source › Parses › What changed from the reading before…** compares the two
readings message by message: messages read differently (and what differs: sender, time, kind, text, extent),
messages that are no longer a message of their own (usually joined to the one above), and new ones. It also lists
your notes, tags and events on the older reading. Each one says whether the same messages are unchanged in the
newer reading, or should be checked. Notes and evidence stay on the reading they were made on.

**Names.** The Settings tab lists every sender with a message count. Type the name to show, or choose the party of
the case the sender is. Messages, the side-by-side timeline and search then show that name. The name as written in
the export is kept and shown on hover. Names need no re-read, and they apply to every reading of the chat.

**Warnings**

| Warning | What it means |
|---|---|
| Date order ambiguous | No date shows whether day or month comes first. The app chose one; check a few messages and set the date order. |
| Time goes backwards | A message is dated before the one above it. Exports are in time order, so the date order or timezone is probably wrong. |
| Count mismatch | An SMS Exporter file states how many messages it holds, and a different number was found. |
| Lines not recognised | Lines outside any message that the format does not explain. They stay in the original and are listed by line number, so nothing is lost silently. |
| Daylight-saving change | A message's local time falls in a clock change. When clocks go back the time happens twice (the first is used); when they go forward it never existed. |
| Timezone not confirmed | Times are read in the timezone shown until you confirm it. |
| Timestamps not read / no messages | The date or the whole layout doesn't fit this format; check the format and date order. |

A chat with an ambiguous date order, a count mismatch, unread timestamps or no messages is marked **Needs
review**. Search uses a chat's newest **Ready** version, so a chat with no Ready version is not in search yet.

**The original never changes**
- The export is stored in the evidence vault exactly as received, with its SHA-256 hash.
- Every message keeps its line numbers and byte range in the original (in the chat file inside a zip), the
  timestamp exactly as written, and a hash of its original bytes.
- **Show in original** opens the original file at a message's lines.
- Each read also writes a **working copy**: a JSON-lines file with one header line (the original's hash, the format
  and the settings used) and one line per message. It is stored in the vault with its own hash, and the same file
  and settings always give the same working copy.

**Search** finds chat messages by text or sender, and a result opens the chat at that message.

**Side-by-side timeline** (`/c/<code>/chats/timeline`). Open it with **Side by side** in the Chats workspace, or
**Open in side-by-side timeline** on a message. Choose up to 8 chats and their order on the left; they scroll
together in time order.
- Messages from different chats in the same minute share a row, marked **same minute**: the exports only give
  minutes, so the app never claims an order between them. Within one chat, export order is always kept. Grouping
  can also be one row per message, per hour or per day.
- A chat with nothing in a stretch shows a dotted rail labelled **no messages until …**, and the label stays at
  the top of that column while the other chats scroll past. Before a chat's first message or after its last, the
  column is hatched and labelled **outside this export**: silence is not the same as no record.
- A pause longer than the threshold (6 hours by default) in every chat collapses to one line, such as "3 days 4 h
  with no messages in any chat".
- Times show in one display timezone (your browser's, UTC or any other); the message panel also shows the time
  as written, UTC and the chat's own timezone. A chat whose timezone isn't confirmed is marked **timezone assumed**.
- The strip on the right counts messages per day in each chat; click it, or use **Go to date**, to jump.
- **Search** on the left searches all chosen chats; a result jumps the timeline to that message.
- **Saved views** keep the chosen chats, grouping, threshold and timezone for the proceeding.
- **Clock correction.** If a phone's clock was wrong, set an offset for that chat with a reason. It moves the
  chat's displayed times everywhere in the timeline; the original and the parse don't change, and every change is
  kept in the chat's correction history.

**Notes and evidence from chats.** Right-click a message (or press the context-menu key or Shift+F10, or use its
**⋯** button) in the single chat or the side-by-side timeline:
- **Add note…** attaches a note (note, question, issue or follow-up) to that message.
- **Link to claim or proposition…** links it to a claim or proposition as supporting, contradicting or context, the same way
  as a passage in a document.
- **Add tag…** puts tags on the message (or the selected messages), in this case only. Tags show on each message
  and in the right panel, where a tag can be removed.
- **Make an event…** adds a chronology event dated from the first message (on the chat's own clock), with the
  messages saved as its original record. The messages then show "event", and the right panel links to it.
- **Start selection here** / **Extend selection to here** (or Shift+click) selects consecutive messages in one
  chat; the bar above the messages then offers Add note, Add tag, Link to claim or proposition, Make an event and Copy text for
  the whole range.
- In the side-by-side timeline, **Start time slice here** and **End time slice here** (on any two messages, in any
  column) choose a time slice across every chat shown; the messages in it get a dotted outline. **Keep as
  excerpt…** saves it in the case (the **Time slice…** button lets you type the times instead). You can also
  **drag in the time column** on the left: press on a time and drag up or down to the other end. The rows chosen
  are banded and the times are written above as you drag, the page scrolls when you reach its top or bottom edge,
  and releasing gives the same slice with **Keep as excerpt…** (Esc gives up). An excerpt holds at most 31 days: a
  longer drag, or longer typed times, says so and is not kept. Excerpts are
  listed on the left: open one to review the saved readings and clock adjustments, or follow a chat's link to its messages in the single
  chat. Deleting an excerpt keeps notes and evidence on its messages.
- **Copy text**, **Copy link to this message**, **Open in single chat** or **Open in side-by-side timeline**, and
  **Show in original**.

Copied message links, original lines, message counts and coverage dates follow the selected reading.
The Source tab labels warnings that apply to the latest reading. If a timeline changes while pages load,
reload and select the messages again. A filtered range includes all intervening
messages. If the timeline has an incomplete range, use single chat. Saved slices preserve the exact selected
instants. If messages are out of order and the excerpt would include a time outside the selection, choose
shorter slices. **Details → Link evidence** in Evidence connects existing items without creating a claim citation.

A note or evidence link points at an exact, versioned passage: the message text of that reading of the chat.
Messages with notes show "1 note", and those used as evidence show "evidence"; the right panel lists both for the
selected message, where notes can be edited, resolved or deleted. Wherever a cited chat passage appears (a claim's evidence, a
chronology account), it is labelled by message numbers ("messages 3–5") and opens the chat with those messages
selected.

API: `POST /api/chats/import` (multipart `files`, one `request_ids` each, `proceeding`, settings),
`POST /api/chats/import-path` (JSON `path`), `GET /api/proceedings/<code>/chats`,
`GET /api/proceedings/<code>/chats/timeline?sources=…` (also `/density`, `/timeline/search`, `/views`, `/<label>/clock`, `/<label>/anchor`, `/<label>/annotations`, `/excerpts`); passage tags at
`POST /api/proceedings/<code>/anchors/<id>/tags` and `DELETE /api/proceedings/<code>/anchor-tags/<id>`.

## Evidence list and privilege tags

Search by label, title, file name or source. Each row shows the source, review flags, relevance and tags
below the title. Select a label to see the record, or open the row's **…** menu for actions. On smaller
screens use the filter button to choose a view or add a filter. **Case totals** counts the files in each
view. The other counts preview what you would see if you chose that filter, keeping your search, group and
other filters. **Relevance** and **Tags** filter by your review calls. Use **Sort** beside the search box to
list by label, newest received, newest added or title.

To tag or mark relevance for several files at once, tick them and choose **Tag…** or **Set relevance**.
**Tag…** adds or removes one tag on every ticked file. The result appears beside the buttons. It says how
many files changed, how many already had the tag (or already did not have it), and how many files are not
available in this case. When there are three or fewer, it names them. Choose **Undo** to put back only the
files that changed. Each file returns to its earlier relevance, and a removed tag returns to its earlier
scope: everywhere or this case only. Undo disappears when you tick other files. Each relevance call is
added to the file's review history on the **Review** tab, so earlier calls stay visible. Tags added here
apply wherever the file is used. If the same new tag name was typed on the desktop and on the server while
they were apart, the first sync reports that the server already has the tag. The desktop then uses the
server's tag, and the next sync finishes without the message.

Under **Saved views**, choose **Save view** to name the current search, filters, group, tag, relevance and
order. Choose its name to run the same search against the current case. A view never saves an open file or
checked rows. If you change the filters after opening a view, choose **Update view** to keep the change or
**Save as new**. Use **…** beside the name to rename, update or delete the view. Views belong to you and
this case. They are kept on the server and appear in the desktop app after the next sync. A view deleted
on one device stays deleted on the others. If two devices change the same view while apart, the server
keeps its version and lists the change under **Sync conflicts** in its sync settings. Choose **Keep server
version** or **Use desktop version**. If you save the same view on the desktop and on the server while they
are apart, the next sync makes it one view. If you deleted one copy first, the view is deleted on both. If
you renamed or changed one copy first, the change is listed under **Sync conflicts**. Views this browser kept in earlier versions move into the case once,
when you open the evidence list. A view never shows a group file the case can no longer see (sealed, removed or in
Trash). It says that part of the view is unavailable.

Open **Preview** to check a file without leaving the list. Use the list’s up and down arrows to compare files.
PDFs and available Word or email reading copies show one page at a time. Use the zoom controls to read
small print and select the percentage to fit the page again. Images fit the panel. Text and
spreadsheet previews can shorten long entries and show up to 12 blocks or visible rows and eight columns.
In **Details**, **Used in this case** groups connected records such as allegations, events and correspondence.
Each destination appears once, even if several passages cite it. Choose a title to open that record.

Use **Open in reader** to read the file. The version section groups **Original**,
**Download** and any reading copy. For a PDF or image, look beside **Text** for **Run OCR** and its status.
If a PDF fails to load, choose **Retry** in the preview or reader to reopen the same version and page.

Choose a filter above the list to remove just that condition. The **×** in the search box clears the text.
**Clear filters** clears the search and filters together. Your view, group, open tab and checked files stay
in place. If a filter hides the open file, **Show in list** reveals its row on the correct page.

- **Not marked privileged** is the default view. An item with possible or disputed privilege stays here with
  a flag. This view does not indicate permission to share.
- **Privileged — not for court** shows the items you marked. The tag is separate from access control.
- **All evidence** shows both groups. **Related item tagged** refers to an email or attachment that carries a
  tag of its own. Review flags can also be filtered with `GET /api/proceedings/C1/evidence?flag=any|none|restricted|…`.

### Connect evidence items

Tick rows to select them. The selection stays checked across searches and pages in this case. Choose the
selection count to review the titles, including files outside the filters. **Deselect** drops one file from the
selection. Switching cases clears the selection.

- **One file open** — Choose **Details → Link evidence**. The row menu and the reader's Details tab open the
  same picker. Choose **Link** beside one match to connect it immediately. For several, check the files
  you want, searching again as needed. **Preview** shows the file inside the picker. **Back to matches**
  returns to the same results and keeps the selection. A file number opens a separate browser tab.
  Review the selected titles below the results, remove any with **×**,
  then choose **Create links** with the displayed count. Up to 99 files can connect to the open file at once.
  If a file becomes unavailable, remove it and review the remaining titles before saving.
- **Two files checked** — Choose **Link selected**. If the files are already connected, **Already linked · View link**
  opens the first record.
- **Three to 100 files checked** — Choose **Link selected…** and pick the file the others should connect to.
  For example, choose an invoice to connect two receipts to it. The receipts stay separate. Check the number
  of new links, then confirm. The app skips existing connections. If every connection exists, choose **View links**.
  If a selected file becomes unavailable, review the remaining selection before trying again.

The default **is related to** works for a general connection. For a more specific link, read the sentence
from the first file to the second. For example, if a receipt **supports** an email, the email **is supported by**
the receipt. You can also indicate a contradiction, an attachment or a duplicate. The choice applies only
to new links. Change the relationship from either file under **Related evidence**. Marking a duplicate
keeps both files and their history. An attachment link leaves the original email and its attachments intact.
If the other computer cannot store a specific relationship, sync pauses before sending that group of
records. Update the older copy and sync again. General **is related to** links still work on older copies.

Choose a row's linked count, such as **2 linked**, or **Show together in list** under **Related evidence**.
The file appears first, followed by its direct connections in **All evidence**. This view can include privately
tagged items. Use Back to return to the previous list. **Exit group** removes just the group and keeps any
search and filters you applied inside it. **Has related evidence** finds connected files across the current view.
**Unlink** on either record removes only that connection. Withdrawing the last permission for a file hides it
and its links in that case. Restoring permission restores the visible links and leaves the file unchecked.

These connections stay in this case, survive file replacement and grant no additional permissions. Both items must
be visible to see the link. For sharing between cases, use **Linked cases**. For a specific passage, use **Uses**.
It shows the version and location of each linked passage, including earlier versions. Select the passage to open
the reader or the target number to open its allegation or proposition. The reader marks existing targets
**Already linked**. Selecting the exact passage again cannot add a second link to the same target. You can
link it to a different target or cite the same words from another location.

To remove a passage link you created, open **Uses**, select **…** beside the passage and choose
**Unlink passage**. Check the target in the confirmation. The passage stays in the source. If another
record relies on this link, the app explains what needs updating first.

**Linked cases → Use it there** grants the other case access to the item. The result identifies newly
available items, existing items and any that could not be shared. The receiving case keeps its own links,
notes and tags. **Read there** opens a cited passage read-only. Select the originating case in the banner
to return to **Linked cases**.

List and detail responses include `related_labels`. Under `/api/proceedings/<code>/evidence/<label>`, use
`POST …/links` with `{"label": "EV-0043"}` to connect the pair, or `DELETE …/links/EV-0043` to disconnect it.
For several files, send `{"labels": ["EV-0043", "EV-0044"]}` to the same POST endpoint. The response lists
`created` and `existing` labels. An invalid or unavailable endpoint cancels the whole batch. Repeating either
action is safe.

## Evidence drives

Large evidence does not have to fit on the main disk. **Settings → Storage** lets you keep files on external drives.
- **Add a drive:** give it a name (for example *Evidence-02*) and a folder on it. The folder must be an absolute path
  and writable. A small id file (`.cortex-volume-id`) is written there; the drive is recognised by that file, so it
  is found again when its path or drive letter changes (**Find drives again**).
- **Move evidence:** choose a drive (or the main vault, to move back), then items of a case or every file above a
  size. Each file is copied, its SHA-256 is checked on the drive, and only then is it used from there. A copy that
  does not match is discarded and the original stays where it was. Files are never changed, only where they live.
- **Old copies:** the old copy is removed only when a verified backup includes the file. Otherwise it is kept and
  the move says why: make a backup that includes the vault, then move the same files again to free the space.
- **Drive not connected:** the app keeps working. Chat timelines, extracted text, notes and comparisons are in the
  database. Opening an original (or "Show in original" in a chat) answers "Stored on drive *Evidence-02*, which is
  not connected". Each drive shows its state in words: Connected, Not connected, or Connected, read-only.
- **Log:** every move is listed with who, when, from, to, SHA-256 and the result. The log is never edited.
- **Backups include connected drives:** every backup copies the database, the main vault, and files on all
  connected evidence drives. If a drive is not connected during a backup, the snapshot records a warning, and any
  older backup that is the only verified copy covering files on that drive is kept (not pruned automatically) and
  cannot be deleted without explicit confirmation. Set how many backups to keep in **Settings → Backups**.

API: `GET /api/settings/storage`, `POST /api/settings/storage/drives` {label, path}, `POST /api/settings/storage/find`,
`GET /api/settings/storage/evidence?proceeding=C1`, `POST /api/settings/storage/moves`
{target, proceeding + labels | min_size_mb, dry_run?}, `POST /api/settings/storage/moves/<id>/resume`.

## Archiving notes

Notes and drafts can't be deleted: every saved revision is kept. To tidy the list, **Archive** a note from its
**Details** tab.
- **Archived** notes are hidden from the notes list, with their revisions, sources and approvals unchanged.
- **Archived (n)** at the foot of the list shows them, each with **Restore**.
- An archived note still opens by its link and still turns up in search. A line above it says it is archived,
  with **Restore**.
- A note that is read-only because a source is no longer permitted can't be archived or restored until it is
  permitted again or its use is approved.

API: `POST /api/proceedings/<code>/drafts/<id>/archive` and `…/restore` return the note;
`GET /api/proceedings/<code>/drafts?archived=1` lists only archived notes.

## Word drafts

Word drafts open in the browser with [SuperDoc](https://www.npmjs.com/package/superdoc) 2.33.0. Telemetry is off,
and tracked changes and comments are kept on export.
- **Saving** keeps each revision and exports pending changes when switching drafts.
  Copying an earlier revision leaves the current editor open if you have unsaved changes.
- **Editing in another app** creates a working copy. Temporary upload failures retry automatically.
  If the server has a newer revision, sync stops and your revision is kept in history.
  Compare the revisions before reopening the draft. If a different local copy already exists,
  the app preserves it and shows its location. Only the newly opened file will sync.
- **Clean copy** (accept all changes) makes a separate document and records that choice.
- **Freeze PDF** prints one exact revision with LibreOffice. Tracked changes print with their markup, so freeze
  a clean copy for a clean printout.

## Activity log

**Settings → Activity log** lists who did what and when, newest first: sign-ins (and failed ones), imports of
files, mail and chats, exports, binder editions frozen and hearing packs, privilege and not-for-court changes,
restrictions and sealing, permissions to use an item in a case, questions and tasks sent to an AI (and whether it
was a hosted AI outside this computer or a local one), backups, app updates and settings changes.

- Filter by case, by action or kind of action, by person and by dates; the list is shown 50 records a page.
- Records are only ever added. Nothing can change or remove one, here or in the database, and the log is kept
  forever. It keeps names, labels and numbers, never the text of your evidence, your reasons or any password.
- Only staff can see it. The account made by `seed_demo` is staff.

## When something goes wrong

You should never see a raw "Internal Server Error" page.
- **Reconnecting.** If the app's database or server stops, the desktop app starts it again within seconds (it
  checks every 5 seconds). Meanwhile a banner at the top says **Reconnecting to your data…**. The screen keeps what
  it shows and refreshes by itself when the data is back. A read that fails during a restart is tried again.
- **Taking longer.** After 30 seconds the banner offers **Restart Cortex Case services** and **Save a support file**
  (desktop). If restarting keeps failing, the window shows the recovery screen with the same two buttons.
- **Errors.** Anything else that goes wrong shows a plain sentence with a reference (E-20261209-ab12cd).
- **Settings → Diagnostics** lists what was restarted (and how it stopped, e.g. "killed by signal 9") and the
  errors saved with their references. It records where and when, never the contents of your files or notes.
- Only the app itself may sign in to the desktop database; other programs on the computer are refused.

API: `GET /api/health/ready` (200 when the database answers, 503 while it is away; no sign-in); `GET
/api/settings/diagnostics` (staff). A server error answers `{code: "server_error", detail, reference}`; the
database being away answers 503 `{code: "database_unavailable"}` with `Retry-After`.

## Hearing packs, AI and mail

- **Settings → AI providers** configures local and API-key hosted AI providers (API key is the default for sending
  case content; personal subscriptions are not used for case content). **Settings → MCP tokens** mints and revokes
  scoped Bearer tokens for stdio and Streamable HTTP (`/mcp`) MCP clients.
- **AI & review** (`/c/<code>/ai`) has four modes: **Ask** (scoped questions run in the background worker and
  polled automatically until finished), **Agent runs** (sandboxed managed CLI agent runs with live transcript
  and optional one-run privilege overrides), **Proposals** (review queue where you inspect, edit, accept & apply,
  or reject every change an AI agent proposed via `propose_*` MCP tools — agents never modify case records
  directly), and **AI Review** (reviewing proposed snippets).

See [../operations/running.md](../operations/running.md) and [../operations/mcp-setup.md](../operations/mcp-setup.md) for:
- disconnected hearing packs;
- AI providers and MCP (Streamable HTTP `/mcp` and stdio);
- read-only mail connectors.
