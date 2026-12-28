# Legal research

How to find, save and cite case law and legislation. The app works offline. It reaches the internet only when
you click a button that says so, and only after you turn the feature on.

How it works underneath: [../architecture/legal-research.md](../architecture/legal-research.md).

## Save a case from a CanLII link or citation

1. Open **Law → Case law** and add an authority.
2. Paste a CanLII address or a citation (for example `2014 SCC 71`) into **Paste a CanLII link or citation**.
3. Choose **Read**. The app can fill the court, year, neutral citation and a CanLII link. If the suggestions differ from your entries, review them before choosing **Replace**.
4. Check the fields and save.

Paste one decision at a time. You can include the name, citation and matching full link together.
If the court, year or decision numbers disagree, check the source and paste again.
Changing the pasted text clears the previous suggestions and keeps your manual edits.
If **Already saved** appears, follow the link to open that decision.

The app never opens CanLII. It reads only the text you pasted. The CanLII link it builds opens in your own
browser; check that it opens the right decision.

## Notes: for this case, or for every case

Each saved case has two kinds of notes.

| Note | Where it shows | Use it for |
|---|---|---|
| **Note for this case** | Only in the proceeding where you wrote it | How the case helps or hurts this matter |
| **General notes** | In every proceeding | What the case says about the law |

Case strategy belongs in **Note for this case**. It never appears in another proceeding.

## Turn on case-law search

Case-law search uses [A2AJ](https://a2aj.ca) (Access to Algorithmic Justice, York University), a free public
service. It is off until you turn it on.

1. Open **Law → Case law** → **Find case law**.
2. Click **Turn on case-law search**.

What is sent to A2AJ:
- only the words you type, the filters you choose, and the citations you open;
- never anything from your case files: no evidence, notes, party names or proceeding names.

Every request is recorded in the app's request log. The setting applies to the whole app, not one proceeding.
To stop, click **Turn off**. Saved authorities stay.

## Search, read and save a decision

1. In **Find case law**, type words or a case name and press Enter. You can filter by court and date.
2. Select a result to read it. The text is an **unofficial copy**; check the official source before you rely on it.
3. Under **Save to authorities**, add a **Note for this case** and **General notes** if you like.
4. Leave **Import a copy so I can pin paragraphs** ticked to import the text as an evidence item. You can then
   pin paragraphs from it. The copy's header names A2AJ and says it is unofficial.
5. Click **Save**.

If the decision is already saved, the button says **Add note** and adds your note to the existing authority.

## Read and cite a decision by paragraph

Open a saved case under **Law → Case law** to read its text. Type a number in **Go to paragraph** to jump to it. Choose a
paragraph number, or hold Shift and choose a second one for a range. Then:

- **Copy citation** copies the citation with the paragraph.
- **Cite in** (your case) saves a pinpoint: what the paragraph says, and a quotation if you want one. The app compares the
  quotation with the copy.
- To copy a quotation, select the words and choose **Copy with citation**.

**A number with a question mark** is one the app is not sure of. Look at the copy and type the right number before you
cite it. **No paragraph numbers?** Choose **Cite by page instead** and type the page printed in the law report.

### Get the text

If a case has no copy, choose **Get the text**, or **Use a file I have**. **Get the text** needs case-law search turned on.
It sends only the citation, the document type and the language to A2AJ, and nothing from your case. The text is an
unofficial copy. **Check for a newer text** works the same way.

### When a copy is replaced

Pinpoints follow the same words under the same number. If the words under a pinpoint changed or moved, the app asks you to
compare the two copies. **Keep the old one** leaves the pinpoint on the old copy. **Use the new copy** moves it; check the
pinpoint against the text again afterwards.

## The browser button ("Send to Cortex Case")

The browser button lets you send a passage from CanLII or a court website to the app while you read.

**Install it once:**
1. In **Law → Case law**, open **⋯** at the top and choose **Browser button…**.
2. Drag **Send to Cortex Case** to your browser's bookmarks bar.
3. If dragging doesn't work, make a new bookmark and paste the code shown as its address.

**Use it:**
1. Open a decision in your own browser, on CanLII or a court site.
2. Highlight a paragraph.
3. Click the bookmark. The app opens with the page filled in.
4. Check the fields, say what the passage stands for, and click **Save**. Nothing is saved before that.

**What it sends:** only the page address, the page title and the text you highlighted. It does not read the rest
of the page. The app does not download the page either.

It works in your usual browser (it is an ordinary bookmark). You can try it safely: open any judgment, highlight a
paragraph, click the bookmark, then close the capture screen without saving.

## AI suggestions

An AI assistant can suggest authorities. It never saves them.
- Suggestions appear under **Law → Case law** → **AI suggestions**.
- Each one shows why the AI suggested it and any pinpoints it proposed.
- Tick the pinpoints to keep, then accept or reject. Nothing is kept until you accept it.

### "Let AI search case law"

A second switch, under **Find case law**, lets an AI assistant search and read A2AJ itself. It only works while
case-law search is on. It is off by default.

Before an AI search or citation leaves the app, it is checked. It is refused when it:
- is longer than 200 characters, or more than one line;
- contains an evidence label (such as `EV-12`) or the proceeding code;
- contains a party name;
- contains an email address, a phone number, or any number of 7 or more digits.

Refused requests are logged and never sent. AI requests are logged separately from yours. The AI never sees your
notes on cases or on legislation.

## Treatment check: who cited this case?

Open a saved authority and use **Check for citing cases**. The app asks A2AJ for later decisions that cite it.
Only the authority's own neutral citation is sent.

What A2AJ can tell you:
- the citations of later cases that cite this one, as far as A2AJ's coverage goes;
- which ones are new since your last check.

What it can't tell you:
- how those cases treated the authority. You record that yourself (followed, distinguished, overruled, and so on)
  for each citing case you read;
- citing cases from courts A2AJ doesn't cover (see Limits below).

A very long list may be marked **Incomplete list**. Your treatment notes are about the law, so they are shared
across proceedings.

## Federal legislation

1. Open **Legislation** and click **Download legislation**. The federal Acts are about 135 MB. Tick
   **Include regulations** to add about 185 MB more.
2. After the download, search and read offline. **Previous section** and **Next section** sit under the section's
   text; the contents on the left jump anywhere in the law.
3. Add notes to a section (**⋯ → Add note**). Notes belong to the open proceeding. The same **⋯** menu opens the
   official version and copies the citation or a link.
4. **Pin** a section to an allegation or an argument, with what it stands for in your own words.
5. Use **Check for updates** later. If a pinned section's text has changed since you pinned it, the pin shows
   **Changed since pinned**.

If **Incomplete** appears after a download, some laws may be missing or out of date. The library keeps
previous copies of laws it could not read. **Earlier download** identifies a law from a different version.
Open **Source and licence** for that law's version. Use **Update legislation** and **Download again** to retry.

Only Justice Canada's public files are downloaded. Nothing about your case is sent.

## Provincial legislation

Ontario, British Columbia and Alberta laws are imported one law at a time, when you click. Nothing is downloaded
in the background.
- **Ontario:** click **Refresh list from ontario.ca** once to download the list of laws. Browse it offline, then
  import the laws you need from ontario.ca.
- **British Columbia:** search by name (needs case-law search on), then import from BC Laws. If BC Laws doesn't
  answer and case-law search is on, the app imports A2AJ's unofficial text instead and tells you. That text is
  split into sections by the app, so check it against the official version.
- **Alberta:** the app never downloads from the Alberta King's Printer site. It imports A2AJ's text (needs
  case-law search on).
- For a provincial law you saved yourself, choose **Import a saved page**. Select the province and type,
  enter the title and citation and choose an HTML or XML file. You can also enter the official address.

Choose **Preview sections**. Check the sample text and numbers against the original, especially when the app
split the text automatically. Use **Edit details** to correct the fields or choose another file. The preview
leaves the library unchanged. Choose **Import law** to save a new law.

To replace a saved page, upload the new file with the same province, type and citation. Review how many
sections changed or went missing and whether any pins or notes are affected. **Update law** removes missing
sections that have no pin or note. If the library changed after you opened the preview, preview it again.
For laws downloaded directly, use **Refresh from source** instead.

**Earlier copy** means the latest import omitted a section that someone pinned or annotated. Its text and
links are still available. If the same section number returns in a later import, the warning clears.
Check the official text to determine its current status. Older imports may have marked a missing section
as repealed. Refresh the law or upload the current page to check it again. **Changed since pinned** compares
the section with the text saved when you pinned it.

## Citing in drafts and the table of authorities

1. In a draft, click **Cite** or press Ctrl/⌘+Shift+C. In a rich-text draft you can also type `/cite`.
2. Choose a saved case (with a pinpoint if you like) or a legislation section. Cases and sections already used in
   this proceeding are listed first. To cite a paragraph you have not saved, choose the case and type the number in
   **Paragraph**, such as 15 or 15–17. The box shows when the case has a copy you can open here. If the app is not sure of
   the number, look at the copy and tick **I looked: the number is right**.
3. Choose **Full citation** or **Short form**, check the **Preview · McGill-style**, and insert it.

The citation goes into the draft as a link to the case or section in the app. Formatting follows McGill style;
it is not checked against a specific edition.

The picker warns you when:
- negative treatment is recorded for the case;
- the pinpoint has not been checked against the text;
- a section changed since you pinned it, the latest import omitted it, or the section or law is repealed,
- the text is unofficial.

The **Authorities** panel beside the draft lists every case and section cited in the current saved version, with
how often each is cited. **Unresolved citations** are links that don't match anything in this proceeding. You can
copy the table, or insert it at the start or end of a rich or Markdown draft as a new saved version. Word drafts:
copy it instead.

## AI research memo

An AI can draft a research memo for one allegation, as a new draft for you to check.

**Before you start:** an AI profile must be set up and turned on under **AI & Review** (the AI settings). Pin at
least one authority or legislation section to the allegation, its elements or its arguments.

1. Open the allegation in **Claims & proof**, open **✦ AI** at the top of the right panel and click **Draft research
   memo** under *For allegation …*. (Authorities → an argument → **Draft research memo (AI)** opens the same form.)
2. Choose the AI profile, the length, and optional instructions. **What the AI will see** lists what will be sent.
3. Start it. When it is done, open the memo in **Notes** (drafts).

What the AI sees:
- the allegation, its legal elements and the arguments on it;
- the authorities and pinpoints pinned there (what each stands for, its role, and the quotation where allowed);
- the sections pinned there, with warnings about changes, missing sections and repeals,
- treatment summaries (counts, and how you marked citing cases you reviewed).

What it never sees: any of your notes (case notes, general notes, section notes, pin notes, citing-case review
notes, the allegation's notes), evidence text, or anything from another proceeding.

**Hosted profiles** send the material to a provider outside this computer. They receive a pinpoint's quotation
only when your sharing rules allow that source to go to a hosted provider; other quotations are withheld, and the
run says how many. **Local** profiles stay on this computer or network.

The AI can cite only the cases and sections it was given. A citation to anything else is removed and marked
"[citation removed: not in the case file]". The memo opens with a banner ("AI draft — check every statement and
citation before relying on it") and ends with a table of authorities. Check every statement and citation.

## Limits and licences

| Source | What to know |
|---|---|
| CanLII | CanLII's terms forbid automated downloading. The app never contacts CanLII; links open in your browser. |
| A2AJ | Texts are unofficial copies. No coverage of the Ontario Superior Court of Justice, Alberta courts or Quebec courts: search CanLII in your browser for those. |
| Federal legislation | Open Government Licence – Canada, from Justice Canada. Not the official version; see laws-lois.justice.gc.ca. |
| Ontario | © King's Printer for Ontario. Reproduced with permission; not an official version. |
| British Columbia | King's Printer Licence – British Columbia. Not an official version. |
| Alberta | © Alberta King's Printer. Reproduced with permission; not an official version. |

Always check the official version before you file anything.

## Troubleshooting

| Problem | What to do |
|---|---|
| "Case-law search is off" | Turn it on in **Find case law**. |
| AI says its search was refused | The query mentioned something from your case. That's the guard working; nothing was sent. |
| "A2AJ is limiting requests right now" | Wait and try again later. The app also stops itself below A2AJ's hourly and daily limits. |
| A decision isn't found | It may be from a court A2AJ doesn't cover. Find it on CanLII, then paste the link or use the browser button. |
| The browser button does nothing | Your browser may block the new tab; the app then opens in the same tab. Check the bookmark's address starts with `javascript:`. |
| Nothing was highlighted | You can still save the authority, then add a pinpoint later. |
| Legislation download failed | Click **Try again**. Only one download runs at a time. |
| BC Laws is down | Turn on case-law search to use A2AJ's text, or import a saved page. |

## CanLII

The app never contacts CanLII. Use the browser button or paste a CanLII link to record a citation offline.
