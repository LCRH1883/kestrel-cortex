"""What the correspondence views share: finding a visible message, its visible parts, and safe response headers."""

import re

from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404

from caseorg_core.cases import extensions
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope
from caseorg_core.documents.api import latest_run, run_summary
from caseorg_core.extraction.models import ExtractionRun

from .models import Correspondence, EmailMessage, MimePart
from .services import ingest, render, visibility

PATH_RE = re.compile(r"^\d+(\.\d+){0,20}$")


# ---------------------------------------------------------------- visibility helpers


def _proceeding(code: str) -> Proceeding:
    return get_object_or_404(Proceeding, code=code)


def _message_or_404(proceeding: Proceeding, label: str) -> EmailMessage:
    item = scope.item_or_404(proceeding, label)
    if item.area != ingest.AREA:
        raise Http404("No such correspondence in this proceeding")
    msg = (
        EmailMessage.objects.select_related("correspondence__evidence_item", "native_version__blob")
        .filter(correspondence__evidence_item=item)
        .first()
    )
    if msg is None or not scope.visible_versions(proceeding, item).filter(pk=msg.native_version_id).exists():
        raise Http404("No such correspondence in this proceeding")
    return msg


def _child_versions(proceeding, msg: EmailMessage, parts: list[MimePart]) -> dict[str, dict]:
    links = {
        link.locator: link
        for link in visibility.child_links(proceeding).filter(
            parent_version=msg.native_version
        ).select_related("child_version__blob")
    }
    out = {}
    for part in parts:
        if not part.child_item_id:
            continue
        link = links.get(part.path)
        if not link or link.child_item_id != part.child_item_id:
            continue
        version = link.child_version
        out[part.path] = {
            "label": part.child_item.label,
            "title": part.child_item.title,
            "version": version.number,
            "kind": version.kind,
            "media_type": version.blob.media_type,
            "size": version.blob.size,
            "sha256": version.blob.sha256,
            "extraction": run_summary(latest_run(version)),
            "occurrence": link.occurrence,
            "binder_locations": extensions.placements_for(proceeding, version),
        }
    return out


def _who(corr: Correspondence, roles=("from",)) -> list[dict]:
    return [
        {"name": p.display_name, "address": p.address}
        for p in corr.participants.all()
        if p.role in roles
    ]


# ---------------------------------------------------------------- safe HTML and part bytes


def _secure(resp: HttpResponse) -> HttpResponse:
    resp["Content-Security-Policy"] = render.CSP
    resp["X-Content-Type-Options"] = "nosniff"
    resp["Referrer-Policy"] = "no-referrer"
    resp["Cache-Control"] = "private, no-store"
    resp["Cross-Origin-Resource-Policy"] = "same-origin"
    return resp


def _text_blocks(msg: EmailMessage):
    run = (msg.native_version.extraction_runs.filter(status=ExtractionRun.Status.READY, profile=ingest.TEXT_PROFILE)
           .order_by("-generation").first())
    return list(run.blocks.all()) if run else []
