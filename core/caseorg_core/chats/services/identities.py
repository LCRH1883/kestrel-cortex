"""Chat senders recognised as people of the case (plan §10.3 stage 1) through their identifiers
(``cases.PartyIdentifier``).

- A **verified** phone number (compared on its last ten digits), email or Teams account that equals the sender's
  number or account links the sender to that person straight away ("matched by phone number").
- Anything weaker is only a suggestion: an unverified number or account, or a name, alias or chat name equal to the
  sender's name ("do not guess that similar names identify the same person"). The phone owner, or a label such as
  "Me", is never matched by name.

Only the parties of the case are considered, so a person known only in another case is never shown here. A sender
name you set yourself (ParticipantMapping) always wins over a link. ``identify`` records what you confirm: it adds
the sender's number, account and name to the person as verified identifiers from a chat (the API also links the
sender in that chat). A confirmed chat name is still only a suggestion in other chats, marked as confirmed.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from django.db import IntegrityError, transaction

from caseorg_core.cases import case_people
from caseorg_core.cases.models import Party, PartyIdentifier, Proceeding

from .handles import SELF_WORDS, digits

Kind = PartyIdentifier.Kind
NAME_KINDS = {Kind.NAME, Kind.ALIAS, Kind.CHAT_NAME, Kind.KAKAO_NAME}
ACCOUNT_KINDS = {Kind.EMAIL, Kind.TEAMS_ID}
BY = {"phone": "matched by phone number", "account": "matched by account", "name": "same name"}
CONFIRMED_NAME = "same name, confirmed for this person in another chat"


@dataclass(frozen=True)
class Sender:
    name: str
    phone: str = ""
    handle: str = ""
    is_self: bool = False

    @property
    def key(self) -> tuple[str, str]:
        return (self.name, self.phone)


def _norm_name(value: str) -> str:
    return " ".join((value or "").casefold().split())


def _index(proceeding: Proceeding):
    """Identifiers of the case's parties, by comparable value."""
    party_ids = case_people.party_ids(proceeding)
    phones, accounts, names = {}, {}, {}
    rows = PartyIdentifier.objects.filter(party_id__in=party_ids).select_related("party").order_by("-verified", "id")
    for i in rows:
        if i.kind == Kind.PHONE and digits(i.value):
            phones.setdefault(digits(i.value), []).append(i)
        elif i.kind in ACCOUNT_KINDS and i.normalized:
            accounts.setdefault(i.normalized, []).append(i)
        elif i.kind in NAME_KINDS and i.normalized:
            names.setdefault(i.normalized, []).append(i)
    for p in Party.objects.filter(id__in=party_ids):  # the party's own name counts as a name
        names.setdefault(_norm_name(p.name), [])
        names[_norm_name(p.name)].append(PartyIdentifier(party=p, kind=Kind.NAME, value=p.name, verified=False))
    return phones, accounts, names


def _hit(i: PartyIdentifier, by: str) -> dict:
    label = CONFIRMED_NAME if by == "name" and i.verified and i.kind in (Kind.CHAT_NAME, Kind.KAKAO_NAME) else BY[by]
    return {"party": {"id": i.party_id, "name": i.party.name}, "by": by, "label": label,
            "identifier": i.value, "verified": bool(i.verified)}


def link(proceeding: Proceeding | None, senders: Iterable[Sender]) -> dict[tuple[str, str], dict]:
    """{(name, phone): {"linked": hit or None, "suggested": [hits]}} for every sender that matches anyone."""
    if proceeding is None:
        return {}
    phones, accounts, names = _index(proceeding)
    out: dict[tuple[str, str], dict] = {}
    for s in senders:
        found: list[dict] = []
        for i in phones.get(digits(s.phone), []) if digits(s.phone) else []:
            found.append(_hit(i, "phone"))
        for i in accounts.get((s.handle or "").lower(), []) if s.handle else []:
            found.append(_hit(i, "account"))
        named = _norm_name(s.name)
        if named and not s.is_self and named not in SELF_WORDS:
            found += [_hit(i, "name") for i in names.get(named, [])]
        if not found:
            continue
        certain = [h for h in found if h["by"] != "name" and h["verified"]]
        parties = {h["party"]["id"] for h in certain}
        linked = certain[0] if len(parties) == 1 else None  # two people with one number: say neither
        seen, suggested = {linked["party"]["id"]} if linked else set(), []
        for h in found:
            if h["party"]["id"] not in seen:
                seen.add(h["party"]["id"])
                suggested.append(h)
        out[s.key] = {"linked": linked, "suggested": suggested}
    return out


class IdentifyError(ValueError):
    pass


@transaction.atomic
def identify(*, proceeding: Proceeding, party_id: int, sender: Sender, platform: str) -> list[str]:
    """Add the sender's number, account and name to a party of this case, as verified identifiers from a chat."""
    if not case_people.is_member(proceeding, party_id):
        raise IdentifyError("Choose a person of this case.")
    wanted = []
    if digits(sender.phone):
        wanted.append((Kind.PHONE, sender.phone))
    if sender.handle:
        wanted.append((Kind.EMAIL if "@" in sender.handle else Kind.TEAMS_ID, sender.handle))
    named = _norm_name(sender.name)
    if named and not sender.is_self and named not in SELF_WORDS:
        wanted.append((Kind.KAKAO_NAME if platform == "kakao" else Kind.CHAT_NAME, sender.name))
    if not wanted:
        raise IdentifyError("This sender has nothing to recognise them by.")
    added = []
    for kind, value in wanted:
        row = PartyIdentifier(party_id=party_id, kind=kind, value=value[:300], source=PartyIdentifier.Source.CHAT,
                              verified=True, note="Confirmed from a chat sender")
        try:
            with transaction.atomic():
                row.save()
            added.append(f"{row.get_kind_display()}: {value}")
        except IntegrityError:
            PartyIdentifier.objects.filter(party_id=party_id, kind=kind, normalized=row.normalized).update(verified=True)
    return added
