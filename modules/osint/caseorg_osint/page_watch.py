"""Opt-in checks of specific captured pages. A queued check never carries evidence or URLs."""
from datetime import timedelta
from hashlib import sha256
from http.client import HTTPException
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django_q.models import Schedule
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.exceptions import APIException
from rest_framework.response import Response

from . import acquisitions, public_page
from .analyst_models import PageWatch
from .api import _investigation
from .browser_packet import read_packet
from .documents import scope
from .original_models import Acquisition


def pause(source):
    PageWatch.objects.filter(Q(source=source) | Q(latest=source)).update(active=False)


def visible(inv, user):
    allowed = scope.originals(inv, user)
    return PageWatch.objects.filter(source__in=allowed, latest__in=allowed).select_related("source", "latest")


def summary(row, inv, user):
    prior = row.latest.previous_id if row.latest_id != row.source_id else None
    if prior and not scope.originals(inv, user).filter(pk=prior).exists():
        prior = None
    return {"source": row.source_id, "title": row.source.title, "url": row.source.url,
            "latest": row.latest_id, "before": prior or row.source_id, "checked": row.checked,
            "changed": row.changed, "due": row.due, "interval": row.interval, "active": row.active, "error": row.error}


@never_cache
@api_view(["GET"])
def watches(request, investigation_id):
    inv = _investigation(request.user, investigation_id)
    return Response([summary(row, inv, request.user) for row in visible(inv, request.user).order_by("-changed", "due")])


class Action(serializers.Serializer):
    action = serializers.ChoiceField(choices=("enable", "pause", "check", "review", "remove"))
    interval = serializers.ChoiceField(choices=(24, 168), default=24)
    latest = serializers.IntegerField(min_value=1, required=False)


@never_cache
@api_view(["POST"])
@transaction.atomic
def change(request, investigation_id, source_id):
    inv = _investigation(request.user, investigation_id, lock=True)
    source = scope.original(source_id, inv, request.user, lock=True)
    if source.kind != Acquisition.Kind.BROWSER:
        raise Http404
    form = Action(data=request.data)
    form.is_valid(raise_exception=True)
    fields = form.validated_data
    action = fields["action"]
    row = visible(inv, request.user).select_for_update(of=("self",)).filter(source=source).first()
    if action == "enable":
        if inv.status != "open":
            raise serializers.ValidationError({"detail": "Reopen the investigation first."})
        try:
            public_page.address(source.url)
        except ValueError as exc:
            raise serializers.ValidationError({"detail": str(exc)}) from exc
        if not row:
            if PageWatch.objects.filter(source=source).exists():
                raise serializers.ValidationError({"detail": "Restore access to the last snapshot first."})
            row = PageWatch(source=source, latest=source)
        row.active = True
        row.interval = fields["interval"]
        Schedule.objects.get_or_create(name="OSINT public page checks", defaults={
            "func": "caseorg_osint.page_watch.dispatch", "schedule_type": Schedule.MINUTES, "minutes": 5,
            "repeats": -1, "next_run": timezone.now() + timedelta(minutes=5)})
    elif not row:
        raise Http404
    elif action == "pause":
        row.active = False
    elif action == "remove":
        row.delete()
        return Response({"removed": True})
    elif action == "review":
        if row.latest_id != fields.get("latest"):
            return Response({"detail": "A newer snapshot is available."}, status=409)
        row.changed = False
    elif not row.active:
        raise serializers.ValidationError({"detail": "Resume monitoring before checking."})
    if action in ("enable", "check"):
        row.due = timezone.now()
        row.error = ""
    row.save()
    if action in ("enable", "check"):
        transaction.on_commit(lambda: enqueue(row.pk))
    return Response(summary(row, inv, request.user))


def enqueue(pk):
    from django_q.tasks import async_task
    async_task("caseorg_osint.page_watch.check", pk, save=False)


def dispatch():
    due = PageWatch.objects.filter(active=True, due__lte=timezone.now()).order_by("due")
    for pk in due.values_list("pk", flat=True)[:50]:
        enqueue(pk)


def check(pk):
    watch = PageWatch.objects.select_related("source__investigation__owner").filter(pk=pk, active=True).first()
    if not watch:
        return
    user = watch.source.investigation.owner
    now = timezone.now()
    claim = now + timedelta(minutes=15)
    if watch.due > now or not PageWatch.objects.filter(pk=pk, active=True, due=watch.due).update(due=claim):
        return
    current = PageWatch.objects.filter(pk=pk, active=True, due=claim)
    try:
        inv, source = scope.worker_original(watch.source_id, user)
        if not source or inv.status != "open" or not visible(inv, user).filter(pk=pk).exists():
            current.update(active=False)
            return
        with scope.verified_stream(source) as stream:
            packet = read_packet(stream, verify_image=False)
            if packet.url != source.url:
                raise ValueError
            digest = sha256(packet.html.encode()).hexdigest()
        if watch.latest_id != source.pk:
            latest = scope.original(watch.latest_id, inv, user)
            with scope.verified_stream(latest):
                digest = latest.sha256
        if not current.exists():
            return
        raw = public_page.fetch(source.url)
        with transaction.atomic():
            inv, source = scope.worker_original(watch.source_id, user, lock=True)
            if not source or inv.status != "open" or not current.exists():
                return
            row = get_object_or_404(visible(inv, user), pk=pk)
            if sha256(raw).hexdigest() != digest:
                fields = {"request_id": uuid4(), "title": source.title[:220] + " · page snapshot",
                          "url": source.url, "captured_at": timezone.now(),
                          "limitations": "Public HTTPS response. No scripts, cookies or external resources."}
                if row.latest_id != source.pk:
                    fields["previous"] = row.latest_id
                row.latest, _ = acquisitions.capture(inv, user, SimpleUploadedFile("snapshot.html", raw), fields)
                row.changed = True
            row.checked = timezone.now()
            row.due = row.checked + timedelta(hours=row.interval)
            row.error = ""
            row.save()
    except (ValueError, OSError, HTTPException, APIException, Http404):
        current.update(checked=now, due=now + timedelta(hours=watch.interval),
                       error="Check failed. Verify the original and the public HTTPS address. Redirects are blocked.")
