"""Read and write API for proceedings and the claim workbench."""

import re

from django.db import IntegrityError, transaction
from django.db.models import Count, Prefetch, Q
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.chronology import services as chronology_services

from . import claim_order, extensions
from . import hooks as case_hooks
from . import parties as party_services
from .roles import counted, show_kept, with_doubles
from .groups import claim_sides
from .models import (
    ClaimIssue,
    Party,
    PleadingParagraph,
    Position,
    Proceeding,
    ProceedingParty,
)

CODE_RE = party_services.CODE_RE


class ProceedingPartySerializer(serializers.ModelSerializer):
    name = serializers.CharField(source="party.name")
    short_name = serializers.CharField(source="party.display_name")
    role_label = serializers.CharField(source="get_role_display")
    party_id = serializers.IntegerField(source="party.id")
    kind = serializers.CharField(source="party.kind")

    class Meta:
        model = ProceedingParty
        fields = [
            "id", "party_id", "name", "short_name", "kind", "role", "role_label", "side",
            "order", "status",
        ]


class ProceedingSerializer(serializers.ModelSerializer):
    parties = ProceedingPartySerializer(many=True)
    claim_count = serializers.IntegerField()

    class Meta:
        model = Proceeding
        fields = [
            "id", "code", "label", "court_file_number", "court", "registry", "title",
            "title_is_custom", "notes", "status", "is_synthetic", "parties", "claim_count", "stage", "stage_name",
        ]

    stage_name = serializers.SerializerMethodField()

    def get_stage_name(self, p: Proceeding) -> str:
        return p.stage.name if p.stage_id else ""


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
    advanced_by = ProceedingPartySerializer(allow_null=True)
    positions = serializers.SerializerMethodField()
    pleaded_at = serializers.SerializerMethodField()
    evidence = serializers.SerializerMethodField()

    class Meta:
        model = ClaimIssue
        fields = [
            "id", "local_id", "title", "status", "order", "advanced_by", "positions", "pleaded_at", "evidence",
            "event_count",
        ]

    event_count = serializers.SerializerMethodField()

    def get_event_count(self, claim: ClaimIssue) -> int:
        return self.context.get("event_counts", {}).get(claim.id, 0)

    def get_positions(self, claim: ClaimIssue) -> list[dict]:
        return [
            {"party_id": p.party_id, "party": p.party.party.display_name, "stance": p.stance}
            for p in claim.positions.all()
            if p.party.proceeding_id == claim.proceeding_id
            and (p.paragraph_id is None or p.paragraph_id in self.context["legacy_ids"])
        ]

    def get_pleaded_at(self, claim: ClaimIssue) -> str | None:
        current = [
            link.paragraph for link in claim.paragraph_links.all()
            if link.paragraph_id in self.context["legacy_ids"] and link.paragraph.version.is_current
        ]
        if not current:
            reg = [
                link.paragraph for link in claim.register_paragraph_links.all()
                if link.paragraph_id in self.context["register_ids"] and link.paragraph.family_version.is_current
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
        .select_related("stage")
        .prefetch_related(
            Prefetch("parties", queryset=counted(ProceedingParty.objects.select_related("party").exclude(
                role__in=party_services.NOT_A_PARTY_ROLES)))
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
    """A party to add: either an existing person/organization (party_id) or a new one (name, kind)."""
    if not isinstance(raw, dict):
        return None, "Each party must be an object."
    party_id = raw.get("party_id")
    if party_id is not None and not isinstance(party_id, int):
        return None, "party_id must be a number."
    name, err = _clean_text(raw, "name", required=party_id is None, max_length=200)
    if err:
        return None, err
    short_name, err = _clean_text(raw, "short_name", required=False, max_length=60)
    if err:
        return None, err
    kind = raw.get("kind") or Party.Kind.PERSON
    if kind not in Party.Kind.values:
        return None, f"kind must be one of: {', '.join(Party.Kind.values)}."
    role = raw.get("role")
    if role in party_services.NOT_A_PARTY_ROLES:
        return None, party_services.WITNESS_MOVED
    if role not in party_services.PARTY_ROLES:
        return None, f"role must be one of: {', '.join(party_services.PARTY_ROLES)}."
    side = raw.get("side")
    if side not in ProceedingParty.Side.values:
        return None, f"side must be one of: {', '.join(ProceedingParty.Side.values)}."
    return {
        "party_id": party_id,
        "create_new": raw.get("create_new") is True,
        "name": name or "",
        "short_name": short_name or "",
        "kind": kind,
        "role": role,
        "side": side,
    }, None


def _attach_party(proceeding: Proceeding, spec: dict) -> tuple[ProceedingParty | None, str | None]:
    if spec.get("party_id"):
        party = Party.objects.filter(pk=spec["party_id"]).first()
        if party is None:
            return None, "That person or organization no longer exists."
    else:
        party = Party.objects.create(
            name=spec["name"],
            kind=spec["kind"],
            short_name=spec["short_name"],
        )
    if ProceedingParty.objects.filter(proceeding=proceeding, party=party, role=spec["role"]).exists():
        return None, f"{party.name} already has the role '{spec['role']}' in this proceeding."
    last = (
        ProceedingParty.objects.filter(proceeding=proceeding, role=spec["role"])
        .order_by("-order").values_list("order", flat=True).first()
    )
    link = ProceedingParty.objects.create(
        proceeding=proceeding,
        party=party,
        role=spec["role"],
        side=spec["side"],
        order=(last or 0) + 1,
        # Before a court file number exists, parties are proposed until a filed pleading names them.
        status=ProceedingParty.Status.NAMED if proceeding.court_file_number else ProceedingParty.Status.PROPOSED,
    )
    party_services.refresh_title(proceeding)
    return link, None


def _file_number_taken(court: str, number: str, *, exclude_pk: int | None = None) -> bool:
    if not number:
        return False
    qs = Proceeding.all_objects.filter(court=court, court_file_number=number)  # a trashed case keeps its number
    if exclude_pk:
        qs = qs.exclude(pk=exclude_pk)
    return qs.exists()


FILE_NUMBER_TAKEN = ("A case with that court and court file number already exists (it may be in the Trash: "
                     "restore or erase it first).")


@api_view(["GET", "POST"])
def proceedings(request: Request) -> Response:
    """GET: all proceedings. POST: start one. Only a label is needed (older clients may send
    just a title); code, court, court file number, title and parties are optional."""
    if request.method == "GET":
        return Response(ProceedingSerializer(_proceedings_queryset(), many=True).data)

    data = request.data if isinstance(request.data, dict) else {}
    label, err = _clean_text(data, "label", required=False, max_length=200)
    if err:
        return Response({"detail": err}, status=400)
    title, err = _clean_text(data, "title", required=False, max_length=300)
    if err:
        return Response({"detail": err}, status=400)
    code, err = _clean_text(data, "code", required=False, max_length=20)
    if err:
        return Response({"detail": err}, status=400)
    label = label or title or code
    if not label:
        return Response({"detail": "label is required."}, status=400)
    if code:
        if not CODE_RE.match(code):
            return Response(
                {"detail": "code must contain only letters, digits, hyphens, or underscores."},
                status=400,
            )
        if not party_services.code_available(code):
            return Response({"detail": f"A proceeding with code '{code}' already exists."}, status=400)
    court_file_number, err = _clean_text(data, "court_file_number", required=False, max_length=60)
    if err:
        return Response({"detail": err}, status=400)
    court, err = _clean_text(data, "court", required=False, max_length=120)
    if err:
        return Response({"detail": err}, status=400)
    registry, err = _clean_text(data, "registry", required=False, max_length=60)
    if err:
        return Response({"detail": err}, status=400)
    notes, err = _clean_text(data, "notes", required=False, max_length=20000)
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

    if _file_number_taken(court or "", court_file_number or ""):
        return Response({"detail": FILE_NUMBER_TAKEN}, status=400)

    try:
        with transaction.atomic():
            proceeding = Proceeding.objects.create(
                label=label,
                code=code or party_services.generate_code(label),
                title=title or "",
                # With no title given, the title follows the parties.
                title_is_custom=bool(title),
                court_file_number=court_file_number or "",
                court=court or "",
                registry=registry or "",
                notes=notes or "",
                status=status_val,
                is_synthetic=False,
            )
            for spec in party_specs:
                _, err = _attach_party(proceeding, spec)
                if err:
                    raise ValueError(err)
            case_hooks.case_started(proceeding, request.user)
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
    """GET also answers for an earlier code; the response carries the current code."""
    if request.method == "GET":
        found = party_services.resolve_proceeding(code)
        if found is None:
            return Response({"detail": "Not found."}, status=404)
        return Response(ProceedingSerializer(_proceedings_queryset().get(pk=found.pk)).data)

    proceeding = get_object_or_404(Proceeding, code=code)
    data = request.data if isinstance(request.data, dict) else {}

    if data.get("is_synthetic") is True and not proceeding.is_synthetic:
        return Response({"detail": "Cannot mark a proceeding as synthetic."}, status=400)

    updates: dict[str, object] = {}
    for field, max_len, required in (
        ("label", 200, True),
        ("title", 300, False),
        ("court_file_number", 60, False),
        ("court", 120, False),
        ("registry", 60, False),
        ("notes", 20000, False),
    ):
        if field in data:
            val, err = _clean_text(data, field, required=required, max_length=max_len)
            if err:
                return Response({"detail": err}, status=400)
            updates[field] = val or ""

    if "title_is_custom" in data:
        if not isinstance(data["title_is_custom"], bool):
            return Response({"detail": "title_is_custom must be true or false."}, status=400)
        updates["title_is_custom"] = data["title_is_custom"]
    elif "title" in updates:
        updates["title_is_custom"] = True
    if updates.get("title_is_custom") is False:
        proceeding.title_is_custom = False
        updates["title"] = party_services.title_from_parties(proceeding)[:300]

    if "status" in data:
        status_val = data.get("status")
        if status_val not in Proceeding.Status.values:
            return Response(
                {"detail": f"status must be one of: {', '.join(Proceeding.Status.values)}."},
                status=400,
            )
        updates["status"] = status_val

    new_code = None
    if "code" in data:
        new_code, err = _clean_text(data, "code", required=True, max_length=20)
        if err:
            return Response({"detail": err}, status=400)
        if not CODE_RE.match(new_code):
            return Response(
                {"detail": "code must contain only letters, digits, hyphens, or underscores."},
                status=400,
            )
        if not party_services.code_available(new_code, for_proceeding=proceeding):
            return Response({"detail": f"The code '{new_code}' is already used."}, status=400)

    new_court = updates.get("court", proceeding.court)
    new_file_number = updates.get("court_file_number", proceeding.court_file_number)
    if _file_number_taken(new_court, new_file_number, exclude_pk=proceeding.pk):
        return Response({"detail": FILE_NUMBER_TAKEN}, status=400)

    try:
        with transaction.atomic():
            if updates:
                for key, value in updates.items():
                    setattr(proceeding, key, value)
                proceeding.save(update_fields=list(updates.keys()))
            if new_code:
                party_services.rename_code(proceeding, new_code)
    except IntegrityError:
        return Response({"detail": FILE_NUMBER_TAKEN}, status=400)

    refreshed = _proceedings_queryset().get(pk=proceeding.pk)
    return Response(ProceedingSerializer(refreshed).data)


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
    # The party can be chosen later (a claim is often recorded before the parties are settled).
    advanced_by = None
    if data.get("advanced_by_id") is not None:
        advanced_by = ProceedingParty.objects.filter(proceeding=proceeding, id=data.get("advanced_by_id")).first()
        if advanced_by is None:
            return Response({"detail": "That party is not in this case."}, status=400)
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
    return Response(ClaimListSerializer(row, context=_claim_list_context(proceeding, [row])).data, status=201)


def _claim_list_context(proceeding, claims):
    legacy, register = extensions.claim_source_ids(proceeding, claims)
    return {
        "legacy_ids": legacy, "register_ids": register, "evidence_counts": extensions.evidence_counts(proceeding),
        "event_counts": claim_order.event_counts(proceeding),
    }


@api_view(["GET", "POST"])
def proceeding_claims(request: Request, code: str) -> Response:
    """GET: the proceeding's allegations. POST {title, advanced_by_id?, notes?}: a new allegation
    with the next A-number; the party may be left for later."""
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "POST":
        return _create_claim(request, proceeding)
    qs = _claims_queryset().filter(proceeding=proceeding)
    if party := request.query_params.get("party"):
        # Claims brought by or against the party, on its own or through a group.
        pp = ProceedingParty.objects.filter(proceeding=proceeding, id=party).first() if party.isdigit() else None
        if pp is None:
            qs = qs.none()
        else:
            same = with_doubles(pp)
            qs = qs.filter(
                Q(advanced_by_id__in=same)
                | Q(party_links__party_id__in=same)
                | Q(party_links__group_id__in=party_services.groups_covering(pp))
            ).distinct()
    if status := request.query_params.get("status"):
        qs = qs.filter(status=status)
    claims = list(qs)
    show_kept((claims, "advanced_by"), ([p for c in claims for p in c.positions.all()], "party"))
    return Response(ClaimListSerializer(claims, many=True, context=_claim_list_context(proceeding, claims)).data)


@api_view(["GET"])
def claim_brief(request: Request, code: str, local_id: str) -> Response:
    """Everything the worksheet needs for one claim, scoped to its proceeding.

    The claim is addressed by proceeding code + case-local ID, so an ID from
    another proceeding cannot be used to reach it.
    """
    claim = get_object_or_404(_claims_queryset(), proceeding__code=code, local_id=local_id)
    proceeding = claim.proceeding
    legacy_ids, _ = extensions.claim_source_ids(proceeding, [claim])
    paragraphs = sorted(
        (link.paragraph for link in claim.paragraph_links.all() if link.paragraph_id in legacy_ids),
        key=lambda p: (not p.version.is_current, p.version.filed_on or p.version.created_at.date()),
    )
    positions = [
        position for position in claim.positions.all()
        if position.party.proceeding_id == proceeding.id and (position.paragraph_id is None or position.paragraph_id in legacy_ids)
    ]
    show_kept(([claim], "advanced_by"), (positions, "party"))
    targets, rows, uses, requires_fact = extensions.worksheet_evidence(claim, request.user)
    sc = extensions.source_scope(proceeding)
    arguments = extensions.arguments_for(proceeding, request.user, claim=claim)
    authorities = extensions.authorities_for_claim(proceeding, claim, sc)
    events = chronology_services.claim_events(proceeding, claim)
    return Response(
        {
            "id": claim.id,
            "proceeding": proceeding.code,
            "local_id": claim.local_id,
            "title": claim.title,
            "status": claim.status,
            "advanced_by": ProceedingPartySerializer(claim.advanced_by).data if claim.advanced_by_id else None,
            # Who the claim is brought by and against: parties and groups, groups expanded.
            "sides": claim_sides(claim),
            "pleaded": ParagraphRefSerializer(paragraphs, many=True).data,
            # Paragraphs of imported pleadings (document register) linked to this allegation.
            "register_pleaded": extensions.claim_register_paragraphs(claim, {p.id for p in paragraphs}),
            "positions": PositionSerializer(positions, many=True).data,
            # Each use carries "paper": the binder leaves in this proceeding that print its page.
            "evidence_targets": targets,
            "evidence_requires_fact": requires_fact,
            "evidence_uses": rows,
            "arguments": arguments,
            "authorities": authorities,
            "events": events,
            "gaps": _gaps(positions, uses, arguments, authorities, events),
        }
    )


def _gaps(positions: list[Position], uses: list, arguments: list, authorities: list, events: list) -> list[str]:
    gaps = [] if uses else ["No evidence linked yet"]
    if any(p.stance == Position.Stance.NOT_ANSWERED for p in positions):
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
