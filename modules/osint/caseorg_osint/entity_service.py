"""Create immutable entity observations from saved evidence and record reversible identity decisions."""
import hashlib
import unicodedata

from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import APIException, ValidationError

from .documents import scope
from .entity_models import Entity, EntityMatch
from .entity_scope import entity_evidence, match_groups, readable_entities, readable_matches


class ReviewConflict(APIException):
    status_code = 409
    default_code = "identity_conflict"


def name_key(text):
    normalized = unicodedata.normalize("NFKC", text).casefold()
    words = "".join(c if c.isalnum() or unicodedata.category(c).startswith("M") else " " for c in normalized)
    return " ".join(words.split())


def namespace_key(namespace):
    return " ".join(unicodedata.normalize("NFKC", namespace).casefold().split())


def identity_fields(kind, label, aliases, namespace, identifier):
    if kind not in Entity.Kind.values:
        raise ValidationError({"kind": "Choose an entity type."})
    if not label.strip() or len(label) > 240 or not name_key(label):
        raise ValidationError({"label": "Choose a name with letters or digits, up to 240 characters."})
    if any(not name_key(alias) or len(alias) > 240 for alias in aliases):
        raise ValidationError({"aliases": "Each alias needs a name of up to 240 characters."})
    if bool(namespace.strip()) != bool(identifier.strip()) or len(identifier) > 240 or len(namespace) > 512:
        raise ValidationError({"identifier": "Provide a namespace and an identifier of up to 240 characters together."})
    digest = ""
    if identifier:
        pair = namespace_key(namespace) + "\x00" + unicodedata.normalize("NFC", identifier.strip())
        digest = hashlib.sha256(pair.encode()).hexdigest()
    return dict(kind=kind, label=label, aliases=aliases, namespace=namespace, identifier=identifier,
                name_keys=list(dict.fromkeys(name_key(s) for s in (label, *aliases))), identifier_key=digest)


def from_anchor(investigation, user, *, request_id, anchor_id, kind, label, aliases=(), namespace="",
                identifier="", identifier_anchor_id=None):
    fields = identity_fields(kind, label, list(aliases), namespace, identifier)
    if identifier_anchor_id and not identifier:
        raise ValidationError({"identifier_anchor_id": "Supply the identifier supported by this citation."})
    fields.update(anchor_id=anchor_id, identifier_anchor_id=identifier_anchor_id or (anchor_id if identifier else None))
    existing = Entity.objects.filter(investigation=investigation, request_id=request_id).first()
    if existing is not None:
        get_object_or_404(readable_entities(investigation, user), pk=existing.pk)
        entity_evidence(existing, investigation, user)
        if any(getattr(existing, key) != value for key, value in fields.items()):
            raise ReviewConflict("This request ID belongs to a different entity. Start a new request.")
        return existing, False
    row = Entity(investigation=investigation, request_id=request_id, **fields)
    entity_evidence(row, investigation, user)
    row.save()
    return row, True


def from_record(investigation, user, *, dataset_id, record, kind, namespace="", verified_originals=None):
    """Caller holds the investigation lock. Hash each distinct original once per atomic batch."""
    dataset = get_object_or_404(scope.datasets(investigation, user), pk=dataset_id)
    row = get_object_or_404(dataset.records, number=record)
    label_column = dataset.mapping["label"]
    id_column = dataset.mapping.get("identifier")
    identifier = row.values[id_column] if id_column is not None else ""
    if identifier.strip():
        source = dataset.acquisition
        namespace = namespace.strip() or f"{source.publisher or source.series} / {dataset.columns[id_column]}"
    else:
        namespace, identifier = "", ""
    fields = identity_fields(kind, row.values[label_column], [], namespace, identifier)
    existing = readable_entities(investigation, user).filter(record=row).first()
    if existing:
        entity_evidence(existing, investigation, user, verified_originals=verified_originals)
        if existing.kind != kind or namespace_key(existing.namespace) != namespace_key(namespace):
            raise ReviewConflict("This record already has an entity with a different type or identifier namespace.")
        return existing, False

    columns = [label_column, id_column] if identifier else [label_column]
    anchors = scope.pin_record_cells(investigation, user, row, columns, verified_originals=verified_originals)
    entity = Entity(investigation=investigation, record=row, anchor=anchors[label_column],
                    identifier_anchor=anchors[id_column] if identifier else None, **fields)
    entity.save()
    return entity, True


def compare(left, right):
    reasons = []
    if left.identifier_key and left.identifier_key == right.identifier_key:
        reasons.append("Same identifier in the same namespace.")
    names = set(left.name_keys).intersection(right.name_keys)
    if names:
        reasons.append("Matching normalized names." if name_key(left.label) == name_key(right.label)
                       else "A normalized alias matches a name or alias.")
    conflicting = bool(left.identifier_key and right.identifier_key and
                       namespace_key(left.namespace) == namespace_key(right.namespace)
                       and left.identifier_key != right.identifier_key)
    if conflicting:
        reasons.append("Identifiers differ in the same namespace.")
    if left.kind != right.kind:
        reasons.append("These observations have different entity types.")
    if not reasons:
        reasons.append("No shared normalized name, alias or typed identifier.")
    return reasons, conflicting


def possible_matches(entity, allowed, groups, reviews):
    """Use the name and typed identifier indexes for this observation; bound the review list."""
    terms = Q(name_keys__overlap=entity.name_keys)
    if entity.identifier_key:
        terms |= Q(identifier_key=entity.identifier_key)
    reviewed = reviews.filter(undone_at__isnull=True)
    same_group = groups.resolved[entity.pk]
    unavailable = [pk for pk, group in groups.resolved.items()
                   if group == same_group or tuple(sorted((group, same_group))) in groups.separate]
    matches = (allowed.filter(terms, kind=entity.kind).exclude(pk__in=unavailable)
               .exclude(pk__in=reviewed.filter(left=entity).values("right_id"))
               .exclude(pk__in=reviewed.filter(right=entity).values("left_id")))
    if entity.identifier_key:
        matches = matches.annotate(same_identifier=Q(identifier_key=entity.identifier_key)).order_by("-same_identifier", "pk")
    else:
        matches = matches.order_by("pk")
    return matches[:50]


def decide(investigation, user, entity_id, other_id, decision, reason):
    if entity_id == other_id:
        raise ValidationError({"other_id": "Choose a second entity."})
    allowed = readable_entities(investigation, user)
    left_id, right_id = sorted((entity_id, other_id))
    left, right = (get_object_or_404(allowed, pk=pk) for pk in (left_id, right_id))
    verified = set()
    for entity in (left, right):
        entity_evidence(entity, investigation, user, verified_originals=verified)
    existing = readable_matches(investigation, allowed).filter(left=left, right=right, undone_at__isnull=True).first()
    if existing:
        if (existing.decision, existing.reason) != (decision, reason):
            raise ReviewConflict("Undo the existing decision before recording another.")
        return existing, False
    if decision == EntityMatch.Decision.ACCEPT and left.kind != right.kind:
        raise ValidationError({"other_id": "Only observations of the same entity type can be matched."})
    groups = match_groups(investigation, user)
    if left_id not in groups.resolved or right_id not in groups.resolved:
        raise Http404
    pair = tuple(sorted((groups.resolved[left_id], groups.resolved[right_id])))
    if decision == EntityMatch.Decision.ACCEPT and pair in groups.separate:
        raise ReviewConflict("An active decision keeps these identity groups separate. Review it before matching.")
    if decision == EntityMatch.Decision.REJECT and pair[0] == pair[1]:
        raise ReviewConflict("These observations are connected by accepted matches. Undo the connecting matches first.")
    return EntityMatch.objects.create(investigation=investigation, left=left, right=right, decision=decision,
                                      reason=reason, reviewer=user), True


def undo(investigation, user, entity_id, decision_id):
    allowed = readable_entities(investigation, user)
    row = get_object_or_404(readable_matches(investigation, allowed).filter(Q(left_id=entity_id) | Q(right_id=entity_id)),
                            pk=decision_id)
    checked = set()
    for entity in (row.left, row.right):
        entity_evidence(entity, investigation, user, verified_originals=checked)
    if row.undone_at is None:
        row.undone_at = timezone.now()
        row.save(update_fields=["undone_at"])
    return row
