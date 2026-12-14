"""Comparing senders across exports: phone numbers by their last ten digits, and the labels exports give the
phone's owner, which are never a name."""

from __future__ import annotations

import re

SELF_WORDS = {"me", "you", "나", "본인", "自分", "我"}


def digits(phone: str) -> str:
    d = re.sub(r"\D", "", phone or "")
    return d[-10:] if len(d) >= 7 else ""
