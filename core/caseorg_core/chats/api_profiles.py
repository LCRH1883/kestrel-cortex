"""Format profiles, sender names and "what moved" after a re-read.

- ``GET  chats/profiles`` every profile (built-in and your copies) and whether import folders are set.
- ``POST chats/profiles`` {from, label?} duplicates a profile; built-ins can only be copied, not edited.
- ``GET / PATCH chats/profiles/<key>`` {label?, spec?, note?}; a changed spec saves a new version.
- ``GET  proceedings/<code>/chats/<label>/changes?from=&to=&anchors=`` compares two readings.
- ``GET / PUT proceedings/<code>/chats/<label>/people`` {name, phone, display_name, party, note}.
- ``POST proceedings/<code>/chats/<label>/people/identify`` {name, phone, party} adds the sender's number, account
  and name to that person of the case (verified, from a chat) and links the sender to that person in this chat.

Chat views resolve the chat through api._source (documents.scope), like every other chat view.
"""

from __future__ import annotations

from django.db import transaction
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.extraction.models import ExtractionRun

from .api import _source
from .api_anchors import MAX_INCLUDE
from .models import ChatFormatProfile, ChatParticipant, ParticipantMapping
from .parsers import spec as specs
from .services import changes, identities, imports, people, visible
from .services import profiles as svc

READ = (ExtractionRun.Status.READY, ExtractionRun.Status.NEEDS_REVIEW)


def spec_error(exc: specs.SpecError) -> Response:
    return Response({"detail": "Some rules need fixing.", "errors": exc.errors}, status=400)


class DuplicateIn(serializers.Serializer):
    source = serializers.CharField(max_length=60)
    label = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")


class ProfilePatch(serializers.Serializer):
    label = serializers.CharField(max_length=120, required=False, allow_blank=True)
    spec = serializers.JSONField(required=False)
    note = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


@api_view(["GET", "POST"])
@parser_classes([JSONParser])
def profile_list(request: Request) -> Response:
    if request.method == "GET":
        return Response({"profiles": svc.catalog(), "import_folders": bool(imports.import_roots())})
    form = DuplicateIn(data=request.data)
    form.is_valid(raise_exception=True)
    try:
        profile = svc.duplicate(form.validated_data["source"], form.validated_data["label"], request.user)
    except svc.ProfileError as exc:
        return Response({"detail": str(exc)}, status=400)
    except specs.SpecError as exc:
        return spec_error(exc)
    return Response(svc.detail(profile.key), status=201)


@api_view(["GET", "PATCH"])
@parser_classes([JSONParser])
def profile_detail(request: Request, key: str) -> Response:
    if not svc.exists(key):
        return Response({"detail": "No such format profile"}, status=404)
    if request.method == "GET":
        return Response(svc.detail(key))
    pid = svc.custom_id(key)
    if pid is None:
        return Response({"detail": "Built-in formats can't be changed. Make a copy and change that."}, status=403)
    form = ProfilePatch(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    profile = ChatFormatProfile.objects.get(id=pid)
    try:
        if "spec" in d:
            svc.save_version(profile, d["spec"], d["note"], request.user, label=d.get("label"))
        elif d.get("label", "").strip():
            profile.label = d["label"].strip()
            profile.save(update_fields=["label", "updated_at"])
    except specs.SpecError as exc:
        return spec_error(exc)
    return Response(svc.detail(key))


def _gen(raw: str | None) -> int | None:
    return int(raw) if raw and raw.isdigit() else None


@api_view(["GET"])
def chat_changes(request: Request, code: str, label: str) -> Response:
    """?to= (default the current reading) and ?from= (default the reading before it); ?anchors= as annotations."""
    proceeding, source = _source(code, label, request)
    runs = source.version.extraction_runs.filter(status__in=READ, chat_settings__isnull=False)
    qp = request.query_params
    to_gen = _gen(qp.get("to"))
    new = runs.filter(generation=to_gen).first() if to_gen else source.current_run
    if new is None:
        return Response({"detail": "No such reading"}, status=404)
    from_gen = _gen(qp.get("from"))
    old = (runs.filter(generation=from_gen) if from_gen else
           runs.filter(generation__lt=new.generation).order_by("-generation")).first()
    if old is None:
        return Response({"detail": "There is no earlier reading to compare with."}, status=404)
    raw = qp.get("anchors", "")
    ids = [p for p in raw.split(",") if p.strip()]
    if any(not p.strip().isdigit() for p in ids) or len(ids) > MAX_INCLUDE:
        return Response({"detail": f"anchors must be up to {MAX_INCLUDE} comma-separated ids."}, status=400)
    return Response(changes.compare(proceeding=proceeding, source=source, old=old, new=new,
                                    include=[int(p) for p in ids]))


class PersonIn(serializers.Serializer):
    new_person = serializers.CharField(max_length=200, required=False)
    name = serializers.CharField(max_length=200)
    phone = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")
    display_name = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    party = serializers.IntegerField(required=False, allow_null=True, default=None)
    note = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


@api_view(["GET", "PUT"])
@parser_classes([JSONParser])
def chat_people(request: Request, code: str, label: str) -> Response:
    proceeding, source = _source(code, label, request)
    if request.method == "PUT":
        form = PersonIn(data=request.data)
        form.is_valid(raise_exception=True)
        d = form.validated_data
        try:
            with transaction.atomic():
                if "new_person" in d:
                    if d["party"] is not None:
                        return Response({"detail": "Choose an existing person or add a new one."}, status=400)
                    d["party"] = people.create_person(proceeding, d["new_person"], request.user)
                people.set_mapping(proceeding=proceeding, source=source, name=d["name"], phone=d["phone"],
                                   display_name=d["display_name"], party_id=d["party"], note=d["note"],
                                   user=request.user)
        except people.PeopleError as exc:
            return Response({"detail": str(exc)}, status=400)
    return Response(people.people(proceeding, source, visible.source_ids(proceeding)))


class IdentifyIn(serializers.Serializer):
    name = serializers.CharField(max_length=200)
    phone = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")
    party = serializers.IntegerField()


@api_view(["POST"])
@parser_classes([JSONParser])
def chat_people_identify(request: Request, code: str, label: str) -> Response:
    proceeding, source = _source(code, label, request)
    form = IdentifyIn(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    p = ChatParticipant.objects.filter(run_id=source.current_run_id, name=d["name"], phone=d["phone"]).first()
    if p is None:
        return Response({"detail": "No sender with that name in this chat."}, status=400)
    try:
        added = identities.identify(proceeding=proceeding, party_id=d["party"], platform=source.platform,
                                    sender=identities.Sender(p.name, p.phone, p.handle, p.is_self))
    except identities.IdentifyError as exc:
        return Response({"detail": str(exc)}, status=400)
    # In this chat the sender now is that person (a name of your own stays as it was).
    mapping = ParticipantMapping.objects.filter(source=source, name=p.name, phone=p.phone).first()
    people.set_mapping(proceeding=proceeding, source=source, name=p.name, phone=p.phone,
                       display_name=mapping.display_name if mapping else "", party_id=d["party"],
                       note=mapping.note if mapping else "", user=request.user)
    return Response({"added": added, **people.people(proceeding, source, visible.source_ids(proceeding))})
