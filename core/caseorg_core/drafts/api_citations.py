"""The citation check of a saved draft, and its one-at-a-time fixes."""

from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from . import citation_check, citation_fix, policy
from .api_shared import KEY_RE, _blocked, _ctx, _document, _proceeding, _revision, document_payload


@api_view(["GET"])
def draft_citations(request: Request, code: str, draft_id: int) -> Response:
    """The citation check of the saved draft: every place that names a source, and what the app found there."""
    proceeding = _proceeding(code)
    doc = _document(proceeding, draft_id)
    return Response(citation_check.check(request.user, proceeding, doc.head))


class CitationSourceForm(serializers.Serializer):
    anchor_id = serializers.IntegerField(min_value=1, required=False)
    label = serializers.CharField(max_length=30, required=False)
    version = serializers.IntegerField(min_value=1, required=False)
    page = serializers.IntegerField(min_value=1, required=False)

    def validate(self, data):
        if not data.get("anchor_id") and not (data.get("label") and data.get("version")):
            raise serializers.ValidationError("Choose a source.")
        return data


class CitationFixForm(serializers.Serializer):
    revision = serializers.IntegerField(min_value=1)
    key = serializers.CharField(max_length=60)
    action = serializers.ChoiceField(citation_fix.ACTIONS)
    idempotency_key = serializers.RegexField(KEY_RE)
    source = CitationSourceForm(required=False)

    def validate(self, data):
        if data["action"] == citation_fix.SET_SOURCE and not data.get("source"):
            raise serializers.ValidationError("Choose a source.")
        return data


@api_view(["POST"])
def fix_citation(request: Request, code: str, draft_id: int) -> Response:
    """One fix from the citation check, saved as a new revision (a tracked change in a Word draft)."""
    proceeding = _proceeding(code)
    doc = _document(proceeding, draft_id)
    visible, ev = _ctx(request, proceeding)
    decision = ev.evaluate(doc.head, policy.UI)
    if not decision.allowed:
        return _blocked(decision, "it is read-only until the source is permitted again or its use is approved")
    form = CitationFixForm(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    try:
        result = citation_fix.fix(request.user, proceeding, doc, **data)
    except citation_fix.Refused as exc:
        return Response({"detail": str(exc)}, status=exc.status)
    doc = _document(proceeding, draft_id)
    # A fresh look at the sources: the fix may have linked one.
    payload = document_payload(doc, _revision(doc, result.revision.number), *_ctx(request, proceeding))
    return Response({**payload, "replayed": result.replayed})
