"""Who the people of a case are, for features that look for them (chat names, sender recognition).

Core knows the parties to the claim (``ProceedingParty``). A product module can add the other people it records
for a case, such as lawyers, witnesses and people only mentioned, by registering a ``members`` function at startup
(in its AppConfig.ready), and can offer a way to add a person to a case as "mentioned" with ``register_adder``.
Core never imports the module: without one registered, only the parties to the claim count and no one can be
added from here.
"""

from __future__ import annotations

from collections.abc import Callable

from django.db import IntegrityError, transaction

from .models import Party, PartyIdentifier, Proceeding, ProceedingParty
from .parties import NOT_A_PARTY_ROLES
from .roles import counted

Members = Callable[[Proceeding], dict[int, str]]  # party id -> role label in that case
Adder = Callable[..., str]  # (proceeding=, party=, user=, note=) -> what was recorded, in words

_members: dict[str, Members] = {}
_related_members: dict[str, Callable[[Proceeding], set[int]]] = {}
_adder: list[Adder] = []


class CannotAdd(RuntimeError):
    pass


class NotAMember(ValueError):
    pass


def register_members(name: str, fn: Members) -> None:
    _members[name] = fn


def register_related_members(name: str, fn: Callable[[Proceeding], set[int]]) -> None:
    _related_members[name] = fn


def register_adder(fn: Adder) -> None:
    _adder[:] = [fn]


def members(proceeding: Proceeding) -> dict[int, str]:
    """Every person of the case with how they are involved; parties to the claim first."""
    out: dict[int, str] = {}
    rows = list(counted(ProceedingParty.objects.filter(proceeding=proceeding)))  # a party taken off the claim is still a person
    for pp in rows:
        if pp.role not in NOT_A_PARTY_ROLES:
            out.setdefault(pp.party_id, pp.get_role_display())
    for fn in _members.values():
        for party_id, label in fn(proceeding).items():
            out.setdefault(party_id, label)
    # A witness recorded as a party before witnesses moved to the module's people: the module's record names them
    # first; this older row still counts when there is none (e.g. without a module).
    for pp in rows:
        out.setdefault(pp.party_id, pp.get_role_display())
    return out


def party_ids(proceeding: Proceeding) -> set[int]:
    return set(members(proceeding))


def connected_party_ids(proceeding: Proceeding) -> set[int]:
    """Case participants, their associated organizations and their direct links."""
    from django.db.models import Q

    from .models import PartyLink

    ids = party_ids(proceeding)
    for fn in _related_members.values():
        ids.update(fn(proceeding))
    for left, right in PartyLink.objects.filter(Q(from_party_id__in=ids) | Q(to_party_id__in=ids)).values_list(
        "from_party_id", "to_party_id",
    ):
        ids.update((left, right))
    return ids


def is_member(proceeding: Proceeding, party_id: int) -> bool:
    return party_id in members(proceeding)


NAME_KINDS = (PartyIdentifier.Kind.NAME, PartyIdentifier.Kind.ALIAS, PartyIdentifier.Kind.CHAT_NAME,
              PartyIdentifier.Kind.KAKAO_NAME)


def name_identifiers(ids):
    return (PartyIdentifier.objects.filter(party_id__in=ids, kind__in=NAME_KINDS)
            .exclude(source=PartyIdentifier.Source.AI, verified=False))


def approved_name_terms(proceeding: Proceeding) -> list[tuple[int, str]]:
    """(party id, name as recorded) for the people of this case only, for dictionary matching.

    Each person's name and short name, and their name, alias, chat name and KakaoTalk name identifiers. A name an
    AI suggested and nobody has verified is left out. Read-only: nothing is created or changed.
    """
    ids = party_ids(proceeding)
    out = []
    for party in Party.objects.filter(id__in=ids).only("id", "name", "short_name").order_by("id"):
        out += [(party.id, value) for value in (party.name, party.short_name) if value]
    identifiers = name_identifiers(ids).order_by("party_id", "id")
    out += [(i.party_id, i.value) for i in identifiers.only("party_id", "value")]
    return out


def can_add() -> bool:
    return bool(_adder)


def add_mentioned(*, proceeding: Proceeding, party: Party, user=None, note: str = "") -> str:
    """Record a person as mentioned in this case (proposed), through the product module."""
    if not _adder:
        raise CannotAdd("People can't be added to a case from here in this edition.")
    return _adder[0](proceeding=proceeding, party=party, user=user, note=note)


@transaction.atomic
def create_mentioned_person(*, proceeding: Proceeding, name: str, user=None, note: str = "",
                            kind: str = Party.Kind.PERSON) -> tuple[Party, str]:
    """A new person recorded as mentioned in this case (proposed), on a reviewer's explicit choice.

    Without a product module to record the person in the case, nothing is created (``CannotAdd``). Existing people and
    their roles are never touched.
    """
    name = (name or "").strip()[:200]
    if not name:
        raise ValueError("A name is required.")
    if kind not in Party.Kind.values:
        raise ValueError("Unknown kind of person.")
    person = Party.objects.create(name=name, kind=kind)
    return person, add_mentioned(proceeding=proceeding, party=person, user=user, note=note)


def add_name_identifier(*, proceeding: Proceeding, party_id: int, kind: str, value: str, source: str,
                        verified: bool = True, note: str = "") -> bool:
    """Record a name (or email address) a person of this case is known by. False if they already have it."""
    if kind not in (*NAME_KINDS, PartyIdentifier.Kind.EMAIL):
        raise ValueError("Only names and email addresses can be recorded here.")
    if source not in PartyIdentifier.Source.values:
        raise ValueError("Unknown source.")
    if not is_member(proceeding, party_id):
        raise NotAMember("Choose a person of this case.")
    identifier = PartyIdentifier(party_id=party_id, kind=kind, value=value[:300], source=source, verified=verified,
                                 note=note[:300])
    try:
        with transaction.atomic():
            identifier.save()
    except IntegrityError:
        return False  # already recorded for them
    return True
