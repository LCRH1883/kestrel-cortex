"""Suggest which case an inbox item belongs in, from what the app already holds. No AI and no item text is read.

For each chosen inbox copy (an email, a letter or a file) it looks for:

- the same court file number in its subject, title or file name as a case's court file number;
- other emails in the same thread (``EmailMessage.conversation`` or message ids) that are already in a case;
- people on the email who are named parties in a case (``CorrespondenceParticipant.party``), leaving out you and
  anyone who is a party in every case;
- email addresses on it that appear on emails already in a case, leaving out the user's own addresses (``own_addresses``)
  and any address found in every case with mail, which tells the cases apart from nothing;
- for files, other files from the same import that are already in a case.

A reason counts only what its case may see now (``_in_case``): never an item that is withdrawn, sealed or in the
Trash. Each message is judged on its own, against everything filed, so its answer does not depend on what else was
asked about (``suggest_each``); ``suggest`` adds these up for a selection. A suggestion is only shown: filing is
always the user's own step.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from django.db.models import Count, Exists, F, OuterRef, Q
from django.db.models.functions import Lower

from caseorg_core.cases.models import Proceeding, ProceedingParty
from caseorg_core.correspondence.models import Correspondence, CorrespondenceParticipant, EmailMessage, MailAccount
from caseorg_core.documents.models import Acquisition, DocumentVersion, UseGrant
from caseorg_core.review import policy
from caseorg_core.review.models import Restriction

MAX_SUGGESTIONS = 3
MAX_REASONS = 3
MIN_FILE_NUMBER = 4  # shorter court file numbers match too much by chance
MIN_EMAILS_FOR_FREQUENT = 6  # below this, "on half of all emails" says little about whose address it is

CORRESPONDENT_CAP = 3


@dataclass(frozen=True)
class Kind:
    code: str
    short: str
    points: int  # also how strong this kind of reason is: the strongest one decides, then the points


FILE_NUMBER = Kind("file_number", "Court file number", 5)
THREAD = Kind("thread", "Same thread", 4)
PARTY = Kind("party", "Party in the case", 3)
SAME_IMPORT = Kind("same_import", "Same import", 2)
CORRESPONDENT = Kind("correspondent", "Earlier emails", 1)


@dataclass
class _Hint:
    score: int = 0
    strongest: int = 0
    items: set[int] = field(default_factory=set)
    reasons: dict[str, tuple[int, Kind]] = field(default_factory=dict)  # text -> (points, kind), in the order found

    def add(self, acq_id: int, kind: Kind, points: int, reason: str) -> None:
        self.score += points
        self.strongest = max(self.strongest, kind.points)
        self.items.add(acq_id)
        self.reasons[reason] = max(self.reasons.get(reason, (0, kind)), (points, kind), key=lambda r: r[0])

    def best(self) -> list[tuple[str, Kind]]:
        ranked = sorted(self.reasons.items(), key=lambda r: (-r[1][1].points, -r[1][0]))
        return [(text, kind) for text, (_points, kind) in ranked[:MAX_REASONS]]


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _squash(text: str) -> str:
    return re.sub(r"[^0-9a-z]", "", (text or "").lower())


def _in_case(acquisitions):
    """Uses of these copies that their case may see now, as ``review.policy.ui_acquisitions`` decides it, for every
    case in one query: approved, in no Trash, not sealed there. A copy that may be read only where its source may
    is left out, as that is decided one at a time."""
    sealed = policy.active_restrictions().filter(category=Restriction.Category.SEALED).filter(
        Q(acquisition=OuterRef("acquisition")) | Q(item=OuterRef("acquisition__evidence_item")),
        Q(proceedings=None) | Q(proceedings=OuterRef("proceeding")),
    )
    derived = DocumentVersion.objects.filter(
        requires_parent_access=True, evidence_item=OuterRef("acquisition__evidence_item"),
        blob=OuterRef("acquisition__blob"),
    )
    return UseGrant.objects.filter(
        ~Exists(sealed), ~Exists(derived), acquisition__in=acquisitions, status=UseGrant.Status.APPROVED,
        proceeding__trashed_at__isnull=True, acquisition__evidence_item__trashed_at__isnull=True,
    )


def _cases_of(item_ids) -> dict[int, set[int]]:
    """item -> the cases that may see it now."""
    out: dict[int, set[int]] = defaultdict(set)
    for proc_id, item_id in (
        _in_case(Acquisition.objects.filter(evidence_item_id__in=list(item_ids)))
        .values_list("proceeding_id", "acquisition__evidence_item_id")
    ):
        out[item_id].add(proc_id)
    return out


def own_addresses() -> set[str]:
    """The user's own addresses: their mail accounts, custodians that are email addresses, the sender of mail they
    sent, and any address on at least half of all emails (once there are enough to tell)."""
    found: set[str] = set()
    for username, shared, custodian in MailAccount.objects.values_list("username", "shared_mailbox", "custodian"):
        found |= {v.strip().lower() for v in (username, shared, custodian) if "@" in (v or "")}
    found |= {
        c.strip().lower()
        for c in Correspondence.objects.filter(custodian__contains="@").values_list("custodian", flat=True).distinct()
    }
    people = CorrespondenceParticipant.objects.annotate(a=Lower("address")).filter(address__contains="@")
    found |= set(
        people.filter(
            correspondence__direction=Correspondence.Direction.OUTGOING,
            role__in=[CorrespondenceParticipant.Role.FROM, CorrespondenceParticipant.Role.SENDER],
        ).values_list("a", flat=True).distinct()
    )
    total = Correspondence.objects.filter(type=Correspondence.Type.EMAIL).count()
    if total >= MIN_EMAILS_FOR_FREQUENT:
        counts = people.values("a").annotate(n=Count("correspondence_id", distinct=True)).filter(n__gte=(total + 1) // 2)
        found |= {row["a"] for row in counts}
    return {a.strip() for a in found}


def _collect(acquisitions: list[Acquisition]) -> tuple[dict[int, dict[int, _Hint]], dict[int, Proceeding]]:
    """copy -> case -> what speaks for it, each copy judged on its own; and the cases."""
    copies: dict[int, list[int]] = defaultdict(list)  # an item may have several copies here: each gets the answer
    for a in acquisitions:
        copies[a.evidence_item_id].append(a.id)
    already = set(
        UseGrant.objects.filter(acquisition__in=[a.id for a in acquisitions], status=UseGrant.Status.APPROVED)
        .values_list("acquisition_id", "proceeding_id")
    )
    cases = {p.id: p for p in Proceeding.objects.all()}
    hints: dict[int, dict[int, _Hint]] = defaultdict(lambda: defaultdict(_Hint))

    def add(item_id: int, proc_id: int, kind: Kind, reason: str, points: int | None = None) -> None:
        if proc_id in cases:
            for acq_id in copies[item_id]:
                if (acq_id, proc_id) not in already:
                    hints[acq_id][proc_id].add(acq_id, kind, kind.points if points is None else points, reason)

    mail = {c.evidence_item_id: c for c in Correspondence.objects.filter(evidence_item_id__in=list(copies))}
    mine = own_addresses() if mail else set()
    _file_numbers(acquisitions, mail, cases, add)
    _threads(mail, add)
    _parties(mail, mine, cases, add)
    _correspondents(mail, mine, cases, add)
    _same_import([a for a in acquisitions if a.evidence_item_id not in mail], add)
    return hints, cases


def suggest(acquisitions: list[Acquisition]) -> list[dict]:
    """Up to three cases for these copies together, best first: ``{proceeding, matched, reasons}``."""
    if not acquisitions:
        return []
    each, cases = _collect(acquisitions)
    total: dict[int, _Hint] = defaultdict(_Hint)
    for acq_id, by_case in each.items():
        for proc_id, hint in by_case.items():
            for reason, (points, kind) in hint.reasons.items():
                total[proc_id].add(acq_id, kind, points, reason)
    ranked = sorted(total.items(),
                    key=lambda kv: (-len(kv[1].items), -kv[1].strongest, -kv[1].score, cases[kv[0]].code))
    return [{"proceeding": cases[proc_id].code, "matched": len(hint.items),
             "reasons": [text for text, _kind in hint.best()]} for proc_id, hint in ranked[:MAX_SUGGESTIONS]]


def suggest_each(acquisitions: list[Acquisition]) -> dict[int, dict]:
    """copy -> ``{clear, suggestions: [{proceeding, reasons: [{kind, short, text}]}]}``, best case first. ``clear``
    is false when there is no suggestion, or when the best two cases rest on equally strong reasons."""
    if not acquisitions:
        return {}
    each, cases = _collect(acquisitions)
    out = {}
    for a in acquisitions:
        ranked = sorted(each.get(a.id, {}).items(),
                        key=lambda kv: (-kv[1].strongest, -kv[1].score, cases[kv[0]].code))
        out[a.id] = {
            "clear": bool(ranked) and (len(ranked) == 1 or ranked[0][1].strongest > ranked[1][1].strongest),
            "suggestions": [
                {"proceeding": cases[proc_id].code,
                 "reasons": [{"kind": kind.code, "short": kind.short, "text": text} for text, kind in hint.best()]}
                for proc_id, hint in ranked[:MAX_SUGGESTIONS]
            ],
        }
    return out


def _file_numbers(acquisitions, mail, cases, add) -> None:
    numbers = {
        pid: (p.court_file_number.strip(), _squash(p.court_file_number))
        for pid, p in cases.items()
        if len(_squash(p.court_file_number)) >= MIN_FILE_NUMBER
    }
    if not numbers:
        return
    texts: dict[int, list[str]] = defaultdict(list)
    for a in acquisitions:
        subject = mail[a.evidence_item_id].subject if a.evidence_item_id in mail else ""
        texts[a.evidence_item_id] += [subject, a.evidence_item.title, a.original_filename]
    for item_id, parts in texts.items():
        text = "|".join(_squash(part) for part in parts)
        for pid, (shown, squashed) in numbers.items():
            if squashed in text:
                add(item_id, pid, FILE_NUMBER, f"It mentions court file {shown}, this case's file number.")


def _threads(mail, add) -> None:
    """Other emails in each chosen email's thread that are in a case: same conversation, or joined by message ids.
    One query for the whole selection, however many emails are chosen."""
    emails = {
        e.correspondence.evidence_item_id: e
        for e in EmailMessage.objects.filter(correspondence__in=mail.values()).select_related("correspondence")
    }
    if not emails:
        return
    refs = {item_id: {r for r in [e.in_reply_to, *(e.references or [])] if r} for item_id, e in emails.items()}
    conversations = {e.conversation_id for e in emails.values() if e.conversation_id}
    message_ids = {e.message_id for e in emails.values() if e.message_id}
    all_refs = set().union(*refs.values())
    match = Q(conversation_id__in=conversations) | Q(message_id__in=all_refs) | Q(in_reply_to__in=message_ids)
    others = list(
        EmailMessage.objects.filter(match)
        .values_list("correspondence__evidence_item_id", "conversation_id", "message_id", "in_reply_to")
    )
    cases_of_item = _cases_of({o[0] for o in others}) if others else {}
    for item_id, e in emails.items():
        related = {
            other_item for other_item, conv, mid, reply in others
            if other_item != item_id and (
                (e.conversation_id and conv == e.conversation_id) or (mid and mid in refs[item_id])
                or (e.message_id and reply == e.message_id))
        }
        counts = Counter(proc_id for other_item in related for proc_id in cases_of_item.get(other_item, ()))
        for proc_id, n in counts.items():
            add(item_id, proc_id, THREAD,
                f"{_plural(n, 'other email', 'other emails')} in the same thread {'is' if n == 1 else 'are'} in this case.")


def _parties(mail, mine, cases, add) -> None:
    people = CorrespondenceParticipant.objects.filter(party__isnull=False).annotate(a=Lower("address"))
    by_party: dict[int, set[int]] = defaultdict(set)
    for item_id, party_id in people.filter(correspondence__in=mail.values()).exclude(a__in=mine).values_list(
        "correspondence__evidence_item_id", "party_id",
    ):
        by_party[party_id].add(item_id)
    if not by_party:
        return
    you = set(people.filter(party__in=by_party, a__in=mine).values_list("party_id", flat=True))
    roles = [
        role for role in ProceedingParty.objects.filter(party_id__in=by_party, removed_on__isnull=True)
        .select_related("party") if role.party_id not in you and role.proceeding_id in cases
    ]
    in_cases: dict[int, set[int]] = defaultdict(set)
    for role in roles:
        in_cases[role.party_id].add(role.proceeding_id)
    for role in roles:
        if len(cases) > 1 and len(in_cases[role.party_id]) == len(cases):
            continue  # a party in every case does not tell the cases apart
        for item_id in by_party[role.party_id]:
            add(item_id, role.proceeding_id, PARTY,
                f"{role.party.name} is a party in this case ({role.get_role_display().lower()}).")


def _correspondents(mail, mine, cases, add) -> None:
    on_item: dict[int, set[str]] = defaultdict(set)
    for item_id, address in CorrespondenceParticipant.objects.filter(correspondence__in=mail.values()).annotate(
        a=Lower("address"),
    ).values_list("correspondence__evidence_item_id", "a"):
        address = (address or "").strip()
        if "@" in address and address not in mine:
            on_item[item_id].add(address)
    wanted = set().union(*on_item.values()) if on_item else set()
    if not wanted:
        return
    filed = (
        CorrespondenceParticipant.objects.annotate(a=Lower("address"))
        .filter(a__in=wanted)
        .values_list("a", "correspondence__evidence_item_id")
        .distinct()
    )
    item_addresses: dict[int, set[str]] = defaultdict(set)
    for address, item_id in filed:
        item_addresses[item_id].add(address)
    if not item_addresses:
        return
    # address -> case -> the emails in that case that carry it
    per_case: dict[str, dict[int, set[int]]] = defaultdict(lambda: defaultdict(set))
    cases_of_item = _cases_of(item_addresses)
    for item_id, proc_ids in cases_of_item.items():
        for address in item_addresses[item_id]:
            for proc_id in proc_ids:
                per_case[address][proc_id].add(item_id)
    # An address on mail in every case that has mail (two or more) does not tell the cases apart.
    mail_cases = set(
        _in_case(Acquisition.objects.filter(evidence_item__area="correspondence"))
        .values_list("proceeding_id", flat=True).distinct()
    ) & set(cases)
    for item_id, addresses in on_item.items():
        for address in sorted(addresses):
            found = per_case.get(address, {})
            if len(mail_cases) > 1 and set(found) >= mail_cases:
                continue
            for proc_id, items in found.items():
                if n := len(items - {item_id}):  # the message itself is no reason
                    add(item_id, proc_id, CORRESPONDENT,
                        f"{_plural(n, 'email', 'emails')} with {address} {'is' if n == 1 else 'are'} in this case.",
                        points=min(n, CORRESPONDENT_CAP) * CORRESPONDENT.points)


def _same_import(files: list[Acquisition], add) -> None:
    batches: dict[int, set[int]] = defaultdict(set)
    for a in files:
        entry = getattr(a, "inbox_entry", None)
        if entry is not None and entry.batch_id:
            batches[entry.batch_id].add(a.evidence_item_id)
    if not batches:
        return
    filed: dict[int, dict[int, set[int]]] = defaultdict(lambda: defaultdict(set))  # import -> case -> items
    for batch_id, proc_id, item_id in (
        _in_case(Acquisition.objects.filter(inbox_entry__batch_id__in=batches))
        .annotate(batch=F("acquisition__inbox_entry__batch_id"))
        .values_list("batch", "proceeding_id", "acquisition__evidence_item_id")
    ):
        filed[batch_id][proc_id].add(item_id)
    for batch_id, item_ids in batches.items():
        for proc_id, others in filed[batch_id].items():
            for item_id in item_ids:
                if n := len(others - {item_id}):
                    add(item_id, proc_id, SAME_IMPORT,
                        f"{_plural(n, 'other file', 'other files')} from the same import {'is' if n == 1 else 'are'} "
                        "in this case.")
