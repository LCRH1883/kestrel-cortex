"""What a pleading said in an earlier version or on an earlier date, and what became of each paragraph since.

Read-only: filed versions, their paragraphs and the comparisons are only read. Only versions and paragraphs this case
may open are used; where a hidden one matters to the answer, the reply says so without naming it.
"""

from __future__ import annotations

from datetime import date

from django.db.models import Prefetch
from django.http import Http404

from .endings import ending, in_part, is_addition, replacement, sentence, version_date
from .models import DocumentFamily, DocumentFamilyVersion, ParagraphAnchor, ParagraphClaimLink, ProceduralEvent
from .operative import (
    STANDING_LABELS, InForce, additions, in_force, in_order, replaces, standing, text_version,
)
from .paragraph_lineage import STATE_LABELS, Lineage, Step, state_of
from .services import _fmt_para_label, resolve_version_as_of
from .visibility import permitted_pleading_paragraphs, permitted_pleading_versions, visible_document_ids

Status = DocumentFamilyVersion.Status


def _iso(value: date | None) -> str | None:
    return value.isoformat() if value else None


def _name(version) -> str:
    dated = version_date(version)
    return f"v{version.version_number} ({dated.isoformat() if dated else 'undated'})"


def _brief(version) -> dict:
    return {"version_id": version.id, "version_number": version.version_number,
            "title": version.title or version.family.display_label, "date": _iso(version_date(version))}


def _place(paragraph) -> dict:
    return {"id": paragraph.id, "part": paragraph.part, "label": paragraph.label, "locator": _fmt_para_label(paragraph),
            "text": paragraph.effective_text}


def _step(step: Step) -> dict:
    return {
        "kind": step.kind, "kind_label": STATE_LABELS.get(step.kind, step.kind), "checked": step.checked,
        "from_version_number": step.from_version.version_number, "to_version_number": step.to_version.version_number,
        "to_date": _iso(version_date(step.to_version)),
        "from_paragraph_id": step.old.id, "from_locator": _fmt_para_label(step.old),
        "to_paragraph_id": step.new.id if step.new else None,
        "to_locator": _fmt_para_label(step.new) if step.new else None,
    }


def _on_date(family, versions, events, hidden: int, day: date, told) -> tuple[DocumentFamilyVersion | None, list[str]]:
    """The version in force on a day, with whatever makes that answer less than certain."""
    found, notes = resolve_version_as_of(family, day, even_ended=True), []
    number = found.version_number if found else 0
    ended = ending(found, versions, events, day)
    if ended is not None:
        notes.append(f"Nothing was in force on {day.isoformat()}. {_name(found)} {told(ended)}. Its wording is shown below.")
    elif found is None:
        dated = [v for v in versions if replaces(v) and version_date(v)]
        first = min(dated, key=version_date, default=None)
        notes.append(f"No version is recorded as in force on {day.isoformat()}."
                     + (f" The first dated one is {_name(first)}." if first else ""))
    elif found.history_unknown:
        notes.append(f"The filing history of {_name(found)} hasn't been checked.")
    for version in versions:
        if version.version_number <= number:
            continue
        dated = version_date(version)
        if replaces(version) and dated is None:
            notes.append(f"v{version.version_number} has no date, so it may already have been in force.")
        elif version.status == Status.WITHDRAWN and not is_addition(version) and (dated is None or dated <= day):
            notes.append(f"{_name(version)} is marked withdrawn. The date it was withdrawn isn't recorded, so it may "
                         "still have been in force.")
    if any(ev.event_date is None and ending(found, versions, [ev]) for ev in events) and ended is None:
        notes.append("This document was later withdrawn, struck out or replaced, but the date isn't recorded, so that may "
                     "already have happened.")
    if hidden:
        notes.append("Another version of this document can't be opened in this case, so this answer may be incomplete.")
    return found, notes


def _headline(shown, state: InForce, operative_hidden: bool, told) -> str:
    key, operative = standing(shown, state), state.operative
    if key == "in_force":
        return "This is the version in force now."
    if key == "ended":
        return f"This document is no longer in force: it {told(state.ended)}. This was its last version."
    if key == "added" and not operative_hidden:
        return f"This supplement is in force. It is read together with {_name(operative)}."
    lead = {
        "replaced": "This is an earlier version.", "copy": "This is a copy of another version.",
        "returned": "The registry returned this version, so it never took effect.",
        "withdrawn": "This version is marked withdrawn.", "proposed": "This version isn't filed or in force.",
        "not_marked": "This version isn't marked as the current one.",
        "added": "This supplement is in force.", "added_before": "This supplement added to an earlier version.",
    }[key]
    if state.ended:
        return f"{lead} The document is no longer in force: it {told(state.ended)}."
    if operative is None:
        return f"{lead} No version is recorded as in force now."
    if operative_hidden:
        return f"{lead} Another version is in force now, but it can't be opened in this case."
    newer = "A newer version" if key == "replaced" else "Another version"
    return f"{lead} {newer}, {_name(operative)}, is in force now."


def _serialize_shown(paragraph, claims) -> dict:
    return {
        **_place(paragraph), "kind": paragraph.kind, "level": paragraph.level, "order": paragraph.order,
        "printed_text": paragraph.text, "corrected_text": paragraph.corrected_text or None,
        "source_label": paragraph.source_label, "page": paragraph.page, "page_end": paragraph.page_end,
        "anchor_id": paragraph.anchor_id, "claims": claims.get(paragraph.id, []),
        "state": None, "state_label": None, "checked": True, "now": [], "steps": [], "earlier": [],
    }


def _claims(proceeding, paragraphs) -> dict[int, list[dict]]:
    out: dict[int, list[dict]] = {}
    for link in ParagraphClaimLink.objects.filter(
        paragraph_id__in=[p.id for p in paragraphs], claim__proceeding=proceeding,
    ).select_related("claim").order_by("claim__local_id", "id"):
        out.setdefault(link.paragraph_id, []).append({
            "id": link.claim_id, "local_id": link.claim.local_id, "title": link.claim.title, "role": link.role,
            "role_label": link.get_role_display(),
        })
    return out


def _between(version, order, state: InForce) -> dict | None:
    """The dates a version was in force between, as far as they are recorded."""
    if version not in order:
        return None
    after = next(iter(order[order.index(version) + 1:]), None)
    if state.last is not None and version.id == state.last.id:
        return {"from": _iso(version_date(version)), "to": _iso(state.ended.event_date) if state.ended else None}
    return {"from": _iso(version_date(version)), "to": _iso(version_date(after)) if after else None}


def _unshown_changes(shown, order, events, day) -> list[str]:
    """Oral amendments and partial strikings while a version was in force, which its wording doesn't show."""
    after = next(iter(order[order.index(shown) + 1:]), None) if shown in order else None
    words = {ProceduralEvent.Kind.AMENDED_ORALLY: "An oral amendment was granted",
             ProceduralEvent.Kind.STRUCK_IN_PART: "Part of this document was struck out"}
    out = []
    for event in in_part(shown, events, before=version_date(after) if after else None, day=day):
        about = f": {event.notes or event.title}".rstrip(".")
        when = f" on {event.event_date.isoformat()}" if event.event_date else " (no date recorded)"
        out.append(f"{words[event.event_kind]}{when}{about}. The wording below doesn't show it.")
    return out


def _short_correction(shown, order, paragraphs) -> str | None:
    """A correction that holds only a few paragraphs is probably a list of changes, not the whole document."""
    if shown.role != DocumentFamilyVersion.Role.CORRECTION or shown not in order or not order.index(shown):
        return None
    before = order[order.index(shown) - 1]
    mine, theirs = len(paragraphs.get(shown.id, ())), len(paragraphs.get(before.id, ()))
    if not mine or mine * 2 >= theirs:
        return None
    return (f"{_name(shown)} is recorded as a correction and has {mine} of the {theirs} paragraphs of {_name(before)}. If "
            f"it only lists the changes, set its kind to Supplement and make v{before.version_number} current again.")


def _replaced_documents(family, files) -> list[dict]:
    """The documents this one took the place of, e.g. two claims that were consolidated into it."""
    out = []
    for event in family.replacement_events.filter(event_kind=ProceduralEvent.Kind.REPLACED).select_related(
            "family").order_by("event_date", "id"):
        ids = list(event.family.versions.order_by().values_list("document_version_id", flat=True))
        if not ids or any(pk is None or pk in files for pk in ids):
            out.append({"id": event.family_id, "label": event.family.display_label, "date": _iso(event.event_date)})
    return out


def pleading_history(proceeding, family_id: int, *, version_id: int | None = None, paragraph_id: int | None = None,
                     on: date | None = None) -> dict:
    """One version of a document, picked by paragraph, version or date (in that order), against the one in force."""
    permitted = permitted_pleading_versions(proceeding).select_related(
        "family", "document_version__evidence_item").prefetch_related("events").order_by("version_number", "id")
    family = (DocumentFamily.objects.filter(proceeding=proceeding, id=family_id).select_related("doc_type")
              .prefetch_related(Prefetch("versions", queryset=permitted), Prefetch(
                  "events", queryset=ProceduralEvent.objects.select_related("replaced_by"))).first())
    versions = list(family.versions.all()) if family else []
    if not versions:
        raise Http404("Document not found in this proceeding.")
    every = list(DocumentFamilyVersion.objects.filter(family=family).prefetch_related("events"))
    hidden = len(every) - len(versions)

    paragraphs: dict[int, list] = {}
    for p in (permitted_pleading_paragraphs(proceeding).filter(family_version__family=family)
              .select_related("family_version").order_by("family_version_id", "order", "id")):
        paragraphs.setdefault(p.family_version_id, []).append(p)
    with_text = set(ParagraphAnchor.objects.filter(family_version__family=family)
                    .values_list("family_version_id", flat=True))
    by_id = {v.id: v for v in versions}
    for rows in paragraphs.values():
        for p in rows:  # one object per version, with its dates already read
            p.family_version = by_id[p.family_version_id]
    events = list(family.events.all())
    files = visible_document_ids(proceeding)

    def told(event) -> str:
        other = replacement(event, files)
        return sentence(event, other["label"] if other else None)

    state = in_force(every, with_text, events)
    operative = by_id.get(state.operative.id) if state.operative else None
    last = by_id.get(state.last.id) if state.last else None  # what the document said when it ended
    order = in_order(versions, last)

    notes: list[str] = []
    if paragraph_id is not None:
        shown = next((by_id[vid] for vid, rows in paragraphs.items() if any(p.id == paragraph_id for p in rows)), None)
        if shown is None:
            raise Http404("Paragraph not found in this document.")
    elif version_id is not None:
        shown = by_id.get(version_id)
        if shown is None:
            raise Http404("Version not found in this document.")
    elif on is not None:
        shown, notes = _on_date(family, versions, events, hidden, on, told)
    else:
        shown = last or (order or versions)[-1]

    out = {
        "family": {"id": family.id, "display_label": family.display_label, "doc_type": family.doc_type.name,
                   "branch": family.branch, "branch_label": family.get_branch_display()},
        "versions": [{
            **_brief(v), "date_kind_label": v.get_date_kind_display() if v.meaningful_date else None,
            "role_label": v.get_role_display(), "standing": standing(v, state),
            "standing_label": STANDING_LABELS[standing(v, state)], "in_force": _between(v, order, state),
            "paragraph_count": len(paragraphs.get(v.id, [])),
        } for v in versions],
        "on": _iso(on) if paragraph_id is None and version_id is None else None,
        "paragraph_id": paragraph_id, "shown": None, "operative": _brief(operative) if operative else None,
        "ended": {"kind": state.ended.event_kind, "date": _iso(state.ended.event_date), "text": told(state.ended),
                  "replaced_by": replacement(state.ended, files)} if state.ended else None,
        "replaces": _replaced_documents(family, files), "read_with": [],
        "headline": None, "notes": notes, "paragraphs": [], "added_since": [], "counts": {}, "unchecked": False,
    }
    if shown is None:
        return out

    copied = text_version(shown, every, with_text)
    source = by_id.get(copied.id, shown)
    if copied.id != shown.id and source.id == shown.id:
        notes.append("This copy has no paragraphs of its own, and the version it copies can't be opened in this case.")
    elif source.id != shown.id:
        notes.append(f"This copy has no paragraphs of its own. The wording shown is from {_name(source)}, "
                     "which it copies.")
    rows = paragraphs.get(source.id, [])
    document = shown.document_version
    out["shown"] = {
        **_brief(shown), "standing": standing(shown, state), "text_version_id": source.id,
        "evidence": {"label": document.evidence_item.label, "version": document.number} if document else None,
    }
    out["headline"] = _headline(shown, state, operative is None, told)
    by_day = on if paragraph_id is None and version_id is None else None
    open_events = [ev for ev in events if ev.family_version_id is None or ev.family_version_id in by_id]
    notes += _unshown_changes(shown, order, open_events, by_day)
    if correction := _short_correction(shown, order, paragraphs):
        notes.append(correction)
    beside = state.added if shown == state.last and by_day is None else additions(shown, every, events, by_day)
    out["read_with"] = [_brief(by_id[v.id]) for v in beside if v.id in by_id]
    if any(v.id not in by_id for v in beside):
        notes.append("A supplement to this version can't be opened in this case.")
    claims = _claims(proceeding, rows)
    out["paragraphs"] = shown_rows = [_serialize_shown(p, claims) for p in rows]
    if not rows:
        if copied.id == shown.id:
            notes.append("No paragraphs have been recorded for this version yet.")
        return out

    if is_addition(source):
        return out  # it adds to another version, so its paragraphs were never replaced by that version's
    comparable = last is not None and last.id != source.id and bool(paragraphs.get(last.id))
    if last is not None and last.id != source.id and not comparable:
        notes.append(f"No paragraphs have been recorded for {_name(last)}, so changes since can't be shown.")
    if comparable and hidden and on is None:
        notes.append("Another version of this document can't be opened in this case, so some steps may be missing.")
    path = order[: order.index(source) + 1] if source in order else [source]
    forward = comparable and source in order and last in order and order.index(last) > order.index(source)
    if forward:
        path = order[: order.index(last) + 1]
    # A version with no recorded paragraphs says nothing about them; passing through it would report all removed.
    path = [v for v in path if paragraphs.get(v.id)]
    lineage = Lineage(family, path, paragraphs, stops={source.id})
    # A version that never took effect, or that comes after the one in force, is compared with it directly.
    since = lineage if forward else Lineage(family, [source, last], paragraphs) if comparable else None

    for p, row in zip(rows, shown_rows, strict=True):
        row["earlier"] = [_step(s) for s in lineage.backward(p)]
        if since is None:
            continue
        steps, now = since.forward(p, last.id)
        became = state_of(p, steps, now)
        row.update(state=became, state_label=STATE_LABELS[became], steps=[_step(s) for s in steps],
                   now=[_place(q) for q in now], checked=all(s.checked for s in steps))
        if p.kind == ParagraphAnchor.Kind.PARAGRAPH:
            out["counts"][became] = out["counts"].get(became, 0) + 1
    if since is not None:
        reached = {q["id"] for row in shown_rows for q in row["now"]}
        for q in paragraphs[last.id]:
            if q.id in reached or q.kind != ParagraphAnchor.Kind.PARAGRAPH:
                continue
            steps = since.backward(q)
            first = steps[0].old.family_version if steps else q.family_version
            out["added_since"].append({
                **_place(q), "first_version_number": first.version_number, "first_date": _iso(version_date(first)),
                "steps": [_step(s) for s in steps],
            })
        out["counts"]["added"] = len(out["added_since"])
        out["unchecked"] = any(not row["checked"] for row in shown_rows)
        out["compared_with"] = _brief(last)
    return out
