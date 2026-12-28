"""Review changes and cite both versions in the same locked transaction."""

from django.db import transaction
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .api import _investigation
from .evidence_api import ReceiptSerializer
from .file_compare import compare_files, preserve_file_changes, verified_pair
from .read_original import MAX_PAGES
from .report_models import MAX_REPORT_FINDINGS


class ComparisonFields(serializers.Serializer):
    other_original = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    page = serializers.IntegerField(min_value=1, max_value=MAX_PAGES, required=False)
    other_page = serializers.IntegerField(min_value=1, max_value=MAX_PAGES, required=False)


class Selection(ComparisonFields):
    change_keys = serializers.ListField(child=serializers.RegexField(r"\A[a-f0-9]{64}\Z"),
                                        min_length=1, max_length=MAX_REPORT_FINDINGS)

    def validate_change_keys(self, keys):
        if len(keys) != len(set(keys)):
            raise serializers.ValidationError("Choose each change only once.")
        return keys


@never_cache
@api_view(["GET", "POST"])
@transaction.atomic
def compare(request, investigation_id, source_id):
    save = request.method == "POST"
    inv = _investigation(request.user, investigation_id, lock=save)
    form = Selection(data=request.data) if save else ComparisonFields(data=request.query_params)
    form.is_valid(raise_exception=True)
    fields = form.validated_data
    sources = verified_pair(inv, request.user, source_id, fields["other_original"], lock=save)
    result, choices, pins = compare_files(inv, request.user, sources, fields.get("page"), fields.get("other_page"))
    if not save:
        return Response({**result, "left": ReceiptSerializer(sources[0]).data, "right": ReceiptSerializer(sources[1]).data})
    keys = fields["change_keys"]
    if any(key not in choices for key in keys):
        return Response({"detail": "The selected changes no longer match. Review the file comparison again."}, status=409)
    ids, created = preserve_file_changes(inv, request.user, sources, [choices[key] for key in keys], pins)
    return Response({"ids": ids}, status=201 if created else 200)
