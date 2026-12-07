"""Read and write API for proceedings and the claim workbench."""

import re

from django.db import IntegrityError, transaction
from django.db.models import Count, Prefetch
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_legal.arguments import services as evidence_services
from caseorg_legal.arguments.sources import SourceScope
from caseorg_legal.authorities import services as authority_services
from caseorg_legal.register.claim_paragraphs import claim_register_paragraphs
from caseorg_core.chronology import services as chronology_services

from .models import (
    ClaimIssue,
    Party,
    PleadingParagraph,
    Position,
    Proceeding,
    ProceedingParty,
)

CODE_RE = re.compile(r"^[A-Za-z0-9_-]+$")


class ProceedingPartySerializer(serializers.ModelSerializer):
    name = serializers.CharField(source="party.name")
    short_name = serializers.CharField(source="party.display_name")
    role_label = serializers.CharField(source="get_role_display")

    class Meta:
        model = ProceedingParty
        fields = ["id", "name", "short_name", "role", "role_label", "side"]


class ProceedingSerializer(serializers.ModelSerializer):
    parties = ProceedingPartySerializer(many=True)
    claim_count = serializers.IntegerField()

    class Meta:
        model = Proceeding
        fields = [
            "id", "code", "court_file_number", "court", "registry", "title", "status",
            "is_synthetic", "parties", "claim_count",
        ]


class ParagraphRefSerializer(serializers.ModelSerializer):
    version_id = serializers.IntegerField(source="version.id")
    version_title = serializers.CharField(source="version.title")
    doc_type = serializers.CharField(source="version.get_doc_type_display")
    filed_on = serializers.DateField(source="version.filed_on")
    version_status = serializers.CharField(source="version.status")
    is_current = serializers.BooleanField(source="version.is_current")

    class Meta:
        model = PleadingParagraph
        fields = [
            "id", "label", "part", "text", "version_id", "version_title", "doc_type",
            "filed_on", "version_status", "is_current",
        ]


class PositionSerializer(serializers.ModelSerializer):
    party = ProceedingPartySerializer()
    stance_label = serializers.CharField(source="get_stance_display")
    paragraph = ParagraphRefSerializer(allow_null=True)

    class Meta:
        model = Position
        fields = ["id", "party", "stance", "stance_label", "summary", "paragraph"]


class ClaimListSerializer(serializers.ModelSerializer):
    advanced_by = ProceedingPartySerializer()
    positions = serializers.SerializerMethodField()
    pleaded_at = serializers.SerializerMethodField()
    evidence = serializers.SerializerMethodField()

    class Meta:
        model = ClaimIssue
        fields = ["id", "local_id", "title", "status", "advanced_by", "positions", "pleaded_at", "evidence"]

    def get_positions(self, claim: ClaimIssue) -> list[dict]:
        return [
            {"party_id": p.party_id, "party": p.party.party.display_name, "stance": p.stance}
            for p in claim.positions.all()
        ]

    def get_pleaded_at(self, claim: ClaimIssue) -> str | None:
        current = [l.paragraph for l in claim.paragraph_links.all() if l.paragraph.version.is_current]
        if not current:
            reg = [
                l.paragraph for l in claim.register_paragraph_links.all() if l.paragraph.family_version.is_current
            ]
            if not reg:
                return None
            para = reg[0]
            return f"{para.family_version.family.display_label} ¶ {para.label}"
        para = current[0]
        return f"{para.version.get_doc_type_display()} ¶ {para.label}"

    def get_evidence(self, claim: ClaimIssue) -> dict:
        # Counts of uses still permitted in this proceeding (scope applied at read time).
        counts = self.context.get("evidence_counts", {}).get(claim.id, {})
        return {
            "supports": counts.get("supports", 0),
            "contradicts": counts.get("contradicts", 0),
            "context": counts.get("context", 0),
        }


def _claims_queryset():
    return ClaimIssue.objects.select_related("proceeding", "advanced_by__party").prefetch_related(
        Prefetch("positions", queryset=Position.objects.select_related("party__party")),
        Prefetch(
            "paragraph_links__paragraph",
            queryset=PleadingParagraph.objects.select_related("version__superseded_by"),
        ),
        "register_paragraph_links__paragraph__family_version__family",
    )


def _proceedings_queryset():
    return (
        Proceeding.objects.annotate(claim_count=Count("claims", distinct=True))
        .prefetch_related(
            Prefetch("parties", queryset=ProceedingParty.objects.select_related("party"))
        )
    )


def _clean_text(data: dict, field: str, *, required: bool, max_length: int) -> tuple[str | None, str | None]:
    raw = data.get(field)
    if raw is None:
        if required:
            return None, f"{field} is required."
        return None, None
    if not isinstance(raw, str):
        return None, f"{field} must be a string."
    value = raw.strip()
    if required and not value:
        return None, f"{field} is required."
    if len(value) > max_length:
        return None, f"{field} must be at most {max_length} characters."
    return value, None


def _validate_party_payload(raw: object) -> tuple[dict | None, str | None]:
    if not isinstance(raw, dict):
        return None, "Each party must be an object."
    name, err = _clean_text(raw, "name", required=True, max_length=200)
    if err:
        return None, err
    short_name, err = _clean_text(raw, "short_name", required=False, max_length=60)
    if err:
        return None, err
    kind = raw.get("kind") or Party.Kind.PERSON
    if kind not in Party.Kind.values:
        return None, f"kind must be one of: {', '.join(Party.Kind.values)}."
    role = raw.get("role")
    if role not in ProceedingParty.Role.values:
        return None, f"role must be one of: {', '.join(ProceedingParty.Role.values)}."
    side = raw.get("side")
    if side not in ProceedingParty.Side.values:
        return None, f"side must be one of: {', '.join(ProceedingParty.Side.values)}."
    return {
        "name": name,
        "short_name": short_name or "",
        "kind": kind,
        "role": role,
        "side": side,
    }, None


def _attach_party(proceeding: Proceeding, spec: dict) -> tuple[ProceedingParty | None, str | None]:
    party = Party.objects.filter(name=spec["name"], kind=spec["kind"]).first()
    if party is None:
        party = Party.objects.create(
            name=spec["name"],
            kind=spec["kind"],
            short_name=spec["short_name"],
        )
    if ProceedingParty.objects.filter(proceeding=proceeding, party=party, role=spec["role"]).exists():
        return None, f"{party.name} already has the role '{spec['role']}' in this proceeding."
    link = ProceedingParty.objects.create(
        proceeding=proceeding,
        party=party,
        role=spec["role"],
        side=spec["side"],
    )
    return link, None


@api_view(["GET", "POST"])
def proceedings(request: Request) -> Response:
    if request.method == "GET":
        return Response(ProceedingSerializer(_proceedings_queryset(), many=True).data)

    data = request.data if isinstance(request.data, dict) else {}
    code, err = _clean_text(data, "code", required=True, max_length=20)
    if err:
        return Response({"detail": err}, status=400)
    if not CODE_RE.match(code):
        return Response(
            {"detail": "code must contain only letters, digits, hyphens, or underscores."},
            status=400,
        )
    title, err = _clean_text(data, "title", required=True, max_length=300)
    if err:
        return Response({"detail": err}, status=400)
    court_file_number, err = _clean_text(data, "court_file_number", required=True, max_length=60)
    if err:
        return Response({"detail": err}, status=400)
    court, err = _clean_text(data, "court", required=True, max_length=120)
    if err:
        return Response({"detail": err}, status=400)
    registry, err = _clean_text(data, "registry", required=False, max_length=60)
    if err:
        return Response({"detail": err}, status=400)
    status_val = data.get("status") or Proceeding.Status.ACTIVE
    if status_val not in Proceeding.Status.values:
        return Response(
            {"detail": f"status must be one of: {', '.join(Proceeding.Status.values)}."},
            status=400,
        )

    raw_parties = data.get("parties")
    party_specs: list[dict] = []
    if raw_parties is not None:
        if not isinstance(raw_parties, list):
            return Response({"detail": "parties must be a list."}, status=400)
        for item in raw_parties:
            spec, err = _validate_party_payload(item)
            if err:
                return Response({"detail": err}, status=400)
            party_specs.append(spec)

    if Proceeding.objects.filter(code=code).exists():
        return Response({"detail": f"A proceeding with code '{code}' already exists."}, status=400)
    if Proceeding.objects.filter(court=court, court_file_number=court_file_number).exists():
        return Response(
            {"detail": "A proceeding with that court and court file number already exists."},
            status=400,
        )

    try:
        with transaction.atomic():
            proceeding = Proceeding.objects.create(
                code=code,
                title=title,
                court_file_number=court_file_number,
                court=court,
                registry=registry or "",
                status=status_val,
                is_synthetic=False,
            )
            for spec in party_specs:
                _, err = _attach_party(proceeding, spec)
                if err:
                    raise ValueError(err)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    except IntegrityError:
        return Response(
            {"detail": "Proceeding code or court file number already exists."},
            status=400,
        )

    created = _proceedings_queryset().get(pk=proceeding.pk)
    return Response(ProceedingSerializer(created).data, status=201)


@api_view(["GET", "PATCH"])
def proceeding_detail(request: Request, code: str) -> Response:
    if request.method == "GET":
        proceeding = get_object_or_404(_proceedings_queryset(), code=code)
        return Response(ProceedingSerializer(proceeding).data)

    proceeding = get_object_or_404(Proceeding, code=code)
    data = request.data if isinstance(request.data, dict) else {}

    if data.get("is_synthetic") is True and not proceeding.is_synthetic:
        return Response({"detail": "Cannot mark a proceeding as synthetic."}, status=400)

    updates: dict[str, str] = {}
    for field, max_len, required in (
        ("title", 300, True),
        ("court_file_number", 60, True),
        ("court", 120, True),
        ("registry", 60, False),
    ):
        if field in data:
            val, err = _clean_text(data, field, required=required, max_length=max_len)
            if err:
                return Response({"detail": err}, status=400)
            updates[field] = val or ""

    if "status" in data:
        status_val = data.get("status")
        if status_val not in Proceeding.Status.values:
            return Response(
                {"detail": f"status must be one of: {', '.join(Proceeding.Status.values)}."},
                status=400,
            )
        updates["status"] = status_val

    new_court = updates.get("court", proceeding.court)
    new_file_number = updates.get("court_file_number", proceeding.court_file_number)
    if (
        Proceeding.objects.exclude(pk=proceeding.pk)
        .filter(court=new_court, court_file_number=new_file_number)
        .exists()
    ):
        return Response(
            {"detail": "A proceeding with that court and court file number already exists."},
            status=400,
        )

    if updates:
        for key, value in updates.items():
            setattr(proceeding, key, value)
        try:
            proceeding.save(update_fields=list(updates.keys()))
        except IntegrityError:
            return Response(
                {"detail": "A proceeding with that court and court file number already exists."},
                status=400,
            )

    refreshed = _proceedings_queryset().get(pk=proceeding.pk)
    return Response(ProceedingSerializer(refreshed).data)


@api_view(["POST"])
def proceeding_parties(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    spec, err = _validate_party_payload(request.data)
    if err:
        return Response({"detail": err}, status=400)
    try:
        with transaction.atomic():
            _, err = _attach_party(proceeding, spec)
            if err:
                return Response({"detail": err}, status=400)
    except IntegrityError:
        return Response(
            {"detail": "That party already has that role in this proceeding."},
            status=400,
        )
    refreshed = _proceedings_queryset().get(pk=proceeding.pk)
    return Response(ProceedingSerializer(refreshed).data, status=201)


def next_claim_local_id(proceeding: Proceeding) -> str:
    """Next "A<n>" ID in a proceeding (IDs in other forms, e.g. B9, are left alone)."""
    numbers = [
        int(m.group(1))
        for lid in ClaimIssue.objects.filter(proceeding=proceeding).values_list("local_id", flat=True)
        if (m := re.fullmatch(r"A(\d+)", lid))
    ]
    return f"A{max(numbers, default=0) + 1}"


def _create_claim(request: Request, proceeding: Proceeding) -> Response:
    data = request.data if isinstance(request.data, dict) else {}
    title, err = _clean_text(data, "title", required=True, max_length=300)
    if err:
        return Response({"detail": err}, status=400)
    advanced_by = ProceedingParty.objects.filter(proceeding=proceeding, id=data.get("advanced_by_id")).first()
    if advanced_by is None:
        return Response({"detail": "Choose the party advancing this allegation."}, status=400)
    notes, err = _clean_text(data, "notes", required=False, max_length=5000)
    if err:
        return Response({"detail": err}, status=400)
    with transaction.atomic():
        # Lock the proceeding row so two requests can't take the same A-number.
        Proceeding.objects.select_for_update().filter(pk=proceeding.pk).first()
        claim = ClaimIssue.objects.create(
            proceeding=proceeding,
            local_id=next_claim_local_id(proceeding),
            title=title,
            advanced_by=advanced_by,
            order=ClaimIssue.objects.filter(proceeding=proceeding).count() + 1,
            notes=notes or "",
        )
    row = _claims_queryset().get(pk=claim.pk)
    counts = evidence_services.counts_by_claim(proceeding)
    return Response(ClaimListSerializer(row, context={"evidence_counts": counts}).data, status=201)


@api_view(["GET", "POST"])
def proceeding_claims(request: Request, code: str) -> Response:
    """GET: the proceeding's allegations. POST {title, advanced_by_id, notes?}: a new allegation
    with the next A-number."""
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "POST":
        return _create_claim(request, proceeding)
    qs = _claims_queryset().filter(proceeding=proceeding)
    if party := request.query_params.get("party"):
        qs = qs.filter(advanced_by_id=party)
    if status := request.query_params.get("status"):
        qs = qs.filter(status=status)
    counts = evidence_services.counts_by_claim(proceeding)
    return Response(ClaimListSerializer(qs, many=True, context={"evidence_counts": counts}).data)


@api_view(["GET"])
def claim_brief(request: Request, code: str, local_id: str) -> Response:
    """Everything the worksheet needs for one claim, scoped to its proceeding.

    The claim is addressed by proceeding code + case-local ID, so an ID from
    another proceeding cannot be used to reach it.
    """
    claim = get_object_or_404(_claims_queryset(), proceeding__code=code, local_id=local_id)
    paragraphs = sorted(
        (l.paragraph for l in claim.paragraph_links.all()),
        key=lambda p: (not p.version.is_current, p.version.filed_on or p.version.created_at.date()),
    )
    proceeding = claim.proceeding
    uses = evidence_services.visible_uses(proceeding, claim=claim)
    sc = SourceScope(proceeding)
    arguments = evidence_services.arguments_for(proceeding, request.user, claim=claim)
    authorities = authority_services.uses_for_claim(proceeding, claim, sc)
    events = chronology_services.claim_events(proceeding, claim)
    return Response(
        {
            "id": claim.id,
            "proceeding": proceeding.code,
            "local_id": claim.local_id,
            "title": claim.title,
            "status": claim.status,
            "advanced_by": ProceedingPartySerializer(claim.advanced_by).data,
            "pleaded": ParagraphRefSerializer(paragraphs, many=True).data,
            # Paragraphs of imported pleadings (document register) linked to this allegation.
            "register_pleaded": claim_register_paragraphs(claim, {p.id for p in paragraphs}),
            "positions": PositionSerializer(claim.positions.all(), many=True).data,
            # Each use carries "paper": the binder leaves in this proceeding that print its page.
            "evidence_uses": [evidence_services.use_payload_with_paper(u, request.user) for u in uses],
            "arguments": arguments,
            "authorities": authorities,
            "events": events,
            "gaps": _gaps(claim, uses, arguments, authorities, events),
        }
    )


def _gaps(claim: ClaimIssue, uses: list, arguments: list, authorities: list, events: list) -> list[str]:
    gaps = [] if uses else ["No evidence linked yet"]
    if any(p.stance == Position.Stance.NOT_ANSWERED for p in claim.positions.all()):
        gaps.append("A party has not answered this allegation")
    if uses and not any(u.direction == "contradicts" for u in uses):
        gaps.append("No contrary evidence linked: check what the other side relies on")
    if arguments and not any(a["side"] == "opposing" for a in arguments):
        gaps.append("No opposing argument recorded")
    if arguments and not authorities:
        gaps.append("No authority cited")
    if events and not any(e.get("claim_role") == "core" and e["dated"] for e in events):
        gaps.append("No dated core event")
    return gaps
