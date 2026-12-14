"""No live Docker daemon or host paths."""
from types import SimpleNamespace
from unittest.mock import Mock

from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIRequestFactory, force_authenticate

from . import server_updates, version


def test_only_server_owner_can_request_updates(monkeypatch):
    exchange = Mock(return_value={"phase": "idle"})
    monkeypatch.setattr(server_updates, "exchange", exchange)
    for edition, owner in [("desktop", True), ("server", False), ("server", True)]:
        monkeypatch.setattr(version, "EDITION", edition)
        request = APIRequestFactory().get("/")
        force_authenticate(request, SimpleNamespace(pk=7, is_authenticated=True, is_active=True, is_superuser=owner))
        assert server_updates.server_update(request).status_code == (200 if owner and edition == "server" else 403)
    exchange.assert_called_once_with({"actor": "7", "action": "status"}, None)


def test_only_bounded_upload_fields_reach_host(monkeypatch):
    exchange = Mock(return_value={"received": 4})
    monkeypatch.setattr(server_updates, "exchange", exchange)
    monkeypatch.setattr(version, "EDITION", "server")
    request = APIRequestFactory().post("/", {"action": "chunk", "actor": "5", "offset": "0",
                                            "token": "test", "file": SimpleUploadedFile("test", b"data")})
    force_authenticate(request, SimpleNamespace(pk=7, is_authenticated=True, is_active=True, is_superuser=True))
    assert server_updates.server_update(request).status_code == 200
    assert exchange.call_args.args[0] == dict(actor="7", action="chunk", offset=0, length=4, token="test")
