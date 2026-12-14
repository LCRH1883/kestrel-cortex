"""Read-only attribution for the structured participants of a scoped email."""

from collections import defaultdict

from caseorg_core.cases import case_people
from caseorg_core.cases.models import PartyIdentifier
from caseorg_core.cases.party_models import normalize_identifier
from caseorg_core.correspondence.models import CorrespondenceParticipant, EmailMessage
from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion

Role = CorrespondenceParticipant.Role
HEADER_ROLES = (Role.FROM, Role.SENDER, Role.TO, Role.CC, Role.BCC)
MAX_PARTICIPANTS = 200


def preview(proceeding, version):
    if version.kind != DocumentVersion.Kind.EMAIL:
        return None
    message = EmailMessage.objects.filter(
        native_version_id=version.pk, native_version__in=scope.all_visible_versions(proceeding),
        correspondence__evidence_item_id=version.evidence_item_id,
        parse_status__in=(EmailMessage.ParseStatus.PARSED, EmailMessage.ParseStatus.PARTIAL),
    ).only("correspondence_id").first()
    if message is None:
        return {"matches": [], "limited": False}

    rows = list(CorrespondenceParticipant.objects.filter(
        correspondence_id=message.correspondence_id, role__in=HEADER_ROLES,
    ).exclude(address="").order_by("role", "position", "pk").values_list("role", "address")[:MAX_PARTICIPANTS + 1])
    kind = PartyIdentifier.Kind.EMAIL
    addresses = [(role, address, normalize_identifier(kind, address)) for role, address in rows[:MAX_PARTICIPANTS]]
    verified = defaultdict(dict)
    if addresses:
        identifiers = PartyIdentifier.objects.filter(
            party_id__in=case_people.party_ids(proceeding), kind=kind, verified=True,
            normalized__in={normalized for _, _, normalized in addresses if normalized},
        ).values_list("normalized", "party_id", "party__name")
        for normalized, party_id, name in identifiers:
            verified[normalized][party_id] = name

    matches = []
    seen = set()
    for role, address, normalized in addresses:
        owners = verified.get(normalized, {})
        key = (role, normalized)
        if len(owners) != 1 or key in seen:
            continue
        seen.add(key)
        (party_id, name), = owners.items()
        matches.append({"header": role, "address": address, "person": {"id": party_id, "name": name}})
    return {"matches": matches, "limited": len(rows) > MAX_PARTICIPANTS}
