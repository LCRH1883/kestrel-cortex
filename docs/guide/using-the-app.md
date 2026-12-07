# Using the app

How the main workflows behave. The rules behind them are in
[../architecture/overview.md](../architecture/overview.md) §4.

## Finding your way

- **The left rail** groups the screens: Case (claims, chronology, analysis) · Sources (evidence, correspondence,
  chats, inbox) · Law (arguments & law, legislation) · Output (notes, binders) · Follow-up (tasks, AI & review).
  Search is the box in the header (⌘K); pressing Enter opens the full search screen.
- **Import** in the header is the one way in: files and documents, mail into the open proceeding, or a chat export.
- **Screens open on something.** Notes, incidents, the proof and relationship maps, correspondence, legislation and
  arguments & law reopen what you last used there (or the first or newest item), once per visit; clearing the
  selection leaves it cleared.
- **Right-click** a row, list item, message, map node or timeline item for its actions: open (also in a new tab),
  the screen's own actions (edit, archive, link, retry …), copy label, text or link, and delete last. The same menu
  opens with the context-menu key or Shift+F10 on the focused item, and from the **⋯** button that appears on hover
  (always shown on touch screens). Text boxes keep the browser's own menu for copy and paste.
- **Analysis** tabs share one **Compare** control and one **Coverage incomplete** warning, to the right of the tabs.
  Comparing other cases applies to the views that can show them; the others keep the choice for later.

## Importing files

**Import → Files and documents** (in the header) takes PDF, Word, HTML, Markdown, images and saved email.
Under **Use in proceeding**, choose either:
- **a proceeding**, which approves use of the copy there; or
- **Inbox — decide later**, which leaves it in the Evidence Inbox, visible in no proceeding until you assign it
  from **Inbox**.

Each file carries a request ID, so pressing Import again after a network error never creates a second copy.

API: `POST /api/imports`, multipart with `file`, `request_id`, and `proceeding` (a code, or `inbox` or blank for
the Inbox).

### Running OCR

Scanned pages are OCR'd automatically. If a PDF's text still can't be selected or searched, or reads garbled, use
**Run OCR** in the PDF toolbar of any preview (or in the evidence details). Every page is read again with OCR as a
new processing run; the original file is never changed, and earlier passages keep pointing at the text they were
made from. Images get the same button. The page list then shows **OCR text** for those pages.

API: `POST /api/proceedings/<code>/evidence/<label>/versions/<n>/ocr` (PDFs and images; 409 while processing).

### Allegations from a notice of civil claim

1. Add the notice of civil claim to the case's documents (**Add**), with the plaintiff as its party.
2. Open it and choose **Paragraphs & claims**. **Find paragraphs in the document** reads the stored text and lists
   each numbered paragraph under its Part (sub-items such as "(a)" stay inside their paragraph). Running it again
   only adds paragraphs that are missing. Anything it missed can be added with **Add by hand**, or by selecting the
   text in the PDF and choosing **Add as paragraph**. If nothing is found, use **Run OCR** first.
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

Any passage selected in a PDF can also become an allegation directly: **Link to claim**, then **New allegation**.
The allegation page lists the linked paragraphs under **Pleaded**, with a link to their page.

API: `POST /api/proceedings/<code>/documents/<family>/versions/<id>/paragraphs/detect`;
`POST /api/proceedings/<code>/claims` (`title`, `advanced_by_id`).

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

Chat exports are brought in with **Import → Chat export (WhatsApp, SMS)…** in the header and read in the **Chats** workspace (`/c/<code>/chats`). Each export
becomes one evidence item, and its messages open in a single-chat viewer. The Chats screens are still being built,
so their layout may change.

**Formats read today**
- **WhatsApp**, Android or iPhone (**Export chat**): the `.txt` file or the `.zip` export.
- **SMS Exporter** (Android app): its `.txt` file.

The format is detected from the file; you can choose it yourself in the chat's settings.

**Upload or import folder.** Either way, choose a proceeding or **Inbox — decide later**, as for other files.
- **Upload** takes up to 50 files at a time, each up to 512 MB.
- **Import folder** reads from a folder the server has been given read-only
  ([../operations/running.md](../operations/running.md)). Use it for:
  - exports larger than the upload limit, such as WhatsApp zips with media;
  - a whole unzipped export folder. The chat `.txt` becomes the chat, and every other file in the folder (photos,
    voice notes, documents) is stored in the background as its own evidence item, linked to the chat as an
    attachment. Sub-folders are skipped and listed.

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
- **Add as evidence…** links it to a claim or proposition as supporting, contradicting or context, the same way
  as a passage in a document.
- **Start selection here** / **Extend selection to here** (or Shift+click) selects consecutive messages in one
  chat; the bar above the messages then offers Add note, Add as evidence and Copy text for the whole range.
- **Copy text**, **Copy link to this message**, **Open in single chat** or **Open in side-by-side timeline**, and
  **Show in original**.

A note or evidence link points at an exact, versioned passage: the message text of that reading of the chat.
Messages with notes show "1 note", and those used as evidence show "evidence"; the right panel lists both for the
selected message, where notes can be edited, resolved or deleted.

API: `POST /api/chats/import` (multipart `files`, one `request_ids` each, `proceeding`, settings),
`POST /api/chats/import-path` (JSON `path`), `GET /api/proceedings/<code>/chats`,
`GET /api/proceedings/<code>/chats/timeline?sources=…` (also `/density`, `/timeline/search`, `/views`, `/<label>/clock`, `/<label>/anchor`, `/<label>/annotations`).

## Evidence list and privilege tags

The evidence list shows each item's review tags for the open proceeding. Privileged items are kept separate, not
hidden: **For court / Privileged — not for court / All**, with counts always shown.
- **Privilege** is your own "not for court" tag, not access control.
- **Possible or disputed privilege:** the item stays under For court with a badge until it is reviewed.
- **"Related item tagged"** only notes that a related email or attachment carries a tag.
- **Filtering:** use the review-state menu, or `GET /api/proceedings/C1/evidence?flag=any|none|restricted|…`.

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
- **Saving:** each save stores the exact bytes as a new revision. A conflicting save becomes a copy, never an
  overwrite.
- **Clean copy** (accept all changes) makes a separate document and records that choice.
- **Freeze PDF** prints one exact revision with LibreOffice. Tracked changes print with their markup, so freeze
  a clean copy for a clean printout.

## Hearing packs, AI and mail

See [../operations/running.md](../operations/running.md) for:
- disconnected hearing packs;
- AI providers and MCP;
- read-only mail connectors.
