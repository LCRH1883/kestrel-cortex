"""Formats, errors and small helpers shared by the hearing pack modules."""

from __future__ import annotations

import hashlib
import json
import re

PACK_MANIFEST_FORMAT = "case-organizer.hearing-pack-manifest/1"
PACK_INDEX_FORMAT = "case-organizer.hearing-pack-index/1"


class ExportError(Exception):
    """Base error for hearing pack export."""


class ExportValidationError(ExportError):
    """Invalid export request (e.g. draft edition or unknown audience) -> HTTP 400."""


class ExportPolicyError(ExportError):
    """Policy blocked one or more items at export time -> HTTP 403."""

    def __init__(self, detail: str, blocked_items: list[dict]):
        super().__init__(detail)
        self.detail = detail
        self.blocked_items = blocked_items


def _slug(text: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", (text or "").strip()).strip("-")
    return cleaned or "pack"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _json_bytes(obj: object) -> bytes:
    return (json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
