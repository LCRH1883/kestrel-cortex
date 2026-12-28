"""A read-only chronology projection of pending, still-permitted fact suggestions."""

import re
from collections import defaultdict
from datetime import date

from django.db import transaction
from django.db.models import Prefetch

from caseorg_core.ai.services.mention_candidates import find_dates
from caseorg_core.chats.services.case_scope import out_blocks
from caseorg_core.chronology.models import EventAccount
from caseorg_core.chronology.services import View, visible_events
from caseorg_core.citations.services import verify_anchor
from caseorg_core.review import policy
from caseorg_core.transcripts import places

from ..models import GraphSuggestion
from . import fact_grounding as grounding, suggestions, timeline_discovery, timeline_language, timeline_titles
from .common import AnalysisError, check_revision
from .evidence_matching import _references
from .origins import partition_sources
from .timeline import placement

LIMIT = 120
_ISO_DATETIME = re.compile(r"^(\d{4}-\d{2}-\d{2})[T ]\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:\d{2})?$")
_YEAR_ONLY = re.compile(r"^([1-9]\d{3})년?$")
_QUALIFIED_EN = re.compile(r"^(before|after|about|around)\s+(.+)$", re.I)
_QUALIFIED_KO = re.compile(r"^(.+?)\s*(이전|이후|경|쯤|무렵)$")


def source_date(written: str) -> dict:
    text = written.strip()
    match = next((m for m in find_dates(text) if m.start == 0 and m.end == len(text)), None)
    readings = list(match.readings) if match else []
    if match and len(readings) == 1 and match.precision in ("day", "month"):
        return {"written": written, "precision": match.precision, "sort": readings[0], "readings": readings}
    if dt := _ISO_DATETIME.fullmatch(text):
        try:
            iso = date.fromisoformat(dt[1]).isoformat()
        except ValueError:
            iso = None
        if iso:
            return {"written": written, "precision": "day", "sort": iso, "readings": [iso]}
    if yr := _YEAR_ONLY.fullmatch(text):
        iso = f"{yr[1]}-01-01"
        return {"written": written, "precision": "year", "sort": iso, "readings": [yr[1]]}
    periods = [p for s, e, p in timeline_language.calendar_periods(text) if s == 0 and e == len(text)]
    if len(periods) == 1 and periods[0].get("precision") != "unknown" and periods[0].get("date_start"):
        period = periods[0]
        return {
            "written": written,
            "precision": period["precision"],
            "sort": period["date_start"],
            "readings": [period["date_start"]],
            **({"date_end": period["date_end"]} if period.get("date_end") else {}),
            **({"range_meaning": period["range_meaning"]} if period.get("range_meaning") else {}),
        }
    qual = _QUALIFIED_EN.fullmatch(text)
    if qual:
        inner = source_date(qual[2])
        if inner["readings"]:
            word = "about" if qual[1].lower() == "around" else qual[1].lower()
            return {"written": written, "precision": "unplaced", "sort": None,
                    "readings": inner["readings"], "date_qualifier": word}
    ko_qual = _QUALIFIED_KO.fullmatch(text)
    if ko_qual:
        inner = source_date(ko_qual[1])
        if inner["readings"]:
            word = {"이전": "before", "이후": "after"}.get(ko_qual[2], "about")
            return {"written": written, "precision": "unplaced", "sort": None,
                    "readings": inner["readings"], "date_qualifier": word}
    return {"written": written, "precision": "unplaced", "sort": None, "readings": readings}


@transaction.atomic
def propose_chronology(proceeding, user, local_id: str, *, revision: int, event=None, description=None):
    original = suggestions.suggestion_or_404(proceeding, local_id, lock=True)
    check_revision(original, revision)
    fact = suggestions.fact_payload(original, suggestions.ReadContext(proceeding, user))
    if original.kind != GraphSuggestion.Kind.PROPOSITION or original.status != GraphSuggestion.Status.PROPOSED or not fact:
        raise AnalysisError("This fact proposal is not available for chronology review.", 409, "fact_unavailable")
    if fact["kind"] != grounding.Kind.REPORTED_EVENT or fact["stance"] != grounding.Stance.REPORTED:
        raise AnalysisError("Only reported occurrences can be proposed as events or date assertions.")
    written = fact["fields"].get("date", "")
    if event and not written:
        raise AnalysisError("This passage did not supply a date to review.")
    if len(written) > suggestions.CAP_DATE_TEXT:
        raise AnalysisError("The date wording is too long to propose. Check the source.")
    inferred = source_date(written)
    precision = inferred["precision"]
    sort = inferred["sort"]
    date = {"precision": precision if sort else "unknown", "date_text": written}
    if sort:
        date["date_start"] = f"{sort}-01" if precision == "month" and len(sort) == 7 else sort
    if inferred.get("date_end"):
        date["date_end"] = inferred["date_end"]
    if inferred.get("range_meaning"):
        date["range_meaning"] = inferred["range_meaning"]
    if inferred.get("date_qualifier"):
        date["date_qualifier"] = inferred["date_qualifier"]
    payload = {"event": f"event:{event}", "date_text": written} if event else {"description": description}
    candidate = {
        "kind": GraphSuggestion.Kind.DATE_ASSERTION if event else GraphSuggestion.Kind.EVENT,
        "payload": {**payload, "date": date},
        "rationale": "Check whether this dated account refers to the event. Accepting is not a finding.",
        "citations": suggestions._citations_in(original),
        "idempotency_key": f"{original.idempotency_key}:{event or 'event'}",
    }
    if event and not visible_events(proceeding).filter(pk=event).exists():
        raise suggestions.not_found()
    made, _ = suggestions.propose(
        proceeding, user, candidate, origin=original.origin, rule=grounding.SCHEMA,
        provider_name=original.provider_name, model_id=original.model_id, run_id=original.run_id,
        destination=original.destination, fact=original.payload["fact"],
    )
    if not made.citations_ok:
        raise AnalysisError("The original fact passage is no longer available.", 409, "fact_source_pinned")
    return made


def _comparison(fact, date, references):
    """Only suggest comparisons between visible, dated accounts with matching explicit wording."""
    fields = fact["fields"]
    actor = fields.get("actor", "").strip().casefold()
    if (fact["kind"] != "reported_event" or fact["stance"] not in ("reported", "denied")
            or date["precision"] != "day" or not actor or fields.get("condition") or len(references) > 1
            or actor in {"i", "we", "you", "he", "she", "they", "it", "나", "저", "나는", "제가", "우리"}):
        return None
    action = fields["action"].strip().casefold()
    # Restrict comparison to the same literal predicate after removing a negated auxiliary.
    action = re.sub(r"^(?:did(?: not)?|didn['’]t|never) ", "", action)
    action = re.sub(r"^(was|were|is|are|has|had|have) not ", r"\1 ", action)
    action = re.sub(r"하지 않았(?:다|어|어요|습니다)$", "했다", action)
    if not action:
        return None
    return (date["sort"], actor, action, fields.get("recipient", ""), fields.get("amount", ""), references)


def _interval(precision, start, end=None, meaning=""):
    if start is None:
        return None
    try:
        position = placement({"precision": precision, "date_start": start, "date_end": end, "range_meaning": meaning})
    except (OverflowError, ValueError):
        return None
    return position["_lo"], position["_hi"]


def _possible_event_keys(view, event):
    """Use an event's manual description or the wording and dates of its permitted accounts."""
    description_refs = _references(event.description)
    if len(description_refs) > 1:
        return
    accounts = event.accounts.all()
    if not accounts:
        bounds = _interval(event.precision, event.date_start, event.date_end, event.range_meaning)
        if bounds:
            yield bounds, description_refs, _plain_text(event.description)
        return
    for account in accounts:
        if not view.account_visible(account):
            continue
        anchor = account.evidence_use.anchor if account.evidence_use_id else account.anchor
        if anchor and anchor.version.kind == anchor.version.Kind.CHAT:
            blocks = [part.get("block_id") for part in anchor.segments]
            if not blocks or None in blocks or out_blocks(view.proceeding, blocks, version_ids=[anchor.version_id]):
                continue
        text = account.wording or (anchor.quote if anchor else event.description)
        refs = _references(text)
        if anchor:
            refs = refs.union(_references(anchor.quote))
        if len(refs) > 1 or (description_refs and description_refs != refs):
            continue
        bounds = _interval(account.precision, account.date_start, account.date_end, account.range_meaning)
        if bounds:
            yield bounds, refs, _plain_text(text)


def _plain_text(text):
    return " ".join(text.casefold().split()).strip(".!? ")


def _attach_duplicates(proceeding, searches):
    if not searches:
        return
    view = View(proceeding)
    accounts = EventAccount.objects.select_related(
        "anchor__version", "evidence_use__anchor__version",
    )
    events = visible_events(proceeding).prefetch_related(Prefetch("accounts", queryset=accounts)).order_by("date_start", "id")
    for event in events.iterator(chunk_size=80):
        keys = list(_possible_event_keys(view, event))
        remaining = []
        for row, (lo, hi), references, original in searches:
            if any(
                other_lo < hi and lo < other_hi and (refs == references if references else not refs and text == original)
                for (other_lo, other_hi), refs, text in keys
            ):
                row["possible_duplicates"].append({"id": event.id, "label": suggestions.short(event.description)})
            if len(row["possible_duplicates"]) < 3:
                remaining.append((row, (lo, hi), references, original))
        if not remaining:
            break
        searches = remaining


def _discovered_row(proposal, ctx, events):
    payload = proposal.payload
    citation = proposal.citations.all()[0]
    action = payload.get("description") or payload.get("text") or citation.anchor.quote
    label, separator, passage = action.partition(": ")
    if separator and label.startswith("Source "):
        action = passage
    else:
        label = "Reported date"
    written = payload.get("date") or {}
    precision = written.get("precision", "unknown")
    sort = written.get("date_start")
    # Boundaries and qualified dates do not represent a single occurrence.
    if written.get("date_qualifier") or written.get("date_end") or precision not in ("day", "month"):
        precision, sort = "unplaced", None
    if precision == "month" and sort:
        sort = sort[:7]
    event = ctx.r.resolve(payload.get("event"), ("event",)) if payload.get("event") else None
    if event:
        label = "Date account for an existing event"
    matches = [event.obj] if event else []
    if proposal.kind == GraphSuggestion.Kind.EVENT_RELATION:
        label = "Reported event order"
        matches = [resolved.obj for field in ("from_event", "to_event")
                   if (resolved := ctx.r.resolve(payload.get(field), ("event",)))]
    elif proposal.kind == GraphSuggestion.Kind.PROPOSITION:
        label = "Statement for review"
    elif not event and label.startswith("Source mentions a date"):
        matches = timeline_discovery.possible_event_candidates(events, citation.anchor.quote)[:3]
    return {
        "id": proposal.local_id, "label": label, "kind": proposal.kind, "action": action,
        "title": timeline_titles.suggestion_title(proposal),
        "date": {"written": written.get("date_text", ""), "precision": precision, "sort": sort, "readings": []},
        "attribution": f"Source {citation.anchor.version.evidence_item.label}",
        "possible_duplicates": [{"id": obj.pk, "label": suggestions.short(obj.description)} for obj in matches],
    }


def _cluster_member(row, proposal, ctx, *, fact=None):
    """Keep the evidence and match qualifiers for one currently visible pending account."""
    citation = next(iter(proposal.citations.all()), None)
    if citation is None or not ctx.citation_visible(citation):
        return None
    anchor = citation.anchor
    if verify_anchor(anchor)["status"] != "resolved" or not policy.decide(
        ctx.r.user, ctx.proceeding, version=anchor.version, destination=policy.UI,
    ).allowed:
        return None
    refs = _references(anchor.quote)
    if len(refs) > 1:
        return None
    item = anchor.version.evidence_item
    source = {"label": item.label, "quote": anchor.quote[:500],
              "quote_truncated": len(anchor.quote) > 500,
              "href": suggestions.reader_href(ctx.proceeding.code, anchor)}
    target = None
    actor = recipient = amount = ""
    if fact:
        fields = fact["fields"]
        if (fact["kind"] != grounding.Kind.REPORTED_EVENT or fact["stance"] not in ("reported", "denied")
                or fields.get("condition")):
            return None
        stance = fact["stance"]
        actor, recipient, amount = (_plain_text(fields.get(key, "")) for key in ("actor", "recipient", "amount"))
        if not actor or actor in {"i", "we", "he", "she", "they", "it", "you", "나", "저", "우리"}:
            return None
        action = _plain_text(fields["action"])
        action = re.sub(r"^(?:did(?: not)?|didn['’]t|never) ", "", action)
        action = re.sub(r"^(was|were|is|are|has|had|have) not ", r"\1 ", action)
        action = re.sub(r"하지 않았(?:다|어|어요|습니다)$", "했다", action)
        start = row["date"]["sort"]
        precision = row["date"]["precision"]
        bounds = _interval(precision, date.fromisoformat(start + "-01" if precision == "month" else start)) if start else None
    else:
        dated = proposal.payload.get("date") or {}
        if proposal.kind == GraphSuggestion.Kind.DATE_ASSERTION:
            target = proposal.payload.get("event")
        elif proposal.kind != GraphSuggestion.Kind.EVENT or not proposal.payload.get("description", "").startswith(
            ("Source mentions a date:", "Source reports a relative date:", "Source mentions a date range:"),
        ):
            return None
        stance = "reported"
        action = timeline_discovery._event_words(anchor.quote)
        start, end = (date.fromisoformat(dated[key]) if dated.get(key) else None for key in ("date_start", "date_end"))
        bounds = _interval(dated.get("precision"), start, end, dated.get("range_meaning")) if not dated.get("date_qualifier") else None
    if not action or (not bounds and not target and not refs):
        return None
    return {"id": row["id"], "source": source, "anchor": anchor, "item": item.pk, "blob": anchor.version.blob_id,
            "parent": item.copied_from_id, "action": action, "actor": actor, "recipient": recipient,
            "amount": amount, "refs": refs, "target": target, "bounds": bounds, "stance": stance}


def _add_words(members):
    """A transcript's lines as a screen shows them, looked up together. Matching keeps using the stored quote."""
    found = places.words_of([member["anchor"] for member in members])
    for member in members:
        if words := found.get(member["anchor"].pk):
            member["source"].update(words=words[:500], words_truncated=len(words) > 500)


def _relation(a, b):
    if any(a[field] and b[field] and a[field] != b[field] for field in ("actor", "recipient", "amount")):
        return None
    target = a["target"] and a["target"] == b["target"]
    if a["target"] and b["target"] and not target:
        return None
    if a["refs"] and b["refs"] and a["refs"] != b["refs"]:
        return None
    reference = bool(a["refs"] and a["refs"] == b["refs"])
    same_action = a["action"] == b["action"]
    if reference and not same_action:
        left, right = set(a["action"].split()), set(b["action"].split())
        same_action = len(left & right) >= 3 and len(left & right) / len(left | right) >= .75
    if not target and (not same_action or (not reference and a["actor"] != b["actor"])):
        return None
    if a["bounds"] and b["bounds"]:
        overlap = a["bounds"][0] < b["bounds"][1] and b["bounds"][0] < a["bounds"][1]
        if not overlap:
            return "conflict" if target or reference else None
    elif not (target or reference):
        return None
    if a["stance"] != b["stance"]:
        return "conflict"
    return "corroboration" if a["bounds"] and b["bounds"] else "related"


def _origin_lookup(members, index):
    rows = [(m["item"], m["blob"], None) for m in members]
    parents = {m["item"]: m["parent"] for m in members}
    keys = partition_sources(rows, index.reviewed_of, parents)
    return {m["id"]: keys[m["item"]] for m in members}


def _clusters(members, origins_by_id):
    groups = []
    for member in members:
        for group in groups:
            # Complete links avoid joining A and C just because both resemble B.
            if all(_relation(member, previous) for previous in group):
                group.append(member)
                break
        else:
            groups.append([member])
    result = []
    for group in groups:
        origins = {origins_by_id[member["id"]] for member in group}
        if len(origins) < 2:
            continue
        accounts = []
        classifications = set()
        represented = set()
        for member in group:
            origin = origins_by_id[member["id"]]
            key = (origin, member["stance"], member["bounds"])
            if key in represented:
                continue
            represented.add(key)
            relations = {_relation(member, other) for other in group if origins_by_id[other["id"]] != origin}
            classifications.update(relations)
            accounts.append({"id": member["id"], "source": member["source"], "relations": sorted(relations - {None})})
        result.append({"id": accounts[0]["id"], "source_count": len(origins), "accounts": accounts,
                       "has_conflict": "conflict" in classifications, "has_corroboration": "corroboration" in classifications})
    return result


def pending(proceeding, user) -> dict:
    qs = GraphSuggestion.objects.filter(proceeding=proceeding, rule=grounding.SCHEMA,
                                        status__in=suggestions.OPEN, kind=GraphSuggestion.Kind.PROPOSITION)
    ctx = suggestions.ReadContext(proceeding, user)
    items = []
    comparisons = defaultdict(list)
    cluster_members = []
    searches = []
    limited = False
    recent = qs.prefetch_related("citations__anchor__version__evidence_item")
    for proposal in recent.iterator(chunk_size=80):
        fact = suggestions.fact_payload(proposal, ctx)
        if fact is None:
            continue
        if len(items) >= LIMIT:
            limited = True
            break
        fields = fact["fields"]
        written = source_date(fields.get("deadline" if fact["kind"] == grounding.Kind.DEADLINE else "date", ""))
        row = {"id": proposal.local_id, "label": grounding.review_label(fact), "kind": fact["kind"],
               "action": fields["action"], "date": written,
               "attribution": fields.get("attribution", ""), "possible_duplicates": []}
        items.append(row)
        if member := _cluster_member(row, proposal, ctx, fact=fact):
            cluster_members.append(member)
        original = proposal.citations.all()[0].anchor.quote
        references = frozenset(_references(original))

        key = _comparison(fact, written, references)
        if key:
            comparisons[key].append((row, fact["stance"]))
        if (written["sort"] and len(references) <= 1 and fact["kind"] == grounding.Kind.REPORTED_EVENT
                and fact["stance"] in (grounding.Stance.REPORTED, grounding.Stance.ALLEGED) and not fields.get("condition")):
            start = date.fromisoformat(written["sort"] + "-01" if written["precision"] == "month" else written["sort"])
            bounds = _interval(written["precision"], start)
            if bounds:
                searches.append((row, bounds, references, _plain_text(original)))

    _attach_duplicates(proceeding, searches)
    discoveries = GraphSuggestion.objects.filter(
        proceeding=proceeding, rule=timeline_discovery.RULE, status__in=suggestions.OPEN,
    ).select_related("proceeding").prefetch_related("citations__anchor__version__evidence_item")
    events = list(visible_events(proceeding).order_by("-pk")[:250]) if discoveries.exists() else []
    for proposal in discoveries.iterator(chunk_size=40):
        if not timeline_discovery.available(proposal, user):
            continue
        if len(items) >= LIMIT:
            limited = True
            break
        row = _discovered_row(proposal, ctx, events)
        items.append(row)
        if member := _cluster_member(row, proposal, ctx):
            cluster_members.append(member)
    _add_words(cluster_members)
    origins = _origin_lookup(cluster_members, ctx.origins) if cluster_members else {}
    # Never persist these links. Removing access to either source removes the comparison.
    for group in comparisons.values():
        for row, stance in group:
            seen = {origins.get(row["id"])}
            conflicts = []
            for other, value in group:
                origin = origins.get(other["id"])
                if value != stance and origin is not None and origin not in seen:
                    conflicts.append(other["id"])
                    seen.add(origin)
            row["possible_conflicts"] = conflicts[:3]
    items.sort(key=lambda row: (row["date"]["sort"] is None, row["date"]["sort"] or "", row["id"]))
    return {"results": items, "limited": limited, "groups": _clusters(cluster_members, origins)}
