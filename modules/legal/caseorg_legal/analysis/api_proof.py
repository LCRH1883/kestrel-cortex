"""Proof and argument maps: reasoning steps, premise groups, challenges, and the proof projection.

``proof`` is the read projection; everything else writes reasoning steps and challenges."""

from rest_framework.decorators import api_view
from rest_framework.response import Response

from caseorg_core.cases.roles import show_kept


@api_view(["GET"])
def proof(request, code, **kwargs):
    """``GET analysis/proof?argument=|claim=|element=|inference=`` (exactly one), ``challenges``, ``depth``, ``view``.

    A saved proof view (``view``) supplies scope, challenges and depth unless the query names them, and its
    positions for the nodes returned. Unknown, foreign or hidden records answer the same generic 404.
    """
    from caseorg_core.cases.models import Proceeding

    from .services import graph_views
    from .services import proof as proof_services
    from .services.common import AnalysisError as _AnalysisError

    not_found = Response({"detail": proof_services.NOT_FOUND}, status=404)
    q = request.query_params
    proceeding = Proceeding.objects.filter(code=code).first()
    if proceeding is None:
        return not_found

    def bad(message: str) -> Response:
        return Response({"detail": message, "code": "invalid"}, status=400)

    config: dict = {}
    positions: dict = {}
    if q.get("view"):
        try:
            view = graph_views.view_for(request.user, proceeding, q["view"])
        except _AnalysisError:
            return not_found
        if view.kind != "proof":
            return not_found
        config = view.config or {}
        positions = graph_views.positions_of(view)

    named = [k for k in proof_services.SCOPES if q.get(k)]
    if len(named) > 1:
        return bad("Choose one of argument, claim, element or inference.")
    if named:
        scope_kind, scope_value = named[0], q[named[0]]
    elif isinstance(config.get("scope"), dict) and config["scope"].get("kind") in proof_services.SCOPES:
        scope_kind, scope_value = config["scope"]["kind"], config["scope"].get("id")
    else:
        return bad("Choose one of argument, claim, element or inference.")

    if "challenges" in q:
        if q["challenges"] not in ("0", "1", "true", "false"):
            return bad("'challenges' must be 0 or 1.")
        challenges = q["challenges"] in ("1", "true")
    else:
        challenges = bool(config.get("challenges", True))
    depth = config.get("depth", proof_services.DEFAULT_DEPTH)
    if "depth" in q:
        try:
            depth = int(q["depth"])
        except ValueError:
            return bad(f"'depth' must be a whole number from 0 to {proof_services.MAX_DEPTH}.")
    if isinstance(depth, bool) or not isinstance(depth, int) or not 0 <= depth <= proof_services.MAX_DEPTH:
        return bad(f"'depth' must be a whole number from 0 to {proof_services.MAX_DEPTH}.")

    try:
        return Response(proof_services.build(
            proceeding, scope_kind, scope_value, challenges=challenges, depth=depth, positions=positions,
        ))
    except _AnalysisError as exc:
        if exc.status == 404:
            return not_found
        return Response({"detail": str(exc), "code": exc.code}, status=exc.status)


# ================================================================== WRITES (reasoning steps and challenges)
# Imports kept here so the projection code above stays independent.

from rest_framework import serializers  # noqa: E402
from rest_framework.request import Request  # noqa: E402

from .api import _error, _proceeding, _valid  # noqa: E402
from .models import InferenceChallenge, PremiseGroup, ReasoningSource, ReviewStatus  # noqa: E402
from .services import challenges as challenge_services  # noqa: E402
from .services import inferences as inference_services  # noqa: E402
from .services.common import AnalysisError  # noqa: E402


class RefField(serializers.Field):
    """A record reference: numeric id, or a local id such as "P1" / "I2" / "A12"."""

    def to_internal_value(self, data):
        if isinstance(data, bool) or not isinstance(data, (int, str)) or data == "":
            raise serializers.ValidationError("Give the record's id.")
        return data

    def to_representation(self, value):
        return value


class TypedRefIn(serializers.Serializer):
    kind = serializers.CharField(max_length=20)
    id = RefField()
    note = serializers.CharField(max_length=500, required=False, allow_blank=True)


class GroupIn(serializers.Serializer):
    label = serializers.CharField(max_length=40, required=False, allow_blank=True)
    kind = serializers.ChoiceField(PremiseGroup.Kind.choices, required=False)
    order = serializers.IntegerField(min_value=0, required=False)
    premises = TypedRefIn(many=True, required=False)
    revision = serializers.IntegerField(min_value=1, required=False)


class ReasoningSourceIn(serializers.Serializer):
    evidence_use_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    anchor_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    direction = serializers.ChoiceField(ReasoningSource.Direction.choices, required=False)
    explanation = serializers.CharField(max_length=10000, required=False, allow_blank=True)
    revision = serializers.IntegerField(min_value=1, required=False)


class InferenceIn(serializers.Serializer):
    conclusion = TypedRefIn()
    argument_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    reasoning = serializers.CharField(max_length=10000)
    proponent_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    review_status = serializers.ChoiceField(ReviewStatus.choices, required=False)
    groups = GroupIn(many=True)
    sources = ReasoningSourceIn(many=True, required=False)


class InferenceUpdateIn(serializers.Serializer):
    revision = serializers.IntegerField(min_value=1, required=False)
    conclusion = TypedRefIn(required=False)
    argument_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    reasoning = serializers.CharField(max_length=10000, required=False)
    proponent_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    review_status = serializers.ChoiceField(ReviewStatus.choices, required=False)


class PremiseIn(serializers.Serializer):
    kind = serializers.CharField(max_length=20)
    id = RefField()
    note = serializers.CharField(max_length=500, required=False, allow_blank=True)
    revision = serializers.IntegerField(min_value=1, required=False)


class PremiseUpdateIn(serializers.Serializer):
    note = serializers.CharField(max_length=500, required=False, allow_blank=True)
    order = serializers.IntegerField(min_value=0, required=False)
    group_id = serializers.IntegerField(min_value=1, required=False)
    revision = serializers.IntegerField(min_value=1, required=False)


class ChallengerIn(serializers.Serializer):
    kind = serializers.CharField(max_length=20)
    id = RefField()


class ChallengeIn(serializers.Serializer):
    target = RefField()
    target_premise_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    kind = serializers.ChoiceField(InferenceChallenge.Kind.choices)
    by = ChallengerIn(required=False, allow_null=True)
    reasoning = serializers.CharField(max_length=10000)
    proponent_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    review_status = serializers.ChoiceField(ReviewStatus.choices, required=False)
    sources = ReasoningSourceIn(many=True, required=False)


class ChallengeUpdateIn(serializers.Serializer):
    revision = serializers.IntegerField(min_value=1, required=False)
    target_premise_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    kind = serializers.ChoiceField(InferenceChallenge.Kind.choices, required=False)
    by = ChallengerIn(required=False, allow_null=True)
    reasoning = serializers.CharField(max_length=10000, required=False)
    proponent_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    review_status = serializers.ChoiceField(ReviewStatus.choices, required=False)


def _body(request: Request) -> dict:
    return request.data if isinstance(request.data, dict) else {}


def _step_out(proceeding, step, status: int = 200) -> Response:
    show_kept(([step], "proponent"))
    payload = inference_services.inference_payload(step, inference_services.Reasoning(proceeding))
    return Response(payload, status=status)


# ------------------------------------------------------------------ reasoning steps


@api_view(["GET", "POST"])
def inferences(request: Request, code: str) -> Response:
    """GET ?argument=<id>&claim=<A12>&element=<id>&proposition=<P1|id> lists visible steps; POST creates one."""
    proceeding = _proceeding(code)
    if request.method == "GET":
        q = request.query_params
        return Response(inference_services.list_inferences(
            proceeding, argument=q.get("argument"), claim=q.get("claim"), element=q.get("element"),
            proposition=q.get("proposition"),
        ))
    data = _valid(InferenceIn, request.data)
    try:
        step = inference_services.create_inference(proceeding=proceeding, user=request.user, data=data)
    except AnalysisError as exc:
        return _error(exc)
    return _step_out(proceeding, step, 201)


@api_view(["GET", "PATCH", "DELETE"])
def inference_detail(request: Request, code: str, local_id: str) -> Response:
    proceeding = _proceeding(code)
    rs = inference_services.Reasoning(proceeding)
    try:
        step = inference_services.inference_or_404(proceeding, local_id, rs)
        if request.method == "DELETE":
            inference_services.delete_inference(proceeding=proceeding, step=step, rs=rs)
            return Response(status=204)
        if request.method == "PATCH":
            data = _valid(InferenceUpdateIn, request.data, partial=True)
            step = inference_services.update_inference(proceeding=proceeding, step=step, data=data)
    except AnalysisError as exc:
        return _error(exc)
    return _step_out(proceeding, step)


@api_view(["POST"])
def inference_groups(request: Request, code: str, local_id: str) -> Response:
    proceeding = _proceeding(code)
    data = _valid(GroupIn, request.data)
    try:
        step = inference_services.inference_or_404(proceeding, local_id)
        step = inference_services.add_group(proceeding=proceeding, step=step, data=data)
    except AnalysisError as exc:
        return _error(exc)
    return _step_out(proceeding, step, 201)


@api_view(["PATCH", "DELETE"])
def group_detail(request: Request, code: str, group_id: int) -> Response:
    proceeding = _proceeding(code)
    rs = inference_services.Reasoning(proceeding)
    try:
        group = inference_services.group_or_404(proceeding, group_id, rs)
        if request.method == "DELETE":
            step = inference_services.delete_group(proceeding=proceeding, group=group, data=_body(request))
        else:
            data = _valid(GroupIn, request.data, partial=True)
            data.pop("premises", None)
            step = inference_services.update_group(proceeding=proceeding, group=group, data=data)
    except AnalysisError as exc:
        return _error(exc)
    return _step_out(proceeding, step)


@api_view(["POST"])
def group_premises(request: Request, code: str, group_id: int) -> Response:
    proceeding = _proceeding(code)
    rs = inference_services.Reasoning(proceeding)
    data = _valid(PremiseIn, request.data)
    try:
        group = inference_services.group_or_404(proceeding, group_id, rs)
        step = inference_services.add_premise(proceeding=proceeding, group=group, data=data, rs=rs)
    except AnalysisError as exc:
        return _error(exc)
    return _step_out(proceeding, step, 201)


@api_view(["PATCH", "DELETE"])
def premise_detail(request: Request, code: str, premise_id: int) -> Response:
    proceeding = _proceeding(code)
    rs = inference_services.Reasoning(proceeding)
    try:
        premise = inference_services.premise_or_404(proceeding, premise_id, rs)
        if request.method == "DELETE":
            step = inference_services.delete_premise(proceeding=proceeding, premise=premise, data=_body(request))
        else:
            data = _valid(PremiseUpdateIn, request.data, partial=True)
            step = inference_services.update_premise(proceeding=proceeding, premise=premise, data=data, rs=rs)
    except AnalysisError as exc:
        return _error(exc)
    return _step_out(proceeding, step)


@api_view(["POST"])
def inference_sources(request: Request, code: str, local_id: str) -> Response:
    proceeding = _proceeding(code)
    rs = inference_services.Reasoning(proceeding)
    data = _valid(ReasoningSourceIn, request.data)
    try:
        step = inference_services.inference_or_404(proceeding, local_id, rs)
        step = inference_services.add_source(proceeding=proceeding, step=step, user=request.user, data=data, rs=rs)
    except AnalysisError as exc:
        return _error(exc)
    return _step_out(proceeding, step, 201)


@api_view(["DELETE"])
def source_detail(request: Request, code: str, source_id: int) -> Response:
    """Removes a cited passage; answers the owner (a step's InferencePayload, or a challenge) with its new revision."""
    proceeding = _proceeding(code)
    rs = inference_services.Reasoning(proceeding)
    try:
        source = inference_services.source_or_404(proceeding, source_id, rs)
        owner = inference_services.remove_source(proceeding=proceeding, source=source, data=_body(request))
        if isinstance(owner, InferenceChallenge):
            c = challenge_services.challenge_or_404(proceeding, owner.id, inference_services.Reasoning(proceeding))
            return Response(challenge_services.challenge_payload(c))
        step = inference_services.inference_or_404(proceeding, owner.local_id)
    except AnalysisError as exc:
        return _error(exc)
    return _step_out(proceeding, step)


# ------------------------------------------------------------------ challenges


@api_view(["GET", "POST"])
def challenges(request: Request, code: str) -> Response:
    """GET ?target=<I1> lists visible challenges (to one step); POST raises one."""
    proceeding = _proceeding(code)
    try:
        if request.method == "GET":
            return Response(challenge_services.list_challenges(proceeding, target=request.query_params.get("target")))
        data = _valid(ChallengeIn, request.data)
        c = challenge_services.create_challenge(proceeding=proceeding, user=request.user, data=data)
    except AnalysisError as exc:
        return _error(exc)
    return Response(challenge_services.challenge_payload(c), status=201)


@api_view(["GET", "PATCH", "DELETE"])
def challenge_detail(request: Request, code: str, challenge_id: int) -> Response:
    proceeding = _proceeding(code)
    rs = inference_services.Reasoning(proceeding)
    try:
        c = challenge_services.challenge_or_404(proceeding, challenge_id, rs)
        if request.method == "DELETE":
            challenge_services.delete_challenge(c)
            return Response(status=204)
        if request.method == "PATCH":
            data = _valid(ChallengeUpdateIn, request.data, partial=True)
            c = challenge_services.update_challenge(proceeding=proceeding, challenge=c, data=data, rs=rs)
    except AnalysisError as exc:
        return _error(exc)
    return Response(challenge_services.challenge_payload(c))


@api_view(["POST"])
def challenge_sources(request: Request, code: str, challenge_id: int) -> Response:
    proceeding = _proceeding(code)
    rs = inference_services.Reasoning(proceeding)
    data = _valid(ReasoningSourceIn, request.data)
    try:
        c = challenge_services.challenge_or_404(proceeding, challenge_id, rs)
        c = challenge_services.add_source(proceeding=proceeding, challenge=c, user=request.user, data=data, rs=rs)
    except AnalysisError as exc:
        return _error(exc)
    return Response(challenge_services.challenge_payload(c), status=201)
