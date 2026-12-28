"""Authenticated, ordered frames keep memory bounded even for multi-recording backups."""
import os
import sys
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

MAGIC = b"OSINT-SEALED-1\n"
BLOCK = 1024 * 1024


def _cipher(password, salt):
    key = Scrypt(salt=salt, length=32, n=2**17, r=8, p=1).derive(password)
    return AESGCM(key)


def seal(source, target, password):
    salt = os.urandom(16)
    cipher = _cipher(password, salt)
    target.write(MAGIC + salt)
    index = 0
    while True:
        block = source.read(BLOCK)
        size = len(block).to_bytes(4, "big")
        target.write(size + cipher.encrypt(index.to_bytes(12, "big"), block, MAGIC + size))
        if not block:
            return
        index += 1


def unseal(source, target, password):
    if source.read(len(MAGIC)) != MAGIC:
        raise ValueError
    salt = source.read(16)
    if len(salt) != 16:
        raise ValueError
    cipher = _cipher(password, salt)
    index = 0
    while True:
        size = source.read(4)
        length = int.from_bytes(size, "big")
        if len(size) != 4 or length > BLOCK:
            raise ValueError
        payload = source.read(length + 16)
        if len(payload) != length + 16:
            raise ValueError
        block = cipher.decrypt(index.to_bytes(12, "big"), payload, MAGIC + size)
        if not block:
            if source.read(1):
                raise ValueError
            return
        target.write(block)
        index += 1


if __name__ == "__main__":
    # Only a private staging file receives decrypted data. Publish after the terminal frame verifies.
    try:
        stream = sys.stdin.buffer
        line = stream.readline(1026)
        if not line.endswith(b"\n") or not 12 <= len(line) - 1 <= 1024:
            sys.exit("Enter a password of 12 to 1024 UTF-8 bytes.")
        {"seal": seal, "unseal": unseal}[sys.argv[1]](stream, sys.stdout.buffer, line[:-1])
    except (InvalidTag, ValueError):
        sys.exit("Incorrect password or damaged encrypted archive.")
