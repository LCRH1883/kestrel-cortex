"""This computer's certificate and key for sharing on the network: ``DATA_DIR/network/identity.crt`` and ``.key``.

Other computers remember the certificate's SHA-256, so a usable pair is never replaced.
"""

from __future__ import annotations

import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from . import files

COMMON_NAME = "Cortex Case"
VALID_FOR = timedelta(days=30 * 365 + 8)


def _fingerprint(certificate: Path, key: Path) -> str | None:
    """The certificate's SHA-256, or None when the pair is missing or cannot be used. A file that is there but cannot
    be opened raises instead: that is no reason to make a new identity."""
    try:
        cert = x509.load_pem_x509_certificate(certificate.read_bytes())
        private = serialization.load_pem_private_key(key.read_bytes(), password=None)
        public = cert.public_key()
        usable = (
            isinstance(private, ec.EllipticCurvePrivateKey)
            and isinstance(private.curve, ec.SECP256R1)
            and isinstance(public, ec.EllipticCurvePublicKey)
            and private.public_key().public_numbers() == public.public_numbers()
            and cert.not_valid_after_utc > datetime.now(timezone.utc)
        )
    except (FileNotFoundError, ValueError, TypeError):
        return None
    return cert.fingerprint(hashes.SHA256()).hex() if usable else None


def _make() -> tuple[bytes, bytes]:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, COMMON_NAME)])
    start = datetime.now(timezone.utc) - timedelta(days=1)  # the other computer's clock may be behind
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(start)
        .not_valid_after(start + VALID_FOR)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    return cert.public_bytes(serialization.Encoding.PEM), key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


def _write(target: Path, data: bytes) -> None:
    handle, part = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.")  # 0600 from the start
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        files.replace(Path(part), target)
    except BaseException:
        Path(part).unlink(missing_ok=True)
        raise


def ensure(data_dir: Path) -> dict[str, str]:
    folder = Path(data_dir) / "network"
    folder.mkdir(parents=True, exist_ok=True)
    os.chmod(folder, 0o700)
    certificate, key = folder / "identity.crt", folder / "identity.key"
    fingerprint = _fingerprint(certificate, key)
    if fingerprint is None:
        # A crash between the two leaves a pair that does not match, which the next call replaces.
        cert_pem, key_pem = _make()
        _write(key, key_pem)
        _write(certificate, cert_pem)
        fingerprint = _fingerprint(certificate, key)
        if fingerprint is None:
            raise OSError("The new network identity could not be read back.")
    for path in (certificate, key):
        os.chmod(path, 0o600)
    return {"certificate": str(certificate), "key": str(key), "sha256": fingerprint}
