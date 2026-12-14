"""Shared pytest fixtures for the legal workflow (arguments, authorities, chronology).

Builds the synthetic world layer by layer, the same order as seed_demo, without
the slower unrelated layers (drafts, review, correspondence).
"""

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from rest_framework.test import APIClient

from caseorg_core.cases.models import Proceeding

PASSWORD = "a-long-test-password"
LAYERS = [
    "caseorg_core.documents.seed",
    "caseorg_core.citations.seed",
    "caseorg_legal.authorities.seed",
    "caseorg_core.chronology.seed",
    "caseorg_legal.arguments.seed",
    "caseorg_legal.binders.seed",
]


def seed_layers(user) -> None:
    import importlib

    for name in LAYERS:
        importlib.import_module(name).seed(user)


@pytest.fixture
def world(db, monkeypatch):
    monkeypatch.setenv("DEMO_USERNAME", "tester")
    monkeypatch.setenv("DEMO_PASSWORD", PASSWORD)
    call_command("seed_demo", "--no-files")
    user = get_user_model().objects.get(username="tester")
    seed_layers(user)
    client = APIClient()
    assert client.login(username="tester", password=PASSWORD)
    procs = {p.code: p for p in Proceeding.objects.filter(code__in=["C1", "C2", "C3"])}
    return {"user": user, "client": client, **procs}
