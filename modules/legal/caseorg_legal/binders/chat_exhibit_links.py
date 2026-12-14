"""What an exhibit copy of chat messages was made from, as links, and what changed in its sources since.

An exhibit copy never changes. Its record (``ChatExhibit`` with one ``ChatExhibitSource`` per chat) says which
messages of which reading it printed, so two things can be worked out whenever someone looks:

- ``made_from``: each source chat with its version, reading and run of messages, for a link that opens the chat at
  those messages. A chat this case can no longer see is counted, not named.
- ``changes``: the reasons the copy would be refused if it were made now. Making it refuses a chat that is tagged not
  for court, restricted, sealed or not of this case, such a file added from it (tagged, restricted or sealed) and any
  marked message in the run, so whatever of that holds now happened after the copy was made. A file added from the
  chat whose use in this case was withdrawn since is reported too. Nothing is stored: undoing the change removes the
  warning.

``court_problem`` is the same list as one sentence for the binder checks (``services.court_privilege_problem``): a
binder shared with the court, and a court exhibit, refuse such a copy like any item that is not for court.
``item_flags`` is the same question for a whole evidence list ("Source changed"), and ``listing`` a page of copies;
both read the state of each source once (``chat_exhibit_state.Reader``).
"""

from __future__ import annotations

from caseorg_core.chats.models import ChatSource
from caseorg_core.chats.services import marks
from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion, EvidenceItem
from caseorg_core.review import policy

from . import chat_exhibit as svc
from .chat_exhibit_state import Reader, records, rows_of, span
from .models import ChatExhibit, ChatExhibitSource

SINCE = "Since this copy was made, "
MAX_PAGE = 200
# What happened to a source that was fine when the copy was made (beside the privilege tags, worded in ``svc``).
LATER = {policy.RESTRICTED: "was put under a restriction on its use", policy.SEALED: "was sealed",
         policy.NO_GRANT: "was taken out of this case"}
OWN_STEPS = {policy.MESSAGE_MARKED, *policy.PRIVILEGE_FLAGS}
HIDDEN = {"code": "source_changed", "label": None,
          "detail": SINCE + "a source of this copy changed; it is in a case you can't see."}
UNAVAILABLE = {"code": "source_changed", "label": None,
               "detail": SINCE + "a source file became unavailable in this case."}
# The badge an evidence list shows on a copy with any warning.
FLAG = {"code": "source_changed", "label": "Source changed since this exhibit copy was made"}


def _reason(flag: str, what: str) -> str:
    if flag in policy.PRIVILEGE_FLAGS:
        return f"{SINCE}{what} was tagged not for court: it {svc.PRIVILEGE_WORDS[flag]}."
    return f"{SINCE}{what} {LATER.get(flag, 'stopped being usable in court')}."


def _row_changes(proceeding, exhibit: ChatExhibit, row: ChatExhibitSource, reader: Reader, recorded) -> list[dict]:
    version = row.source_version
    label = version.evidence_item.label
    out = []
    flag = reader.block(proceeding, version=version)
    if flag is not None:
        out.append({"code": flag, "label": label, "detail": _reason(flag, f"{label} (the chat)")})
    if not reader.visible(proceeding, version):
        return out  # sealed or no longer of this case: nothing inside the chat is read or named
    chat, run_id = reader.chat(version.id), reader.run_id(version, row.generation)
    if chat is None or run_id is None:
        return out + ([UNAVAILABLE] if recorded else [])
    seqs = sorted(reader.marked(chat, run_id) & set(range(row.from_seq, row.to_seq + 1)))
    if seqs:
        words = marks.runs_text(seqs)
        out.append({"code": policy.MESSAGE_MARKED, "label": label, "seqs": seqs, "generation": row.generation,
                    "detail": f"{SINCE}{words} of {label} {'was' if words.startswith('message ') else 'were'} marked "
                    "not for court."})
    files, changed = reader.printed(row, chat, run_id, exhibit.created_at, recorded)
    if changed:
        out.append({"code": "source_changed", "label": label,
                    "detail": f"{SINCE}a file is no longer confirmed for its printed message in {label}."})
    home = proceeding.pk == exhibit.proceeding_id
    here = reader.items_here(proceeding, [f.added_item_id for f in files]) if not home else set()
    seen: set[int] = set()
    for media in files:
        item = media.added_item
        if item.id in seen:
            continue
        seen.add(item.id)
        flag = reader.block(proceeding, item=item)
        if flag in (None, policy.NO_GRANT) and not reader.lost_since(proceeding, item, exhibit.created_at):
            if media.pk not in reader.media_here(proceeding, chat):
                out.append(UNAVAILABLE)
            continue
        if flag is not None:
            if not home and item.pk not in here:
                out.append(UNAVAILABLE)
                continue
            out.append({"code": flag, "label": item.label, "detail": _reason(
                flag, f"{item.label} (the file {media.name}, added from {label})")})
    return out


def changes(proceeding, exhibit: ChatExhibit, reader: Reader | None = None) -> list[dict]:
    """[{code, label, detail, seqs?}]: why this copy would be refused if it were made today; [] when nothing changed.

    In the case the copy was made in, every source is judged there: one that was sealed or taken out of the case
    since is named (its label is printed in the copy), but nothing inside it is read. In another case that uses the
    copy, a source that case can see is judged in it; one it can't see is judged in the case the copy was made in,
    and reported without naming the chat, the messages or the reason."""
    reader = reader or Reader()
    out, hidden = [], False
    home = exhibit.proceeding_id == proceeding.id
    rows = rows_of(exhibit)
    attachments = exhibit.facts.get("media_links")
    if attachments is not None and len(attachments) != len(rows):
        out.append(UNAVAILABLE)
        attachments = None
    for i, row in enumerate(rows):
        recorded = attachments[i] if attachments is not None else None
        if home or reader.visible(proceeding, row.source_version):
            out += _row_changes(proceeding, exhibit, row, reader, recorded)
        elif not hidden:
            hidden = bool(_row_changes(exhibit.proceeding, exhibit, row, reader, recorded))
    inputs = reader.translation_inputs(exhibit)
    if inputs is None:
        if home:
            out.append(UNAVAILABLE)
        else:
            hidden = True
    for ref in inputs or []:
        version = reader.translation_version(proceeding, ref)
        if version is None and not home:
            original = reader.translation_version(exhibit.proceeding, ref)
            if original is None or reader.block(exhibit.proceeding, version=original):
                hidden = True
        elif version is None:
            out.append(UNAVAILABLE)
        elif flag := reader.block(proceeding, version=version):
            label = version.evidence_item.label
            out.append({"code": flag, "label": label, "detail": _reason(flag, f"{label} (the translation file)")})
    return out + ([HIDDEN] if hidden else [])


def court_problem(proceeding, version: DocumentVersion) -> str | None:
    """Why this version, if it is an exhibit copy of chat messages, can't go before the court any more; else None."""
    exhibit = records().filter(version=version).first()
    found = changes(proceeding, exhibit) if exhibit is not None else []
    if not found:
        return None
    undo = "remove the mark or tag" if {c["code"] for c in found} <= OWN_STEPS else "undo the change"
    return (f"{version.evidence_item.label} is an exhibit copy of chat messages. "
            + " ".join(c["detail"] for c in found)
            + f" So this copy can't be used in court. Make a new copy without them, use a private binder, or {undo} "
            "first.")


def item_flags(proceeding, items) -> dict[int, list[dict]]:
    """For ``documents.item_flags``: {item id: [FLAG]} for the exhibit copies among ``items`` with a warning in force.
    One query finds the copies; the sources' state is read once per chat, not per copy."""
    reader = Reader()
    found = records().filter(evidence_item_id__in=[i.id for i in items])
    return {e.evidence_item_id: [FLAG] for e in found if changes(proceeding, e, reader)}


def made_from(proceeding, exhibit: ChatExhibit, reader: Reader | None = None) -> list[dict]:
    """One entry per source chat, in the order printed. ``label`` is None for a chat this case can't see."""
    reader = reader or Reader()
    out = []
    for row in rows_of(exhibit):
        version = row.source_version
        if not reader.visible(proceeding, version):
            out.append({"label": None, "span": span(row)})
            continue
        chat = reader.chat(version.id)
        current = chat.current_run.generation if chat is not None and chat.current_run_id else None
        out.append({"label": version.evidence_item.label, "version": version.number,
                    "title": chat.title if chat else "", "generation": row.generation, "current_generation": current,
                    "from_seq": row.from_seq, "to_seq": row.to_seq, "span": span(row)})
    return out


def _excerpt(exhibit: ChatExhibit) -> dict | None:
    """The excerpt it was made from; once the excerpt is deleted, the words kept when the copy was made."""
    excerpt = exhibit.excerpt
    if excerpt is not None:
        return {"id": excerpt.id, "title": excerpt.title, "start": excerpt.start_at, "end": excerpt.end_at,
                "words": exhibit.facts.get("excerpt") or ""}
    words = exhibit.facts.get("excerpt")
    return {"id": None, "title": "", "start": None, "end": None, "words": words} if words else None


def out(proceeding, exhibit: ChatExhibit, reader: Reader | None = None, here: bool | None = None) -> dict:
    """The copy as the lists show it, with its sources as links and the warnings in force."""
    reader = reader or Reader()
    shown = made_from(proceeding, exhibit, reader)
    result = svc.out(proceeding, exhibit, here)
    # The stored source array, default title and excerpt can all name hidden chats.
    hidden = any(row["label"] is None for row in shown)
    home = proceeding.id == exhibit.proceeding_id
    if hidden or not home:
        result.update(sources=[], excerpt_id=None)
    if hidden:
        result["title"] = "Exhibit copy of chat messages"
    return {**result, "made_from": shown, "excerpt": _excerpt(exhibit) if home and not hidden else None,
            "warnings": changes(proceeding, exhibit, reader)}


def _page(proceeding, rows, reader: Reader) -> list[dict]:
    here = reader.items_here(proceeding, [e.evidence_item_id for e in rows])
    return [out(proceeding, e, reader, e.evidence_item_id in here) for e in rows]


def listing(proceeding, *, excerpt_id: int | None = None, source: ChatSource | None = None, page: int = 1,
            page_size: int = MAX_PAGE) -> dict:
    """One page of the copies made in this case, newest first: {exhibits, count, page, page_size}."""
    rows = records().filter(proceeding=proceeding, version__in=scope.all_visible_versions(proceeding))
    if excerpt_id is not None:
        rows = rows.filter(excerpt_id=excerpt_id)
    if source is not None:
        rows = rows.filter(source_rows__source_version=source.version).distinct()
    page_size = max(1, min(page_size, MAX_PAGE))
    start = (max(1, page) - 1) * page_size
    return {"exhibits": _page(proceeding, list(rows[start:start + page_size]), Reader()), "count": rows.count(),
            "page": max(1, page), "page_size": page_size}


def about(proceeding, item: EvidenceItem) -> dict:
    """For the evidence view of ``item`` (already checked as visible here): the record of the copy when the item is
    an exhibit copy, and the copies made in this case from it when it is a chat."""
    reader = Reader()
    versions = scope.all_visible_versions(proceeding)
    record = records().filter(evidence_item=item, version__in=versions).order_by("id").first()
    copies = (records().filter(proceeding=proceeding, source_rows__source_version__evidence_item=item,
                               version__in=versions).distinct()
              .order_by("-created_at", "-id"))
    return {"label": item.label, "copy": out(proceeding, record, reader) if record is not None else None,
            # A copy this case can no longer see is not listed: there is nothing to open.
            "copies": [c for c in _page(proceeding, list(copies[:MAX_PAGE]), reader) if c["label"]]}
