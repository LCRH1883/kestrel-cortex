"""Short-lived continuation tokens for a scoped literal evidence search."""

import hashlib
import json

from django.core import signing

from .common import AnalysisError

SALT = "caseorg.evidence-matching.v1"
MAX_AGE = 15 * 60


def context_key(*parts):
    canonical = json.dumps(parts, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def changed():
    return AnalysisError("Evidence search changed. Start again for the current selection.", 409, "cursor_changed")


def read(token, context):
    try:
        payload = signing.loads(token, salt=SALT, max_age=MAX_AGE)
    except signing.BadSignature as exc:
        raise changed() from exc
    if payload["context"] != context:
        raise changed()
    return tuple(payload["position"])


def write(context, position):
    return signing.dumps({"context": context, "position": position}, salt=SALT)
