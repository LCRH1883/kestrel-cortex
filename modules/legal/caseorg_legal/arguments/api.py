"""Evidence-use API: link a passage to a claim, list a claim's uses, remove your own."""

from django.db.models import ProtectedError
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.citations.api import anchor_in_scope

from . import services
from .models import Argument, ArgumentEvidence, EvidenceUse

MAX_ANCHOR_FILTER = 500


class UseIn(serializers.Serializer):
    claim = serializers.CharField(max_length=20, required=False, allow_blank=True)
    proposition = serializers.CharField(max_length=20, required=False, allow_blank=True)
    anchor_id = serializers.IntegerField(min_value=1)
    direction = serializers.ChoiceField(EvidenceUse.Direction.choices)
    explanation = serializers.CharField(required=False, allow_blank=True, max_length=5000, default="")
    acquisition_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)


@api_view(["GET", "POST"])
def evidence_uses(request: Request, code: str) -> Response:
    """GET ?label=&v= lists this proceeding's uses of one source (reader highlights); ?anchors=1,2 only
    the uses of those passages (chat annotations count them)."""
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "GET":
        filters = {}
        if label := request.query_params.get("label"):
            filters["anchor__version__evidence_item__label"] = label
        if v := request.query_params.get("v"):
            if not v.isdigit():
                return Response({"detail": "v must be a version number."}, status=400)
            filters["anchor__version__number"] = int(v)
        if (raw := request.query_params.get("anchors")) is not None:
            ids = [p.strip() for p in raw.split(",") if p.strip()]
            if any(not p.isdigit() for p in ids) or len(ids) > MAX_ANCHOR_FILTER:
                return Response(
                    {"detail": f"anchors must be at most {MAX_ANCHOR_FILTER} comma-separated ids."}, status=400
                )
            filters["anchor_id__in"] = [int(p) for p in ids]
        uses = services.visible_uses(proceeding, **filters)
        return Response([services.use_payload(u, request.user) for u in uses])

    form = UseIn(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    if not data.get("claim") and not data.get("proposition"):
        return Response({"detail": "Choose an allegation or a proposition."}, status=400)
    claim = proposition = None
    if data.get("claim"):
        claim = get_object_or_404(ClaimIssue, proceeding=proceeding, local_id=data["claim"])
    if data.get("proposition"):
        from caseorg_legal.analysis.models import FactualProposition

        proposition = get_object_or_404(FactualProposition, proceeding=proceeding, local_id=data["proposition"])
    anchor = anchor_in_scope(proceeding, data["anchor_id"])
    try:
        use = services.create_use(
            proceeding=proceeding, claim=claim, proposition=proposition, anchor=anchor, direction=data["direction"],
            explanation=data.get("explanation") or "", user=request.user,
            acquisition_id=data.get("acquisition_id"),
        )
    except services.UseError as exc:
        body = {"detail": str(exc)}
        if exc.existing is not None:
            # The same passage of the same file is already linked through another item: offer to open it.
            body.update(code="same_file_linked", existing_use=services.use_payload(exc.existing, request.user))
        return Response(body, status=exc.status)
    return Response(services.use_payload(use, request.user), status=201)


@api_view(["DELETE"])
def evidence_use_detail(request: Request, code: str, use_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    use = next(iter(services.visible_uses(proceeding, id=use_id)), None)
    if use is None:
        raise Http404("No such evidence use")
    if use.author_id != request.user.id:
        return Response({"detail": "Only the person who linked this passage can remove it."}, status=403)
    try:
        use.delete()
    except ProtectedError:
        return Response(
            {"detail": "A chronology account, event relationship, reasoning step or challenge cites this link. Remove or re-source it first."}, status=409
        )
    return Response(status=204)


@api_view(["GET"])
def claim_uses(request: Request, code: str, local_id: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    claim = get_object_or_404(ClaimIssue, proceeding=proceeding, local_id=local_id)
    return Response([services.use_payload(u, request.user) for u in services.visible_uses(proceeding, claim=claim)])


# ------------------------------------------------------------------ arguments


class ArgumentIn(serializers.Serializer):
    side = serializers.ChoiceField(Argument.Side.choices, required=False)
    party_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    title = serializers.CharField(max_length=300)
    text = serializers.CharField(required=False, allow_blank=True, max_length=20000)
    open_questions = serializers.CharField(required=False, allow_blank=True, max_length=5000)
    status = serializers.ChoiceField(Argument.Status.choices, required=False)
    order = serializers.IntegerField(min_value=0, required=False)


class ArgumentEvidenceIn(serializers.Serializer):
    use_id = serializers.IntegerField(min_value=1)
    role = serializers.ChoiceField(ArgumentEvidence.Role.choices)
    note = serializers.CharField(required=False, allow_blank=True, max_length=5000, default="")


def _argument_or_404(proceeding: Proceeding, argument_id: int) -> Argument:
    # Addressed through the proceeding, so another proceeding's argument is a 404.
    return get_object_or_404(
        Argument.objects.select_related("claim", "party__party", "author", "proceeding"),
        id=argument_id, proceeding=proceeding,
    )


def _one(proceeding: Proceeding, argument_id: int, user) -> dict:
    return services.arguments_for(proceeding, user, id=argument_id)[0]


@api_view(["GET"])
def arguments_list(request: Request, code: str) -> Response:
    """GET ?claim=A12 — this proceeding's arguments, each with its permitted evidence and pinpoints."""
    proceeding = get_object_or_404(Proceeding, code=code)
    filters = {}
    if claim := request.query_params.get("claim"):
        filters["claim__local_id"] = claim
    return Response(services.arguments_for(proceeding, request.user, **filters))


@api_view(["GET", "POST"])
def claim_arguments(request: Request, code: str, local_id: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    claim = get_object_or_404(ClaimIssue, proceeding=proceeding, local_id=local_id)
    if request.method == "GET":
        return Response(services.arguments_for(proceeding, request.user, claim=claim))
    form = ArgumentIn(data=request.data)
    form.is_valid(raise_exception=True)
    try:
        argument = services.create_argument(
            proceeding=proceeding, claim=claim, user=request.user, data=dict(form.validated_data)
        )
    except services.UseError as exc:
        return Response({"detail": str(exc)}, status=exc.status)
    return Response(_one(proceeding, argument.id, request.user), status=201)


@api_view(["GET", "PATCH", "DELETE"])
def argument_detail(request: Request, code: str, argument_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    argument = _argument_or_404(proceeding, argument_id)
    if request.method == "GET":
        return Response(_one(proceeding, argument.id, request.user))
    if request.method == "DELETE":
        argument.delete()  # evidence and pinpoint links are join rows and go with it
        return Response(status=204)
    form = ArgumentIn(data=request.data, partial=True)
    form.is_valid(raise_exception=True)
    try:
        services.update_argument(argument=argument, data=dict(form.validated_data))
    except services.UseError as exc:
        return Response({"detail": str(exc)}, status=exc.status)
    return Response(_one(proceeding, argument.id, request.user))


@api_view(["GET"])
def argument_evidence_options(request: Request, code: str, argument_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    argument = _argument_or_404(proceeding, argument_id)
    return Response(
        [services.use_payload(use, request.user) for use in services.argument_evidence_options(argument)],
        headers={"Cache-Control": "private, no-store"},
    )


@api_view(["POST"])
def argument_evidence(request: Request, code: str, argument_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    argument = _argument_or_404(proceeding, argument_id)
    form = ArgumentEvidenceIn(data=request.data)
    form.is_valid(raise_exception=True)
    try:
        services.link_argument_evidence(argument=argument, **form.validated_data)
    except services.UseError as exc:
        return Response({"detail": str(exc)}, status=exc.status)
    return Response(_one(proceeding, argument.id, request.user), status=201)


@api_view(["DELETE"])
def argument_evidence_detail(request: Request, code: str, argument_id: int, link_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    argument = _argument_or_404(proceeding, argument_id)
    get_object_or_404(ArgumentEvidence, id=link_id, argument=argument).delete()
    return Response(status=204)
