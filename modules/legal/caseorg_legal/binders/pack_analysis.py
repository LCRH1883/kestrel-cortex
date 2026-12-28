"""Frozen analysis exports inside a hearing pack: which are allowed, their files and search rows."""

from __future__ import annotations

import re

from caseorg_core.review import policy
from caseorg_legal.production import services as production_services

from .models import Audience, BinderEdition
from .pack_common import ExportValidationError, _sha256_bytes

_SNAPSHOT_REF = re.compile(r"^EX[1-9]\d{0,8}$")
ANALYSIS_KIND_LABELS = {
    "chronology": "Chronology",
    "matrix": "Claim-element matrix",
    "relationship": "Incident relationship diagrams",
    "proof": "Proof chart",
    "key_events": "Key-event checklist",
    "worksheet": "Argument worksheet",
}


def _resolve_analysis_snapshots(proceeding, edition: BinderEdition, refs, audience: str) -> list:
    """READY analysis exports of this proceeding that may go into a pack for ``audience`` (ids or EX ids).

    Unknown or foreign references all get the same message. A private export never goes into a shareable pack,
    and an export resolved against another binder edition is refused (its leaf numbers would not match the paper).
    """
    from caseorg_legal.analysis.models import GraphSnapshot  # lazy: analysis renders with the stamps in pack_reverse_index.py

    if refs in (None, "", []):
        return []
    if not isinstance(refs, (list, tuple)):
        raise ExportValidationError("analysis_snapshots must be a list of analysis export ids.")
    found: dict[int, object] = {}
    for ref in refs:
        text = str(ref).strip()
        qs = GraphSnapshot.objects.filter(proceeding=proceeding)
        if isinstance(ref, int) and not isinstance(ref, bool) or text.isdigit():
            snap = qs.filter(pk=int(text)).first() if len(text) <= 18 else None
        elif _SNAPSHOT_REF.match(text):
            snap = qs.filter(local_id=text).first()
        else:
            snap = None
        if snap is None:
            raise ExportValidationError(f"Analysis export {text[:40]!r} was not found in this case.")
        if snap.status != GraphSnapshot.Status.READY:
            raise ExportValidationError(f"Analysis export {snap.local_id} is not ready yet.")
        if audience == Audience.SHAREABLE and snap.audience != "shareable":
            raise ExportValidationError(
                f"Analysis export {snap.local_id} is private work product and cannot go into a shareable pack."
            )
        if snap.binder_edition_id is not None and snap.binder_edition_id != edition.id:
            raise ExportValidationError(
                f"Analysis export {snap.local_id} gives paper locations in another binder edition; "
                "prepare it again with this edition."
            )
        found[snap.pk] = snap
    return [found[k] for k in sorted(found)]


def _analysis_source_blocks(proceeding, user, snapshots: list, destination: str) -> list[dict]:
    """Recheck live policy for every source an analysis export cites (its files are frozen, the grants are not)."""
    from caseorg_core.documents import scope
    from caseorg_legal.production.redaction import source_allows_sharing

    blocked: list[dict] = []
    for snap in snapshots:
        for src in (snap.data or {}).get("sources") or []:
            label = str(src.get("evidence_label") or "")
            number = src.get("version")
            item = scope.find_item(proceeding, label)
            version = item.versions.filter(number=number).first() if item is not None and number else None
            if item is None:
                decision = policy.Decision(False, policy.NO_GRANT)
            else:
                decision = policy.decide(user, proceeding, item=item, version=version, destination=destination)
            needs_redaction = item is not None and (
                (version is not None and version.requires_parent_access)
                or production_services.needs_redaction(proceeding, item)
            )
            if decision.allowed and destination == policy.EXPORT_SHARED and needs_redaction and (
                version is None
                or not production_services.redaction_confirmed(version)
                or not source_allows_sharing(user, proceeding, version)
            ):
                blocked.append({
                    "label": label,
                    "version": number,
                    "reason_code": "needs_redaction",
                    "reason": "Prepare a new analysis export using checked redacted sources.",
                    "flags": [],
                    "analysis_export": snap.local_id,
                })
                continue
            if not decision.allowed:
                blocked.append({
                    "label": label,
                    "version": number,
                    "reason_code": decision.reason_code,
                    "reason": policy.FLAG_LABELS.get(decision.reason_code, decision.reason_code),
                    "flags": list(decision.flags),
                    "analysis_export": snap.local_id,
                })
    return blocked


def _analysis_pack_files(snap) -> dict[str, tuple[str, bytes]]:
    """{name: (media_type, bytes)} of a frozen export, checked against its stored hashes; the nested ZIP is left
    out (the pack manifest already covers every file)."""
    out: dict[str, tuple[str, bytes]] = {}
    for f in snap.files.order_by("name"):
        if f.name == "export.zip" or "/" in f.name or "\\" in f.name or f.name.startswith("."):
            continue
        content = bytes(f.content)
        if _sha256_bytes(content) != f.sha256:
            raise ExportValidationError(f"Analysis export {snap.local_id} failed its integrity check.")
        out[f.name] = (f.media_type, content)
    return out


def _analysis_fts_rows(snap, *, is_private: bool) -> list[dict]:
    """Search rows taken only from text present in the frozen snapshot data."""
    data = snap.data or {}
    kind = data.get("kind") or snap.kind
    label = snap.local_id
    head = f"{snap.local_id} · {ANALYSIS_KIND_LABELS.get(kind, kind)}"
    rows: list[dict] = []

    def add(title: str, *texts):
        text = "\n".join(str(t) for t in texts if t)
        if text.strip():
            rows.append({"label": label, "title": f"{head}: {title}"[:300], "tab": "", "leaf": "",
                         "printed_label": "", "page": None, "text": text})

    for r in (data.get("chronology") or {}).get("rows") or []:
        add(f"row {r.get('n')} · {r.get('date_label', '')}", r.get("date_label"), r.get("description"),
            r.get("dispute"), " ".join(r.get("sources") or []))
    for claim in (data.get("matrix") or {}).get("claims") or []:
        for el in claim.get("elements") or []:
            for p in el.get("propositions") or []:
                add(f"{claim.get('local_id', '')} · {el.get('label', '')}", p.get("local_id"), p.get("text"))
    rel = data.get("relationship") or {}
    for r in rel.get("register") or []:
        add(f"register {r.get('ref', '')}", r.get("ref"), r.get("relation"), r.get("from"), r.get("to"),
            r.get("explanation"), " ".join(r.get("sources") or []))
    for step in (data.get("proof") or {}).get("steps") or []:
        premises = [p.get("label") for g in step.get("groups") or [] for p in g.get("premises") or []]
        add(f"step {step.get('local_id', '')}", step.get("conclusion"), step.get("reasoning"), *premises)
    if is_private and snap.audience != "shareable":
        for r in (data.get("key_events") or {}).get("rows") or []:
            add(f"key event · {r.get('date_label', '')}", r.get("description"), r.get("explanation"))
        for arg in (data.get("worksheet") or {}).get("arguments") or []:
            add(f"argument · {arg.get('title', '')}", arg.get("title"), *(arg.get("steps") or []))
    return rows
