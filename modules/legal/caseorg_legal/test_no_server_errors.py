"""Every screen's data loads without a server error: GET every API route of the app on the demo data (synthetic)
and fail on any 5xx. Each request runs in a transaction that is rolled back, so reads that save something leave
nothing behind. Routes that stream or build large files are left out."""

import itertools
import re

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import transaction
from django.test import Client
from django.urls import URLPattern, URLResolver, get_resolver

SKIP = ("stream", "/events", "/sse", "mcp", "download-all", "export.zip", "settings/backups/run")
INT_NAMES = {"pk", "number", "version", "n"}


def _walk(resolver, prefix=""):
    for p in resolver.url_patterns:
        if isinstance(p, URLResolver):
            yield from _walk(p, prefix + str(p.pattern))
        elif isinstance(p, URLPattern):
            yield prefix + str(p.pattern)


def _urls(pattern: str, samples: dict[str, list[str]]):
    names = re.findall(r"<(?:(\w+):)?(\w+)>", pattern)
    choices = []
    for conv, name in names:
        if name in samples:
            choices.append(samples[name] or ["x"])
        elif conv == "int" or name.endswith("id") or name in INT_NAMES:
            choices.append(["1", "2"])
        else:
            choices.append(["x"])
    for combo in itertools.product(*choices):
        url = pattern
        for (_, name), value in zip(names, combo):
            url = re.sub(r"<(?:\w+:)?%s>" % name, value, url, count=1)
        yield "/" + url


@pytest.mark.django_db
def test_no_get_route_answers_a_server_error(isolated_vault, monkeypatch):
    from caseorg_core.documents.models import EvidenceItem
    from caseorg_core.cases.models import Proceeding

    monkeypatch.setenv("DEMO_USERNAME", "sweeper")
    monkeypatch.setenv("DEMO_PASSWORD", "a-long-test-password")
    call_command("seed_demo")
    user = get_user_model().objects.get(username="sweeper")
    user.is_staff = True
    user.save(update_fields=["is_staff"])
    samples = {
        "code": list(Proceeding.objects.order_by("id").values_list("code", flat=True)[:2]),
        "label": list(EvidenceItem.objects.order_by("id").values_list("label", flat=True)[:4]),
        "area": ["court_documents"],
    }
    client = Client(raise_request_exception=False)
    client.force_login(user)
    failures, count = [], 0
    for pattern in _walk(get_resolver()):
        if not pattern.startswith("api/") or any(s in pattern for s in SKIP):
            continue
        for url in list(_urls(pattern, samples))[:24]:
            count += 1
            with transaction.atomic():
                response = client.get(url, HTTP_ACCEPT="application/json")
                transaction.set_rollback(True)
            if response.status_code >= 500:
                failures.append(f"{url} -> {response.status_code} {response.content[:200]!r}")
    assert count > 500, f"only {count} requests: the route walk broke"
    assert not failures, "Server errors:\n" + "\n".join(failures)
