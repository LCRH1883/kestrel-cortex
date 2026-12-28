"""Correspondence search with header operators and global search provider.

Supported operators (case-insensitive keys; double-quoted values allowed):
    from:<who>          sender address or display name
    to:<who>            To, Cc, or Bcc address or display name
    cc:<who>, bcc:<who> a recipient in that field only
    subject:<text>      subject substring
    has:attachment      visible attachment or embedded message present
    -has:attachment     no visible attachment or embedded message
    before:<date>       sent_at date <= YYYY-MM-DD (also YYYY-MM or YYYY)
    after:<date>        sent_at date >= YYYY-MM-DD (also YYYY-MM or YYYY)
    privilege:<state>   claimed/privileged, possible, disputed, any, none/for_court
    type:<kind>         email, letter, chat, fax, other

Message and attachment searches use the same version checks as the reader.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from django.db.models import Exists, OuterRef, Q, Subquery

from caseorg_core.documents import scope
from caseorg_core.extraction.models import SourceBlock
from caseorg_core.extraction.pdf import normalize_for_search
from caseorg_core.review.models import PrivilegeAssessment
from caseorg_core.search import dates

from ..models import Correspondence, MimePart
from . import search_scopes, visibility
from .first_line import current_text_run
from .ingest import AREA

QUOTED = re.compile(r'"[^"]*"|“[^”]*”')
TOKEN_RE = re.compile(
    r'(?<!\S)(?P<neg>-)?(?P<key>[A-Za-z_]+):(?:"(?P<qval>[^"]*)"|“(?P<curly>[^”]*)”|(?P<val>[^\s"“”]+))?(?!\S)'
)
PRIV_ACTIVE = set(PrivilegeAssessment.HOLDING)
PRIV_NAMES = {
    **dict.fromkeys(("claimed", "privileged", "yes", "asserted"), PrivilegeAssessment.State.ASSERTED),
    **dict.fromkeys(("possible", "potential"), PrivilegeAssessment.State.POTENTIAL),
    **dict.fromkeys(("none", "no", "for_court", "court", "clear"), "none"),
    "disputed": PrivilegeAssessment.State.DISPUTED, "any": "any",
}


@dataclass
class ParsedMailQuery:
    text: str = ""
    from_terms: list[str] = field(default_factory=list)
    to_terms: list[str] = field(default_factory=list)
    copied: list[tuple[str, str]] = field(default_factory=list)
    subject_terms: list[str] = field(default_factory=list)
    before: str = ""
    after: str = ""
    has_attachment: bool | None = None
    privilege: str = ""
    kind: str = ""
    direction: str = ""
    used_operators: bool = False
    scopes: list[tuple[str, str]] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)
    headers: bool = False
    cases: list[str] = field(default_factory=list)

    def narrow(self, *, before="", after="", privilege="", kind="", attachment=None):
        """Intersect typed filters and the filter bar, independently of entry order."""
        try:
            if after:
                first = dates.period(after, "after")[0].isoformat()
                self.after = max(self.after, first)
            if before:
                last = dates.period(before, "before")[1].isoformat()
                self.before = min(self.before or last, last)
            if self.before and self.after > self.before:
                self.notices.append("These date filters have no day in common.")
        except dates.FilterProblem:
            self.notices.append("Check the mail dates. " + dates.HOW)
        if privilege:
            value = PRIV_NAMES.get(privilege.strip().lower())
            if not value:
                self.notices.append("Choose claimed, possible, disputed, any or none for privilege.")
            elif not self.privilege or self.privilege == value or (self.privilege == "any" and value in PRIV_ACTIVE):
                self.privilege = value
            elif not (value == "any" and self.privilege in PRIV_ACTIVE):
                self.notices.append("These privilege filters cannot both match.")
        if kind:
            value = kind.strip().lower()
            if value not in Correspondence.Type.values:
                self.notices.append("Choose email, letter, chat, fax or other for the type.")
            elif self.kind and self.kind != value:
                self.notices.append("These correspondence types cannot both match.")
            self.kind = value
        if attachment is not None:
            if self.has_attachment is not None and self.has_attachment != attachment:
                self.notices.append("Choose either messages with attachments or messages without them.")
            self.has_attachment = attachment


def parse_query(raw: str) -> ParsedMailQuery:
    """Split header operators from free text. Unknown key:value stays as free text."""
    out = ParsedMailQuery()
    if not (raw or "").strip():
        return out
    known = {"from", "to", "cc", "bcc", "subject", "has", "before", "after", "privilege", "priv", "type", "case"}
    consumed: list[tuple[int, int]] = []
    quoted = [m.span() for m in QUOTED.finditer(raw)]
    for m in TOKEN_RE.finditer(raw):
        if any(start <= m.start() < end for start, end in quoted):
            continue
        key = m.group("key").lower()
        if key not in known and key not in search_scopes.OPERATORS:
            continue
        neg = bool(m.group("neg"))
        val = (m.group("qval") or m.group("curly") or m.group("val") or "").strip()
        if key in search_scopes.OPERATORS:
            out.scopes.append((key, val))
            notice = (f"{key}: requires a value." if not val else
                      f"{key}: does not support negation." if neg else search_scopes.validate(key, val))
            if notice:
                out.notices.append(notice)
            out.used_operators = True
            consumed.append(m.span())
            continue
        if not val:
            continue
        matched = True
        if key == "case" and not neg:
            out.cases.append(val)
        elif key == "from" and not neg:
            out.from_terms.append(val)
        elif key == "to" and not neg:
            out.to_terms.append(val)
        elif key in {"cc", "bcc"} and not neg:
            out.copied.append((key, val))
        elif key == "subject" and not neg:
            out.subject_terms.append(val)
        elif key == "has" and val.lower() in {"attachment", "attachments", "file", "files"}:
            out.narrow(attachment=not neg)
        elif key == "before" and not neg:
            out.narrow(before=val)
        elif key == "after" and not neg:
            out.narrow(after=val)
        elif key in {"privilege", "priv"} and not neg:
            out.narrow(privilege=val)
        elif key == "type" and not neg:
            out.narrow(kind=val)
        else:
            matched = False
        if matched:
            out.headers = True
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
    if p in PRIV_ACTIVE:
        return qs.filter(_priv_state=p)
    if p == "any":
        return qs.filter(_priv_state__in=PRIV_ACTIVE)
    if p == "none":
        return qs.filter(Q(_priv_state__isnull=True) | ~Q(_priv_state__in=PRIV_ACTIVE))
    return qs.none()


def mailbox_items(proceeding):
    """Items filed in the case mailbox. Readers of a specific version also check that version."""
    return scope.visible_items(proceeding).filter(area=AREA)


def list_filters(p) -> dict:
    """The filter bar and search box shared by correspondence list providers."""
    has_att_raw = p.get("has_attachment")
    has_att = True if has_att_raw in {"1", "true"} else (False if has_att_raw in {"0", "false"} else None)
    return dict(
        q=p.get("q", ""),
        from_q=p.get("from", ""),
        to_q=p.get("to", ""),
        subject_q=p.get("subject", ""),
        after=p.get("after", ""),
        before=p.get("before", ""),
        has_attachment=has_att,
        privilege=p.get("privilege", ""),
        kind=p.get("type", ""),
        direction=p.get("direction", ""),
    )


def list_query(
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
    direction: str = "",
) -> ParsedMailQuery:
    """Combine the search box, filter bar and case once for each list."""
    parsed = parse_query(q)
    parsed.narrow(after=after, before=before, kind=kind, privilege=privilege, attachment=has_attachment)

    if any(code.casefold() != proceeding.code.casefold() for code in parsed.cases):
        parsed.notices.append(f"This search covers {proceeding.code} only.")
    if from_q.strip():
        parsed.from_terms.append(from_q.strip())
    if to_q.strip():
        parsed.to_terms.append(to_q.strip())
    if subject_q.strip():
        parsed.subject_terms.append(subject_q.strip())
    parsed.direction = direction
    parsed.notices = list(dict.fromkeys(parsed.notices))
    return parsed


def filter_correspondence(proceeding, *, include_attached_letters: bool = False, **filters):
    """Return the mailbox, filtered messages and parsed query within this case."""
    base = visibility.mailbox(proceeding)
    qs = base.select_related("evidence_item", "email").prefetch_related("participants")
    parsed = list_query(proceeding, **filters)
    if parsed.notices:
        return base, qs.none(), parsed
    if parsed.scopes:
        matches = search_scopes.apply(proceeding, parsed.scopes, mailbox=True)
        qs = qs.filter(pk__in=matches.values("pk"))

    for who in parsed.from_terms:
        qs = qs.filter(
            Q(participants__role__in=["from", "sender"])
            & (Q(participants__address__icontains=who) | Q(participants__display_name__icontains=who))
        )

    for who in parsed.to_terms:
        qs = qs.filter(
            Q(participants__role__in=["to", "cc", "bcc"])
            & (Q(participants__address__icontains=who) | Q(participants__display_name__icontains=who))
        )
    for role, who in parsed.copied:
        qs = qs.filter(
            Q(participants__role=role)
            & (Q(participants__address__icontains=who) | Q(participants__display_name__icontains=who))
        )

    for subj in parsed.subject_terms:
        qs = qs.filter(subject__icontains=subj)

    if parsed.after:
        qs = qs.filter(sent_at__date__gte=parsed.after)

    if parsed.before:
        qs = qs.filter(sent_at__date__lte=parsed.before)

    eff_kind = parsed.kind
    if include_attached_letters and eff_kind == Correspondence.Type.LETTER:
        letters = visibility.letter_parts(proceeding).filter(message__correspondence=OuterRef("pk"))
        qs = qs.filter(Q(type=eff_kind) | Exists(letters))
    elif eff_kind:
        qs = qs.filter(type=eff_kind)

    if parsed.direction == "sent":
        qs = qs.filter(direction=Correspondence.Direction.OUTGOING)
    elif parsed.direction == "received":
        qs = qs.exclude(direction=Correspondence.Direction.OUTGOING)

    eff_att = parsed.has_attachment
    if eff_att is not None:
        att_exists = Exists(
            visibility.linked_parts(proceeding).filter(
                message__correspondence=OuterRef("pk"),
                role__in=[MimePart.Role.ATTACHMENT, MimePart.Role.EMBEDDED_MESSAGE],
            )
        )
        qs = qs.filter(att_exists) if eff_att else qs.filter(~att_exists)

    if parsed.privilege:
        qs = _apply_privilege(qs, proceeding, parsed.privilege)

    if parsed.text:
        text = parsed.text.strip('"“”')
        norm = normalize_for_search(text)
        blocks = SourceBlock.objects.filter(
            run__version_id=OuterRef("email__native_version_id"),
            run=current_text_run(),
            search_text__contains=norm,
        )
        # A sibling file on the same email must not match a letter-only search.
        parts = (visibility.letter_parts(proceeding) if include_attached_letters and eff_kind == Correspondence.Type.LETTER
                 else visibility.linked_parts(proceeding))
        named = parts.filter(
            Q(filename__icontains=text) | Q(child_item__label__iexact=text),
            message__correspondence=OuterRef("pk"),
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

    # Only participant joins can return a message more than once. Avoid sorting complete
    # header blocks and JSON fields for the ordinary case list.
    if parsed.from_terms or parsed.to_terms or parsed.copied or parsed.text:
        qs = qs.distinct()
    return base, qs.order_by("sent_at", "id"), parsed


def search_provider(*, user, proceeding, query: str, normalized: str, limit: int) -> list[dict]:
    """Global search provider for correspondence, including header operators."""
    parsed = parse_query(query)
    if not parsed.used_operators and not parsed.text:
        return []
    _, qs, _ = filter_correspondence(proceeding, q=query)
    return [search_hit(proceeding, corr, operator=parsed.used_operators) for corr in qs[:limit]]


def search_hit(proceeding, corr, *, operator: bool) -> dict:
    """One message as a search result (its participants and evidence item already loaded)."""
    senders = [p.display_name or p.address for p in corr.participants.all() if p.role in {"from", "sender"}]
    recips = [p.display_name or p.address for p in corr.participants.all() if p.role == "to"]
    parts = []
    if senders:
        parts.append(f"From: {', '.join(senders[:2])}")
    if recips:
        parts.append(f"To: {', '.join(recips[:2])}")
    if corr.sent_at_reported:
        parts.append(corr.sent_at_reported[:10])
    return {
        "kind": "correspondence",
        "id": corr.id,
        "label": corr.evidence_item.label,
        "title": corr.subject or "(no subject)",
        "snippet": " · ".join(parts) or corr.subject or corr.evidence_item.label,
        "url": f"/c/{proceeding.code}/correspondence/{corr.evidence_item.label}",
        "match": ["operator"] if operator else ["keyword"],
        "score": 0.9 if operator else 0.6,
    }
