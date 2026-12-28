"""Authorities: create, list, attach pinpoints to arguments/claims; scope every evidence link.

Authorities and pinpoints are shared across proceedings. What is returned for
one proceeding is filtered here:
- the imported copy (evidence_item) is only named where it is permitted;
- an anchored pinpoint only returns its anchor and quotation where the anchored
  version is permitted; otherwise the proposition (the user's own words) stays,
  and the payload says the source is not available here;
- uses (where a pinpoint is pinned) are only those of the proceeding asked for;
- case notes (AuthorityNote) are only those of the proceeding asked for, in
  payloads, counts and search alike.

CanLII fields are read offline (canlii_links); nothing here contacts CanLII.
"""

from __future__ import annotations

from django.db import IntegrityError, transaction
from django.db.models import Q, QuerySet

from caseorg_legal.arguments.models import Argument
from caseorg_legal.arguments.sources import SourceScope
from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.models import EvidenceItem
from caseorg_core.extraction.pdf import normalize_for_search

from . import canlii_links
from .models import Authority, AuthorityNote, AuthorityPinpoint, PinpointUse


class AuthorityError(Exception):
    def __init__(self, message: str, status: int = 400, existing_id: int | None = None):
        super().__init__(message)
        self.status = status
        self.existing_id = existing_id


# ------------------------------------------------------------------ payloads


def authority_summary(authority: Authority, sc: SourceScope) -> dict:
    item = authority.evidence_item
    copy = None
    if item is not None and sc.item_visible(item.id):
        copy = {"label": item.label, "title": item.title}
    return {
        "id": authority.id,
        "style_of_cause": authority.style_of_cause,
        "neutral_citation": authority.neutral_citation,
        "reporter_citation": authority.reporter_citation,
        "citation": authority.citation,
        "court": authority.court,
        "year": authority.year,
        "jurisdiction": authority.jurisdiction,
        "url": authority.url,
        "copy": copy,
        "copy_hidden": item is not None and copy is None,
        "notes": authority.notes,
        "source": authority.source,
        "canlii_db": authority.canlii_db,
        "canlii_case_id": authority.canlii_case_id,
        "decision_date": authority.decision_date.isoformat() if authority.decision_date else None,
        "docket_number": authority.docket_number,
        "language": authority.language,
        **canlii_link_fields(authority),
        "treatment": treatment_summary(authority, sc),
    }


def treatment_summary(authority: Authority, sc: SourceScope) -> dict:
    """Latest treatment check counts (research app). Loaded once per scope in two queries, then reused."""
    cache = getattr(sc, "_treatment_summaries", None)
    if cache is None:
        from caseorg_legal.research import treatment

        cache = treatment.summaries()
        sc._treatment_summaries = cache
    from caseorg_legal.research.treatment import EMPTY_SUMMARY

    return dict(cache.get(authority.id, EMPTY_SUMMARY))


def canlii_link_fields(authority: Authority) -> dict:
    """Links the user's browser may open; built offline, never fetched by the server."""
    lang = authority.language or "en"
    url, derived = canlii_links._clean_canlii_url(authority.url) or "", False
    if not url:
        url = canlii_links.derived_case_url(authority.canlii_db, authority.canlii_case_id, authority.year, lang)
        derived = bool(url)
    query = authority.neutral_citation or authority.style_of_cause
    return {
        "canlii_url": url,
        "canlii_url_derived": derived,
        "canlii_search_url": canlii_links.search_url(query, lang),
    }


def note_payload(note: AuthorityNote) -> dict:
    return {
        "id": note.id,
        "body": note.body,
        "author": note.created_by.get_username(),
        "created_at": note.created_at.isoformat(),
        "updated_at": note.updated_at.isoformat(),
    }


def pinpoint_payload(pin: AuthorityPinpoint, sc: SourceScope) -> dict:
    anchor = pin.anchor
    visible = anchor is None or sc.anchor_visible(anchor)
    source = None
    if anchor is not None and visible:
        source = {
            "anchor_id": anchor.id,
            "label": anchor.version.evidence_item.label,
            "version": anchor.version.number,
            "page_start": anchor.page_start,
            "page_end": anchor.page_end,
            "quote": anchor.quote or anchor.description,
        }
    return {
        "id": pin.id,
        "authority_id": pin.authority_id,
        "kind": pin.kind,
        "start": pin.start,
        "end": pin.end,
        "label": pin.label,
        "proposition": pin.proposition,
        # A quotation taken from a copy that is not permitted here is withheld with it.
        "quote": pin.quote if visible else "",
        "source": source,
        "source_hidden": not visible,
        "verified_on": pin.verified_on,
        "treatment_checked_on": pin.treatment_checked_on,
    }


def use_payload(use: PinpointUse, sc: SourceScope) -> dict:
    pin = use.pinpoint
    claim = use.claim or (use.argument.claim if use.argument else None)
    return {
        "id": use.id,
        "role": use.role,
        "role_label": use.get_role_display(),
        "note": use.note,
        "claim": claim.local_id if claim else None,
        "claim_title": claim.title if claim else None,
        "argument": (
            {"id": use.argument.id, "title": use.argument.title, "side": use.argument.side}
            if use.argument else None
        ),
        "element": {"id": use.element_id, "label": use.element.label} if use.element_id else None,
        "inference": (
            {"id": use.inference_id, "local_id": use.inference.local_id} if use.inference_id else None
        ),
        "pinpoint": pinpoint_payload(pin, sc),
        "authority": authority_summary(pin.authority, sc),
    }


def _uses_qs(proceeding: Proceeding) -> QuerySet[PinpointUse]:
    return (
        PinpointUse.objects.filter(proceeding=proceeding)
        .select_related(
            "claim", "argument__claim", "element", "inference", "pinpoint__authority__evidence_item",
            "pinpoint__anchor__version__evidence_item",
        )
    )


def uses_for_claim(proceeding: Proceeding, claim: ClaimIssue, sc: SourceScope | None = None) -> list[dict]:
    """Pinpoints pinned to the claim directly or to one of its arguments, in this proceeding."""
    sc = sc or SourceScope(proceeding)
    qs = _uses_qs(proceeding).filter(Q(claim=claim) | Q(argument__claim=claim))
    return [use_payload(u, sc) for u in qs]


def uses_for_argument(proceeding: Proceeding, argument: Argument, sc: SourceScope) -> list[dict]:
    return [use_payload(u, sc) for u in _uses_qs(proceeding).filter(argument=argument)]


def authority_detail(authority: Authority, proceeding: Proceeding) -> dict:
    sc = SourceScope(proceeding)
    pins = list(authority.pinpoints.select_related("anchor__version__evidence_item"))
    uses = _uses_qs(proceeding).filter(pinpoint__authority=authority)
    by_pin: dict[int, list[dict]] = {}
    for u in uses:
        by_pin.setdefault(u.pinpoint_id, []).append(use_payload(u, sc))
    out = authority_summary(authority, sc)
    out["pinpoints"] = [{**pinpoint_payload(p, sc), "uses": by_pin.get(p.id, [])} for p in pins]
    out["use_count"] = sum(len(v) for v in by_pin.values())
    notes = AuthorityNote.objects.filter(proceeding=proceeding, authority=authority).select_related("created_by")
    out["case_notes"] = [note_payload(n) for n in notes]
    return out


def list_authorities(proceeding: Proceeding, query: str = "", *, include_notes: bool = True) -> list[dict]:
    sc = SourceScope(proceeding)
    qs = Authority.objects.select_related("evidence_item").prefetch_related(
        "pinpoints__anchor__version__evidence_item"
    )
    counts: dict[int, int] = {}
    for authority_id in PinpointUse.objects.filter(proceeding=proceeding).values_list(
        "pinpoint__authority_id", flat=True
    ):
        counts[authority_id] = counts.get(authority_id, 0) + 1
    case_notes = _case_notes_by_authority(proceeding)
    tokens = normalize_for_search(query).split()
    out = []
    for a in qs:
        notes = case_notes.get(a.id, [])
        if tokens and not _matches(_authority_text(a, sc, notes, include_notes=include_notes), tokens):
            continue
        row = authority_summary(a, sc)
        row["pinpoint_count"] = len(a.pinpoints.all())
        row["use_count"] = counts.get(a.id, 0)
        row["case_note_count"] = len(notes)
        out.append(row)
    return out


def _case_notes_by_authority(proceeding: Proceeding) -> dict[int, list[str]]:
    """This proceeding's case-note bodies by authority id (never another proceeding's)."""
    out: dict[int, list[str]] = {}
    for authority_id, body in AuthorityNote.objects.filter(proceeding=proceeding).values_list("authority_id", "body"):
        out.setdefault(authority_id, []).append(body)
    return out


def _authority_text(a: Authority, sc: SourceScope, case_notes: list[str] = (), *, include_notes: bool = True) -> str:
    """Searchable text of an authority: quotes visible here and this proceeding's case notes only."""
    parts = [a.style_of_cause, a.neutral_citation, a.reporter_citation, a.court, a.jurisdiction,
             str(a.year or ""), a.docket_number]
    if include_notes:
        parts.append(a.notes)
        parts.extend(case_notes)
    for p in a.pinpoints.all():
        parts.append(p.proposition)
        if p.anchor is None or sc.anchor_visible(p.anchor):
            parts.append(p.quote)
    return normalize_for_search(" ".join(x for x in parts if x))


def _matches(text: str, tokens: list[str]) -> bool:
    return all(t in text for t in tokens)


# ------------------------------------------------------------------ writes


def _copy_in_scope(proceeding: Proceeding, label: str | None) -> EvidenceItem | None:
    if not label:
        return None
    from caseorg_core.documents import scope

    item = scope.named_item(proceeding, label)
    if item is None:
        raise AuthorityError("No such evidence in this proceeding.", 404)
    return item


def find_existing(*, neutral_citation: str = "", canlii_db: str = "", canlii_case_id: str = "",
                  exclude_id: int | None = None) -> Authority | None:
    """An authority already saved with the same CanLII ids or neutral citation."""
    cond = Q()
    if canlii_case_id:
        cond |= Q(canlii_db=canlii_db, canlii_case_id=canlii_case_id)
    if neutral_citation:
        cond |= Q(neutral_citation__iexact=neutral_citation)
    if not cond:
        return None
    qs = Authority.objects.filter(cond)
    if exclude_id is not None:
        qs = qs.exclude(id=exclude_id)
    return qs.order_by("id").first()


def _refuse_duplicate(authority: Authority | None, *, neutral_citation: str, canlii_db: str, canlii_case_id: str):
    existing = find_existing(
        neutral_citation=neutral_citation, canlii_db=canlii_db, canlii_case_id=canlii_case_id,
        exclude_id=authority.id if authority is not None else None,
    )
    if existing is not None:
        raise AuthorityError(f"This decision is already saved as {existing.citation}.", 409, existing.id)


def _duplicate_error(**keys) -> AuthorityError:
    existing = find_existing(**keys)
    return AuthorityError("An authority with that citation already exists.", 409,
                          existing.id if existing else None)


def validate_authority_url(url: str | None) -> str:
    """Allow blank or an http(s) URL without whitespace or control characters."""
    cleaned = (url or "").strip()
    if not cleaned:
        return ""
    if any(ch.isspace() or ord(ch) < 32 for ch in cleaned):
        raise AuthorityError("URL must not contain spaces or control characters.", 400)
    from urllib.parse import urlsplit

    try:
        parts = urlsplit(cleaned)
        _ = parts.port  # urlsplit defers port validation
    except ValueError as exc:
        raise AuthorityError("Check the URL host and port.", 400) from exc
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        raise AuthorityError("URL must start with http:// or https://.", 400)
    return cleaned


def create_authority(*, proceeding: Proceeding, user, data: dict) -> Authority:
    if "url" in data:
        data["url"] = validate_authority_url(data.get("url"))
    item = _copy_in_scope(proceeding, data.pop("evidence_label", None))
    keys = {k: data.get(k, "") for k in ("neutral_citation", "canlii_db", "canlii_case_id")}
    _refuse_duplicate(None, **keys)
    try:
        with transaction.atomic():
            return Authority.objects.create(**data, evidence_item=item, created_by=user)
    except IntegrityError as exc:
        raise _duplicate_error(**keys) from exc


def update_authority(*, authority: Authority, proceeding: Proceeding, data: dict) -> Authority:
    if "url" in data:
        data["url"] = validate_authority_url(data.get("url"))
    if "evidence_label" in data:
        label = data.pop("evidence_label")
        item = _copy_in_scope(proceeding, label) if label else None
        if item != authority.evidence_item and authority.pinpoints.filter(anchor__isnull=False).exists():
            current = authority.evidence_item
            here = current is not None and SourceScope(proceeding).item_visible(current.id)
            raise AuthorityError(
                "Pinpoints cite passages in the current copy. "
                + (f"Use Replace file on {current.label} instead." if here else "It cannot be exchanged for another."), 409)
        authority.evidence_item = item
    for k, v in data.items():
        setattr(authority, k, v)
    keys = {k: getattr(authority, k) for k in ("neutral_citation", "canlii_db", "canlii_case_id")}
    _refuse_duplicate(authority, **keys)
    try:
        with transaction.atomic():
            authority.save()
    except IntegrityError as exc:
        raise _duplicate_error(**keys, exclude_id=authority.id) from exc
    return authority


def parse_reference_for(proceeding: Proceeding, text: str) -> dict:
    """Offline parse of pasted text, plus the authority already saved for it (shown for this proceeding)."""
    out = canlii_links.parse_reference(text)
    f = out["fields"]
    existing = find_existing(neutral_citation=f["neutral_citation"], canlii_db=f["canlii_db"],
                             canlii_case_id=f["canlii_case_id"])
    out["existing"] = authority_summary(existing, SourceScope(proceeding)) if existing else None
    return out


# ------------------------------------------------------------------ capture ("Send to Case Organizer")


def capture_preview(proceeding: Proceeding, *, url: str, title: str, selection: str) -> dict:
    """Read the captured address, title and selection offline; nothing is fetched or saved."""
    from . import capture

    out = capture.read_capture(url, title, selection)
    f = out["reference"]["fields"]
    existing = find_existing(neutral_citation=f["neutral_citation"], canlii_db=f["canlii_db"],
                             canlii_case_id=f["canlii_case_id"])
    if existing is None and out["reference"]["kind"] == "canlii_url" and "canlii" in f["canlii_case_id"]:
        # A CanLII-numbered address: the page title may still carry the neutral citation.
        from_title = canlii_links.parse_reference(capture.clean_text(title, capture.MAX_TITLE))["fields"]
        existing = find_existing(neutral_citation=from_title["neutral_citation"])
    out["existing"] = authority_summary(existing, SourceScope(proceeding)) if existing else None
    return out


def capture(
    *, proceeding: Proceeding, user, authority: Authority | None = None, authority_data: dict | None = None,
    pinpoint_data: dict | None = None, case_note: str = "", claim: ClaimIssue | None = None,
    argument: Argument | None = None, role: str = PinpointUse.Role.SUPPORTING,
) -> tuple[Authority, AuthorityPinpoint | None, PinpointUse | None]:
    """Save a captured passage in one go: authority (existing or new), pinpoint, case note, use. All or nothing."""
    if authority is None and authority_data is None:
        raise AuthorityError("Choose an existing authority or fill in the case details.")
    if (claim is not None or argument is not None) and pinpoint_data is None:
        raise AuthorityError("Add the paragraph and what it stands for before pinning it to an argument.")
    with transaction.atomic():
        if authority is None:
            authority = create_authority(proceeding=proceeding, user=user, data=dict(authority_data))
        pin = use = None
        if pinpoint_data is not None:
            pin = create_pinpoint(proceeding=proceeding, authority=authority, user=user, data=dict(pinpoint_data))
        if case_note.strip():
            create_note(proceeding=proceeding, authority=authority, user=user, body=case_note.strip())
        if pin is not None and (claim is not None or argument is not None):
            use = attach_pinpoint(proceeding=proceeding, pinpoint=pin, user=user, claim=claim, argument=argument,
                                  role=role)
    return authority, pin, use


# ------------------------------------------------------------------ case notes (one proceeding each)


def create_note(*, proceeding: Proceeding, authority: Authority, user, body: str) -> AuthorityNote:
    return AuthorityNote.objects.create(proceeding=proceeding, authority=authority, body=body, created_by=user)


def note_in_scope(proceeding: Proceeding, note_id: int) -> AuthorityNote:
    note = AuthorityNote.objects.select_related("authority").filter(id=note_id, proceeding=proceeding).first()
    if note is None:
        raise AuthorityError("No such note in this proceeding.", 404)
    return note


def update_note(*, proceeding: Proceeding, note_id: int, body: str) -> Authority:
    note = note_in_scope(proceeding, note_id)
    note.body = body
    note.save(update_fields=["body", "updated_at"])
    return note.authority


def delete_note(*, proceeding: Proceeding, note_id: int) -> Authority:
    note = note_in_scope(proceeding, note_id)
    authority = note.authority
    note.delete()
    return authority


def _anchor_for(proceeding: Proceeding, authority: Authority, anchor_id: int | None) -> Anchor | None:
    if anchor_id is None:
        return None
    from caseorg_core.citations.api import anchor_in_scope

    anchor = anchor_in_scope(proceeding, anchor_id)  # 404 when not permitted here
    if authority.evidence_item_id is None or anchor.version.evidence_item_id != authority.evidence_item_id:
        raise AuthorityError("That passage is not in this authority's imported copy.")
    return anchor


def create_pinpoint(*, proceeding: Proceeding, authority: Authority, user, data: dict) -> AuthorityPinpoint:
    anchor = _anchor_for(proceeding, authority, data.pop("anchor_id", None))
    return AuthorityPinpoint.objects.create(authority=authority, anchor=anchor, created_by=user, **data)


def update_pinpoint(*, proceeding: Proceeding, pinpoint: AuthorityPinpoint, data: dict) -> AuthorityPinpoint:
    if pinpoint.anchor is not None and not SourceScope(proceeding).anchor_visible(pinpoint.anchor):
        # Editing from a proceeding that cannot see the anchored copy would edit blind.
        raise AuthorityError("This pinpoint cites a copy that is not available in this proceeding.", 403)
    if "anchor_id" in data:
        pinpoint.anchor = _anchor_for(proceeding, pinpoint.authority, data.pop("anchor_id"))
    for k, v in data.items():
        setattr(pinpoint, k, v)
    pinpoint.save()
    return pinpoint


def attach_pinpoint(
    *, proceeding: Proceeding, pinpoint: AuthorityPinpoint, user, claim: ClaimIssue | None = None,
    argument: Argument | None = None, role: str = PinpointUse.Role.SUPPORTING, note: str = "",
    element=None, inference=None,
) -> PinpointUse:
    if inference is not None:
        # A reasoning-step pinpoint bears on that step; its claim is the step's element or claim, if any.
        if argument is not None or element is not None:
            raise AuthorityError("Attach to a reasoning step on its own, not also to an argument or element.")
        if inference.proceeding_id != proceeding.id:
            raise AuthorityError("That reasoning step belongs to another proceeding.", 404)
        step_claim = (
            inference.conclusion_claim if inference.conclusion_claim_id
            else inference.conclusion_element.claim if inference.conclusion_element_id else None
        )
        if claim is not None and step_claim is not None and claim.id != step_claim.id:
            raise AuthorityError("That reasoning step concludes on a different allegation.")
        claim = step_claim
    if element is not None:
        # An element pinpoint governs that element of its claim; arguments carry their own.
        if argument is not None:
            raise AuthorityError("Attach to an element or to an argument, not both.")
        if element.claim.proceeding_id != proceeding.id:
            raise AuthorityError("That element belongs to another proceeding.", 404)
        if claim is not None and claim.id != element.claim_id:
            raise AuthorityError("That element is part of a different allegation.")
        claim = element.claim
    if claim is None and argument is None and inference is None:
        raise AuthorityError("Choose an allegation or an argument.")
    if claim is not None and claim.proceeding_id != proceeding.id:
        raise AuthorityError("That allegation belongs to another proceeding.", 404)
    if argument is not None:
        if argument.proceeding_id != proceeding.id:
            raise AuthorityError("That argument belongs to another proceeding.", 404)
        if claim is not None and argument.claim_id != claim.id:
            raise AuthorityError("That argument is about a different allegation.")
        claim = None  # the argument carries the claim
    try:
        with transaction.atomic():
            return PinpointUse.objects.create(
                proceeding=proceeding, pinpoint=pinpoint, claim=claim, argument=argument, element=element,
                inference=inference, role=role, note=note.strip(), created_by=user,
            )
    except IntegrityError as exc:
        raise AuthorityError("That pinpoint is already attached there.", 409) from exc


# ------------------------------------------------------------------ search provider


def search_provider(*, user, proceeding: Proceeding, query: str, normalized: str, limit: int) -> list[dict]:
    """Authorities are shared; anchored quotes count only where their copy is permitted."""
    tokens = normalized.split()
    if not tokens:
        return []
    sc = SourceScope(proceeding)
    case_notes = _case_notes_by_authority(proceeding)
    hits = []
    for a in Authority.objects.select_related("evidence_item").prefetch_related(
        "pinpoints__anchor__version__evidence_item"
    ):
        text = _authority_text(a, sc, case_notes.get(a.id, []))
        if not _matches(text, tokens):
            continue
        snippet = a.citation
        for p in a.pinpoints.all():
            if _matches(normalize_for_search(p.proposition), tokens):
                snippet = f"{p.label}: {p.proposition}"
                break
        hits.append({
            "kind": "authority",
            "id": a.id,
            "title": a.citation,
            "snippet": snippet,
            "url": f"/c/{proceeding.code}/authorities?id={a.id}",
            "score": sum(text.count(t) for t in tokens),
        })
        if len(hits) >= limit:
            break
    return hits
