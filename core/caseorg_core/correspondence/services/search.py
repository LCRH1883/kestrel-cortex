"""Correspondence search with header operators and global search provider.

Supported operators (case-insensitive keys; double-quoted values allowed):
    from:<who>          sender address or display name
    to:<who>            To, Cc, or Bcc address or display name
    subject:<text>      subject substring
    has:attachment      visible attachment or embedded message present
    -has:attachment     no visible attachment or embedded message
    before:<date>       sent_at date <= YYYY-MM-DD (also YYYY-MM or YYYY)
    after:<date>        sent_at date >= YYYY-MM-DD (also YYYY-MM or YYYY)
    privilege:<state>   claimed/privileged, possible, disputed, any, none/for_court
    type:<kind>         email, letter, chat, fax, other

Every query is scoped through documents.scope.visible_items(proceeding), and
attachment checks consider only visible child items so hidden attachments
never leak through has:attachment or filename search.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass, field

from django.db.models import Exists, OuterRef, Q, Subquery

from caseorg_core.documents import scope
from caseorg_core.extraction.models import ExtractionRun, SourceBlock
from caseorg_core.extraction.pdf import normalize_for_search
from caseorg_core.review.models import PrivilegeAssessment

from ..models import Correspondence, MimePart

TOKEN_RE = re.compile(r'(?P<neg>-)?(?P<key>[A-Za-z_]+):(?:"(?P<qval>[^"]*)"|(?P<val>\S+))')
DATE_RE = re.compile(r"^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?$")

PRIV_ACTIVE = set(PrivilegeAssessment.HOLDING)


@dataclass
class ParsedMailQuery:
    text: str = ""
    from_terms: list[str] = field(default_factory=list)
    to_terms: list[str] = field(default_factory=list)
    subject_terms: list[str] = field(default_factory=list)
    before: str = ""
    after: str = ""
    has_attachment: bool | None = None
    privilege: str = ""
    kind: str = ""
    used_operators: bool = False


def _expand_date(raw: str, *, end: bool) -> str | None:
    m = DATE_RE.match((raw or "").strip())
    if not m:
        return None
    year = int(m.group(1))
    month = int(m.group(2)) if m.group(2) else (12 if end else 1)
    if not 1 <= month <= 12:
        return None
    max_day = calendar.monthrange(year, month)[1]
    day = int(m.group(3)) if m.group(3) else (max_day if end else 1)
    if not 1 <= day <= max_day:
        return None
    return f"{year:04d}-{month:02d}-{day:02d}"


def parse_query(raw: str) -> ParsedMailQuery:
    """Split header operators from free text. Unknown key:value stays as free text."""
    out = ParsedMailQuery()
    if not (raw or "").strip():
        return out
    known = {"from", "to", "cc", "subject", "has", "before", "after", "privilege", "priv", "type"}
    consumed: list[tuple[int, int]] = []
    for m in TOKEN_RE.finditer(raw):
        key = m.group("key").lower()
        if key not in known:
            continue
        neg = bool(m.group("neg"))
        val = (m.group("qval") if m.group("qval") is not None else m.group("val") or "").strip()
        if not val:
            continue
        matched = True
        if key == "from" and not neg:
            out.from_terms.append(val)
        elif key in {"to", "cc"} and not neg:
            out.to_terms.append(val)
        elif key == "subject" and not neg:
            out.subject_terms.append(val)
        elif key == "has" and val.lower() in {"attachment", "attachments", "file", "files"}:
            out.has_attachment = not neg
        elif key == "before" and not neg:
            if d := _expand_date(val, end=True):
                out.before = d
            else:
                matched = False
        elif key == "after" and not neg:
            if d := _expand_date(val, end=False):
                out.after = d
            else:
                matched = False
        elif key in {"privilege", "priv"} and not neg:
            out.privilege = val.lower()
        elif key == "type" and not neg:
            out.kind = val.lower()
        else:
            matched = False
        if matched:
            out.used_operators = True
            consumed.append((m.start(), m.end()))

    if not consumed:
        out.text = raw.strip()
        return out

    parts = []
    pos = 0
    for start, end in consumed:
        if start > pos:
            parts.append(raw[pos:start])
        pos = end
    if pos < len(raw):
        parts.append(raw[pos:])
    out.text = " ".join(" ".join(parts).split())
    return out


def _apply_privilege(qs, proceeding, priv: str):
    p = (priv or "").strip().lower()
    if not p:
        return qs
    latest = Subquery(
        PrivilegeAssessment.objects.filter(
            Q(proceeding__isnull=True) | Q(proceeding=proceeding),
            item_id=OuterRef("evidence_item_id"),
            superseded_by__isnull=True,
        )
        .order_by("-reviewed_at", "-id")
        .values("state")[:1]
    )
    qs = qs.annotate(_priv_state=latest)
    if p in {"claimed", "privileged", "yes", "asserted"}:
        return qs.filter(_priv_state=PrivilegeAssessment.State.ASSERTED)
    if p in {"possible", "potential"}:
        return qs.filter(_priv_state=PrivilegeAssessment.State.POTENTIAL)
    if p == "disputed":
        return qs.filter(_priv_state=PrivilegeAssessment.State.DISPUTED)
    if p == "any":
        return qs.filter(_priv_state__in=PRIV_ACTIVE)
    if p in {"none", "no", "for_court", "court", "clear"}:
        return qs.filter(Q(_priv_state__isnull=True) | ~Q(_priv_state__in=PRIV_ACTIVE))
    return qs


def filter_correspondence(
    proceeding,
    *,
    q: str = "",
    from_q: str = "",
    to_q: str = "",
    subject_q: str = "",
    after: str = "",
    before: str = "",
    has_attachment: bool | None = None,
    privilege: str = "",
    kind: str = "",
):
    """Return a scoped, filtered Correspondence queryset and the parsed query."""
    visible = scope.visible_items(proceeding)
    base = Correspondence.objects.filter(evidence_item__in=visible)
    qs = base.select_related("evidence_item", "email").prefetch_related("participants")
    parsed = parse_query(q)

    from_terms = list(parsed.from_terms)
    if from_q.strip():
        from_terms.append(from_q.strip())
    for who in from_terms:
        qs = qs.filter(
            Q(participants__role__in=["from", "sender"])
            & (Q(participants__address__icontains=who) | Q(participants__display_name__icontains=who))
        )

    to_terms = list(parsed.to_terms)
    if to_q.strip():
        to_terms.append(to_q.strip())
    for who in to_terms:
        qs = qs.filter(
            Q(participants__role__in=["to", "cc", "bcc"])
            & (Q(participants__address__icontains=who) | Q(participants__display_name__icontains=who))
        )

    subject_terms = list(parsed.subject_terms)
    if subject_q.strip():
        subject_terms.append(subject_q.strip())
    for subj in subject_terms:
        qs = qs.filter(subject__icontains=subj)

    eff_after = _expand_date(after, end=False) if after else parsed.after
    if eff_after:
        qs = qs.filter(sent_at__date__gte=eff_after)

    eff_before = _expand_date(before, end=True) if before else parsed.before
    if eff_before:
        qs = qs.filter(sent_at__date__lte=eff_before)

    eff_kind = kind.strip() or parsed.kind
    if eff_kind:
        qs = qs.filter(type=eff_kind)

    eff_att = has_attachment if has_attachment is not None else parsed.has_attachment
    if eff_att is not None:
        att_exists = Exists(
            MimePart.objects.filter(
                message__correspondence=OuterRef("pk"),
                role__in=[MimePart.Role.ATTACHMENT, MimePart.Role.EMBEDDED_MESSAGE],
                child_item__in=visible,
            )
        )
        qs = qs.filter(att_exists) if eff_att else qs.filter(~att_exists)

    eff_priv = privilege.strip() or parsed.privilege
    if eff_priv:
        qs = _apply_privilege(qs, proceeding, eff_priv)

    if parsed.text:
        text = parsed.text.strip('"')
        norm = normalize_for_search(text)
        blocks = SourceBlock.objects.filter(
            run__version_id=OuterRef("email__native_version_id"),
            run__status=ExtractionRun.Status.READY,
            search_text__contains=norm,
        )
        named = MimePart.objects.filter(
            message__correspondence=OuterRef("pk"),
            filename__icontains=text,
            child_item__in=visible,
        )
        qs = qs.filter(
            Q(subject__icontains=text)
            | Q(evidence_item__label__iexact=text)
            | Q(participants__address__icontains=text)
            | Q(participants__display_name__icontains=text)
            | Q(email__message_id__iexact=text.strip("<>"))
            | Exists(blocks)
            | Exists(named)
        )

    return base, qs.distinct().order_by("sent_at", "id"), parsed


def search_provider(*, user, proceeding, query: str, normalized: str, limit: int) -> list[dict]:
    """Global search provider for correspondence, including header operators."""
    parsed = parse_query(query)
    if not parsed.used_operators and not parsed.text:
        return []
    _, qs, _ = filter_correspondence(proceeding, q=query)
    hits: list[dict] = []
    for corr in qs[:limit]:
        senders = [p.display_name or p.address for p in corr.participants.all() if p.role in {"from", "sender"}]
        recips = [p.display_name or p.address for p in corr.participants.all() if p.role == "to"]
        parts = []
        if senders:
            parts.append(f"From: {', '.join(senders[:2])}")
        if recips:
            parts.append(f"To: {', '.join(recips[:2])}")
        if corr.sent_at_reported:
            parts.append(corr.sent_at_reported[:10])
        hits.append({
            "kind": "correspondence",
            "id": corr.id,
            "label": corr.evidence_item.label,
            "title": corr.subject or "(no subject)",
            "snippet": " · ".join(parts) or corr.subject or corr.evidence_item.label,
            "url": f"/c/{proceeding.code}/correspondence/{corr.evidence_item.label}",
            "match": ["operator"] if parsed.used_operators else ["keyword"],
            "score": 0.9 if parsed.used_operators else 0.6,
        })
    return hits
