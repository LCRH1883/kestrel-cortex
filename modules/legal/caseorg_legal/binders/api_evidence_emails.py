"""Place selected evidence emails as one change to a draft edition."""

from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from caseorg_core.documents import numbering, scope
from caseorg_core.documents.models import DocumentVersion

from . import services
from .api import _edition, _error, _proceeding


class EmailRef(serializers.Serializer):
    label = serializers.CharField(max_length=40)
    version = serializers.IntegerField(min_value=1)


class PlaceEmails(serializers.Serializer):
    emails = EmailRef(many=True, allow_empty=False)
    volume = serializers.IntegerField(min_value=1)
    tab = serializers.CharField(max_length=20, allow_blank=True)
    leaf_start = serializers.IntegerField(min_value=1)

    def validate_emails(self, emails):
        if len({row["label"] for row in emails}) != len(emails):
            raise serializers.ValidationError("Select each email only once.")
        return emails


@api_view(["POST"])
def place_emails(request, code, edition_id):
    case = _proceeding(code)
    edition = _edition(case, edition_id)
    form = PlaceEmails(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    cursor = data["leaf_start"]
    visible = scope.all_visible_versions(case).filter(evidence_item__area=numbering.EVIDENCE_AREA)
    try:
        with transaction.atomic():
            for email in data["emails"]:
                version = get_object_or_404(
                    visible, evidence_item__label=email["label"], number=email["version"],
                    kind=DocumentVersion.Kind.EMAIL,
                )
                result = services.place_family(
                    edition, proceeding=case, parent_version=version, volume=data["volume"],
                    tab=data["tab"], leaf_start=cursor, include_attachments=False,
                )
                cursor = result["next_leaf"]
    except (services.MappingError, services.FrozenEditionError) as exc:
        return _error(exc)
    except IntegrityError:
        return Response({"detail": "Those leaves overlap an existing mapping."}, status=400)
    return Response({"next_leaf": cursor}, status=201)
