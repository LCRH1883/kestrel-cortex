import pytest
from cryptography.fernet import Fernet

from caseorg_core.correspondence.connectors import ConnectorError
from caseorg_core.correspondence.connectors import graph_oauth


def test_desktop_opens_credentials_encrypted_by_the_previous_launcher(monkeypatch, settings, tmp_path):
    key = Fernet.generate_key()
    monkeypatch.setenv("CORRESPONDENCE_GRAPH_TOKEN_KEY", key.decode())
    payload = {"client_secret": "synthetic-secret"}
    ciphertext = graph_oauth.seal(payload)

    monkeypatch.delenv("CORRESPONDENCE_GRAPH_TOKEN_KEY")
    settings.CASEORG_MODE = "desktop"
    settings.DATA_DIR = tmp_path
    (tmp_path / "graph-token.key").write_bytes(key + b"\n")

    assert graph_oauth.unseal(ciphertext) == payload


def test_desktop_uses_its_persistent_secret_for_new_connections(monkeypatch, settings, tmp_path):
    monkeypatch.delenv("CORRESPONDENCE_GRAPH_TOKEN_KEY", raising=False)
    settings.CASEORG_MODE = "desktop"
    settings.DATA_DIR = tmp_path
    settings.SECRET_KEY = "synthetic-desktop-secret"
    payload = {"client_secret": "synthetic-secret"}

    assert graph_oauth.unseal(graph_oauth.seal(payload)) == payload


def test_server_requires_an_explicit_credential_key(monkeypatch, settings):
    monkeypatch.delenv("CORRESPONDENCE_GRAPH_TOKEN_KEY", raising=False)
    settings.CASEORG_MODE = "server"

    with pytest.raises(ConnectorError, match="CORRESPONDENCE_GRAPH_TOKEN_KEY"):
        graph_oauth.seal({"client_secret": "synthetic-secret"})
