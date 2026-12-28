"""``manage.py network_identity``."""

import hashlib
import io
import json
import os
import ssl
import stat
import sys

import pytest
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ec
from django.core.management import CommandError, call_command


@pytest.fixture
def identity(settings, tmp_path):
    settings.DATA_DIR = tmp_path

    def run():
        out = io.StringIO()
        call_command("network_identity", stdout=out)
        assert out.getvalue().count("\n") == 1
        return json.loads(out.getvalue())

    return run


def test_it_is_made_once_and_kept(identity, tmp_path):
    first = identity()
    folder = tmp_path / "network"
    assert set(first) == {"certificate", "key", "sha256"}
    assert first["certificate"] == str(folder / "identity.crt") and first["key"] == str(folder / "identity.key")
    before = [(folder / n).read_bytes() for n in ("identity.crt", "identity.key")]
    assert identity() == first
    assert [(folder / n).read_bytes() for n in ("identity.crt", "identity.key")] == before
    assert sorted(p.name for p in folder.iterdir()) == ["identity.crt", "identity.key"]

    der = ssl.PEM_cert_to_DER_cert(before[0].decode())
    assert first["sha256"] == hashlib.sha256(der).hexdigest()
    ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(first["certificate"], first["key"])
    cert = x509.load_der_x509_certificate(der)
    assert cert.subject == cert.issuer and cert.subject.rfc4514_string() == "CN=Cortex Case"
    assert isinstance(cert.public_key().curve, ec.SECP256R1)
    assert 30 * 365 <= (cert.not_valid_after_utc - cert.not_valid_before_utc).days <= 30 * 366


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no such modes")
def test_only_this_account_can_read_it(identity, tmp_path):
    identity()
    folder = tmp_path / "network"
    os.chmod(folder, 0o755)
    os.chmod(folder / "identity.key", 0o644)
    identity()  # also puts it right later
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert {stat.S_IMODE(p.stat().st_mode) for p in folder.iterdir()} == {0o600}


@pytest.mark.parametrize("damage", ["missing key", "missing certificate", "damaged", "another key"])
def test_an_unusable_pair_is_replaced(identity, tmp_path, damage):
    first = identity()
    crt, key = tmp_path / "network" / "identity.crt", tmp_path / "network" / "identity.key"
    if damage == "missing key":
        key.unlink()
    elif damage == "missing certificate":
        crt.unlink()
    elif damage == "damaged":
        crt.write_bytes(b"half a certif")
    else:
        old = key.read_bytes()
        key.unlink()
        identity()
        key.write_bytes(old)
    second = identity()
    assert second["sha256"] != first["sha256"] and identity() == second


def test_a_pair_that_cannot_be_opened_is_left_alone(identity, tmp_path):
    (tmp_path / "network" / "identity.crt").mkdir(parents=True)
    with pytest.raises(CommandError):
        identity()


def test_it_needs_a_data_folder(settings):
    settings.DATA_DIR = None
    with pytest.raises(CommandError):
        call_command("network_identity")
