"""Unified chronological filing and correspondence activity stream as of a court date.

Ordering invariant:
- Entries are sorted chronologically ascending by `date` (`YYYY-MM-DD`, oldest -> newest).
- Ties on the same date are broken deterministically by `(category_order, numeric_id, activity_id)`
  where `category_order` is `filing (0) < event (1) < correspondence (2) < request (3)`.
"""

from __future__ import annotations

from datetime import date
from typing import Callable

from .models import DocumentFamily, DocumentFamilyVersion
from .services import _NON_OPERATIVE_VERSION_STATUSES

CATEGORY_ORDER: dict[str, int] = {
    "filing": 0,
    "event": 1,
    "correspondence": 2,
    "request": 3,
}


def _iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


def collect_as_of_version_ids(
    visible_families: list[tuple[DocumentFamily, list[DocumentFamilyVersion]]],
    target_date: date,
    eff_date_fn: Callable[[DocumentFamilyVersion], date | None],
) -> set[int]:
    """Return IDs of every visible non-draft, non-history-unknown court version dated <= target_date."""
    ids: set[int] = set()
    for _, versions in visible_families:
        for v in versions:
            if v.status in _NON_OPERATIVE_VERSION_STATUSES or v.history_unknown:
                continue
            eff = eff_date_fn(v)
            if eff is not None and eff <= target_date:
                ids.add(v.id)
    return ids


def _filing_activities(
    visible_families: list[tuple[DocumentFamily, list[DocumentFamilyVersion]]],
    op_version_ids: set[int],
    target_date: date,
    eff_date_fn: Callable[[DocumentFamilyVersion], date | None],
    visible_dv_ids: set[int],
    version_files_by_ver: dict[int, list[dict]],
    legacy_pleadings_as_of: list[dict],
) -> list[tuple[int, dict]]:
    items: list[tuple[int, dict]] = []
    for fam, versions in visible_families:
        for v in versions:
            if v.status in _NON_OPERATIVE_VERSION_STATUSES or v.history_unknown:
                continue
            eff = eff_date_fn(v)
            if eff is None or eff > target_date:
                continue
            dv = v.document_version if v.document_version_id in visible_dv_ids else None
            evidence = {"label": dv.evidence_item.label, "title": dv.evidence_item.title, "version": dv.number} if dv else None
            known_kind = bool(v.date_kind and v.date_kind != DocumentFamilyVersion.DateKind.UNKNOWN)
            items.append((v.id, {
                "activity_id": f"filing:version:{v.id}",
                "date": _iso(eff),
                "category": "filing",
                "kind": v.date_kind if known_kind else v.role,
                "kind_label": v.get_date_kind_display() if known_kind else v.get_role_display(),
                "label": f"{fam.display_label} v{v.version_number}",
                "title": v.title or fam.display_label,
                "family_id": fam.id,
                "family_label": fam.display_label,
                "branch": fam.branch,
                "branch_label": fam.get_branch_display(),
                "version_id": v.id,
                "version_number": v.version_number,
                "role": v.role,
                "role_label": v.get_role_display(),
                "is_operative_as_of": v.id in op_version_ids,
                "evidence": evidence,
                "version_files": version_files_by_ver.get(v.id, []),
            }))

    for lp in legacy_pleadings_as_of:
        if not lp.get("filed_on"):
            continue
        items.append((lp["id"], {
            "activity_id": f"filing:legacy:{lp['id']}",
            "date": lp["filed_on"],
            "category": "filing",
            "kind": "legacy_pleading",
            "kind_label": lp["doc_type_label"],
            "label": lp["title"],
            "title": lp["title"],
            "family_id": None,
            "family_label": None,
            "branch": lp["branch"],
            "branch_label": lp["branch_label"],
            "version_id": None,
            "version_number": lp["version_count_as_of"],
            "is_operative_as_of": True,
            "evidence": None,
            "version_files": [],
        }))
    return items


def _event_row(ev: dict, branch: str | None, branch_label: str) -> tuple[int, dict]:
    return (ev["id"], {
        "activity_id": f"event:{ev['id']}",
        "date": ev["event_date"],
        "category": "event",
        "kind": ev["event_kind"],
        "kind_label": ev["event_kind_label"],
        "label": ev["family_label"] or ev["event_kind_label"],
        "title": ev["title"] or ev["event_kind_label"],
        "family_id": ev["family_id"],
        "family_label": ev["family_label"],
        "branch": branch,
        "branch_label": branch_label,
        "version_number": ev["version_number"],
        "actor_label": ev["actor_label"],
        "proof": ev["proof"],
        "source_correspondence": ev["source_correspondence"],
    })


def _event_activities(family_entries: list[dict], proceeding_events: list[dict]) -> list[tuple[int, dict]]:
    items: list[tuple[int, dict]] = []
    seen: set[int] = set()
    for fam in family_entries:
        for ev in fam.get("events", ()):
            if ev.get("event_date") and ev["id"] not in seen:
                seen.add(ev["id"])
                items.append(_event_row(ev, fam.get("branch"), fam.get("branch_label", "")))
    for ev in proceeding_events:
        if ev.get("event_date") and ev["id"] not in seen:
            seen.add(ev["id"])
            items.append(_event_row(ev, None, ""))
    return items


def _correspondence_activities(
    corr_entries_as_of: list[dict],
    corr_emails_as_of: list[dict],
) -> list[tuple[int, dict]]:
    items: list[tuple[int, dict]] = []
    for entry in corr_entries_as_of:
        base = {
            "category": "correspondence",
            "label": entry["subject"],
            "title": entry["subject"],
            "entry_id": entry["id"],
            "direction": entry["direction"],
            "direction_label": entry["direction_label"],
            "channel": entry["channel"],
            "channel_label": entry["channel_label"],
            "source_email": entry["source_email"],
            "promoted_evidence": entry["promoted_evidence"],
        }
        milestone_dates: set[str] = set()
        if entry.get("signed_on"):
            milestone_dates.add(entry["signed_on"])
            items.append((
                entry["id"],
                {
                    **base,
                    "activity_id": f"correspondence:entry:{entry['id']}:signed",
                    "date": entry["signed_on"],
                    "kind": "correspondence_signed",
                    "kind_label": "Signed",
                },
            ))
        if entry.get("sent_on"):
            milestone_dates.add(entry["sent_on"])
            items.append((
                entry["id"],
                {
                    **base,
                    "activity_id": f"correspondence:entry:{entry['id']}:sent",
                    "date": entry["sent_on"],
                    "kind": "correspondence_sent",
                    "kind_label": "Sent",
                },
            ))
        versions = entry.get("versions_as_of", ())
        for v in versions:
            if not v.get("dated_on"):
                continue
            milestone_dates.add(v["dated_on"])
            ev_ref = (
                {"label": v["evidence_label"], "version": v["evidence_version"]}
                if v.get("evidence_label") and v.get("evidence_version")
                else None
            )
            items.append((
                v["id"],
                {
                    **base,
                    "activity_id": f"correspondence:version:{v['id']}",
                    "date": v["dated_on"],
                    "kind": f"correspondence_version:{v['stage']}",
                    "kind_label": v["stage_label"],
                    "label": f"{entry['subject']} v{v['version_number']}",
                    "version_number": v["version_number"],
                    "evidence": ev_ref,
                },
            ))
        primary_date = entry.get("correspondence_date") or (
            entry.get("effective_date") if not milestone_dates else None
        )
        if primary_date and primary_date not in milestone_dates:
            items.append((
                entry["id"],
                {
                    **base,
                    "activity_id": f"correspondence:entry:{entry['id']}",
                    "date": primary_date,
                    "kind": "correspondence",
                    "kind_label": entry["channel_label"],
                },
            ))

    for em in corr_emails_as_of:
        if not em.get("effective_date"):
            continue
        items.append((
            em["id"],
            {
                "activity_id": f"correspondence:email:{em['id']}",
                "date": em["effective_date"],
                "category": "correspondence",
                "kind": "email",
                "kind_label": em["direction_label"] or "Email",
                "label": em["evidence_label"],
                "title": em["subject"] or em["evidence_label"],
                "email_id": em["id"],
                "evidence_label": em["evidence_label"],
                "sender": em["sender"],
                "recipients": em["recipients"],
                "direction": em["direction"],
                "direction_label": em["direction_label"],
                "attachment_count": em["attachment_count"],
                "attachments": em["attachments"],
            },
        ))
    return items


def _request_activities(corr_requests_as_of: list[dict]) -> list[tuple[int, dict]]:
    items: list[tuple[int, dict]] = []
    for req in corr_requests_as_of:
        if req.get("asked_on"):
            items.append((
                req["id"],
                {
                    "activity_id": f"request:asked:{req['id']}",
                    "date": req["asked_on"],
                    "category": "request",
                    "kind": "request_asked",
                    "kind_label": "Request asked",
                    "label": req["subject"],
                    "title": req["subject"],
                    "request_id": req["id"],
                    "origin_id": req["origin_id"],
                    "responsible_party": req["responsible_party"],
                    "source_email": req["origin_source_email"],
                    "status_as_of": req["status_as_of"],
                },
            ))
        for act in req.get("activities_as_of", ()):
            if not act.get("recorded_date"):
                continue
            items.append((
                act["id"],
                {
                    "activity_id": f"request:activity:{act['id']}",
                    "date": act["recorded_date"],
                    "category": "request",
                    "kind": act["kind"],
                    "kind_label": act["kind_label"],
                    "label": req["subject"],
                    "title": req["subject"],
                    "request_id": req["id"],
                    "origin_id": req["origin_id"],
                    "responsible_party": req["responsible_party"],
                    "source": act["source"],
                },
            ))
    return items


def build_activity_timeline_as_of(
    *,
    visible_families: list[tuple[DocumentFamily, list[DocumentFamilyVersion]]],
    op_version_ids: set[int],
    target_date: date,
    eff_date_fn: Callable[[DocumentFamilyVersion], date | None],
    visible_dv_ids: set[int],
    version_files_by_ver: dict[int, list[dict]],
    family_entries: list[dict],
    proceeding_events: list[dict],
    legacy_pleadings_as_of: list[dict],
    corr_entries_as_of: list[dict],
    corr_requests_as_of: list[dict],
    corr_emails_as_of: list[dict],
) -> list[dict]:
    """Assemble every scoped dated filing, event, correspondence, and request activity up to target_date."""
    tagged: list[tuple[int, dict]] = []
    tagged.extend(
        _filing_activities(
            visible_families,
            op_version_ids,
            target_date,
            eff_date_fn,
            visible_dv_ids,
            version_files_by_ver,
            legacy_pleadings_as_of,
        )
    )
    tagged.extend(_event_activities(family_entries, proceeding_events))
    tagged.extend(_correspondence_activities(corr_entries_as_of, corr_emails_as_of))
    tagged.extend(_request_activities(corr_requests_as_of))
    tagged.sort(
        key=lambda pair: (
            pair[1]["date"] or "",
            CATEGORY_ORDER.get(pair[1]["category"], 99),
            pair[0],
            pair[1]["activity_id"],
        )
    )
    return [row for _, row in tagged]
