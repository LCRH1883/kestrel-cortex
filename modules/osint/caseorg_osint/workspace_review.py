"""Compare cited observations on demand without creating cross-workspace records."""
from collections import defaultdict
import re
import unicodedata

from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .api import _investigation
from .documents import scope
from .entity_scope import entity_evidence, readable_entities, resolved_ids
from .profile_service import readable_attributes
from .reports import readable_findings
from .timeline import readable_events, event_records


def key(text):
    text = " ".join(unicodedata.normalize("NFKC", text).casefold().split())
    if re.fullmatch(r"[+()\d .-]+", text) and len(re.sub(r"\D", "", text)) >= 7:
        return re.sub(r"\D", "", text)
    return text


def contact(field):
    return {"telephone": "phone", "phone number": "phone", "mobile": "phone",
            "e-mail": "email", "email address": "email", "street address": "address"}.get(field, field)


class Review:
    def __init__(self, user):
        self.user = user
        self.checked = set()
        self.shared = defaultdict(dict)
        self.claims = defaultdict(list)
        self.limited = False

    def row(self, inv, label, anchors):
        return {"investigation": inv.pk, "title": inv.title, "label": label,
                "sources": [{"file": a.acquisition_id, "anchor": a.pk} for a in anchors]}

    def citations(self, inv, row):
        return [scope.verify_anchor(c.anchor_id, inv, self.user, verified_originals=self.checked)
                for c in row.citations.all()]

    def bounded(self, rows):
        for i, row in enumerate(rows.order_by("pk")[:501]):
            if i == 500:
                self.limited = True
                break
            yield row

    def entities(self, inv, compare):
        entities = {}
        roots = {} if compare else resolved_ids(inv, self.user)
        for entity in self.bounded(readable_entities(inv, self.user)):
            anchors = entity_evidence(entity, inv, self.user, verified_originals=self.checked)
            entities[entity.pk] = entity
            row = self.row(inv, entity.label, anchors)
            for label in dict.fromkeys([entity.label, *entity.aliases]):
                kind = {"place": "address"}.get(entity.kind, entity.kind)
                self.shared[kind, key(label)]["entity", entity.pk] = row
            if entity.identifier:
                namespace = contact(key(entity.namespace))
                observation = self.row(inv, f"{entity.label} · {entity.namespace} · {entity.identifier}", anchors)
                self.shared[namespace, key(entity.identifier)]["entity", entity.pk] = observation
                self.claims["Different identifiers", entity.kind, key(entity.label), namespace].append(
                    (key(entity.identifier), observation))
        for attr in self.bounded(readable_attributes(inv, self.user).prefetch_related("citations")):
            if attr.entity_id not in entities:
                continue
            entity = entities[attr.entity_id]
            field = contact(key(attr.name))
            row = self.row(inv, f"{entity.label} · {attr.name} · {attr.value}", self.citations(inv, attr))
            if field in ("address", "phone", "email"):
                self.shared[field, key(attr.value)]["attribute", attr.pk] = row
            if not compare:
                self.claims["Different " + field, roots[entity.pk], field].append((key(attr.value), row))

    def statements(self, inv):
        for finding in self.bounded(readable_findings(inv, self.user).prefetch_related("citations")):
            sources = self.citations(inv, finding)
            if not sources:
                continue
            row = self.row(inv, finding.title + " · " + finding.body[:240], sources)
            row["finding"] = finding.pk
            self.claims["Different statements", key(finding.title)].append((key(finding.body), row))
            for cite, anchor in zip(finding.citations.all(), sources):
                if cite.role in ("supports", "contradicts"):
                    side = self.row(inv, finding.title + " · " + cite.role, [anchor])
                    side["finding"] = finding.pk
                    self.claims["Opposing uses of one citation", anchor.pk].append((cite.role, side))
                    self.claims["Opposing sources", finding.pk].append((cite.role, side))
        events = readable_events(inv, self.user).filter(precision="day")
        bounded = list(self.bounded(events))
        event_records(events.filter(pk__in=[e.pk for e in bounded]), inv, self.user, verified_originals=self.checked)
        for event in bounded:
            row = self.row(inv, f"{event.title} · {event.date_start}", self.citations(inv, event))
            self.claims["Different dates", key(event.title)].append((event.date_start, row))

    def pairs(self, compare):
        if compare:
            for (kind, value), group in self.shared.items():
                entries = list(group.values())
                if value and len({r["investigation"] for r in entries}) > 1:
                    yield {"reason": f"Shared {kind} · {value}", "rows": entries}
        else:
            for group, claims in self.claims.items():
                if len({v for v, _ in claims}) > 1:
                    yield {"reason": group[0], "rows": [row for _, row in claims]}


@never_cache
@api_view(["GET"])
def review(request, investigation_id):
    inv = _investigation(request.user, investigation_id)
    other = request.query_params.get("other")
    review = Review(request.user)
    review.entities(inv, bool(other))
    if other:
        pk = serializers.IntegerField(min_value=1, max_value=2**63-1).run_validation(other)
        if pk == inv.pk:
            raise serializers.ValidationError("Choose two different investigations.")
        review.entities(_investigation(request.user, pk), True)
    else:
        review.statements(inv)
    return Response({"groups": list(review.pairs(bool(other))), "limited": review.limited})
