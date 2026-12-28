"""Mask contact details in content sent to a hosted model."""

from __future__ import annotations

import json
import re

from django.db.models import Q

from caseorg_core.cases import case_people
from caseorg_core.cases.models import PartyAddress, PartyIdentifier

MASK = "[contact masked]"
_EMAIL = re.compile(r"(?:mailto:)?[\w.!#$%&'*+/=?^`{|}~-]+[ \t]*[@＠][ \t]*(?:[\w-]+\.)+[\w-]+", re.I)
_WEBSITE = re.compile(r"\b(?:https?://|www\.)[^\s<>\"\\]+", re.I)
_PHONE = re.compile(
    r"(?<![\w\d])(?:\+?1[ .-]?)?(?:\(\d{3}\)[ .-]*|\d{3}[ .-]?)\d{3}[ .-]?\d{4}"
    r"(?:[ \t]*(?:ext\.?[ \t]*|x[ \t]*)\d{1,8})?(?![\w\d])"
    r"|(?<![\w\d])\+\d{1,4}(?:[ .()-]*\d){6,14}(?!\d)", re.I,
)
_POSTAL = re.compile(r"\b[A-Z]\d[A-Z](?:[^\S\r\n]|-)?\d[A-Z]\d\b", re.I)
_STREET = re.compile(
    r"(?<![\w-])(?:(?:suite|unit|apt\.?|apartment)[ \t]+[\w-]+[, \t\r\n]+)?"
    r"(?:\d{1,6}[- ])?\d{1,6}[A-Z]?[ \t]+"
    r"(?:(?!(?:in|at|was|is|on|of|for|supreme)\b)[\w.'’\-]+[ \t]+){0,5}"
    r"(?:street|st\.?|avenue|ave\.?|road|rd\.?|boulevard|blvd\.?|drive|dr\.?|"
    r"lane|ln\.?|court|ct\.?|crescent|cres\.?|way|place|pl\.?|terrace|trail|pkwy\.?)(?!\w)"
    r"|\b(?:p\.?[ \t]*o\.?[ \t]*box|post office box)[ \t]+\d+\b",
    re.I,
)
_ADDRESS_LABEL = re.compile(
    r"(?im)^([ \t]*(?:(?:address for service|service address|(?:mailing|postal|street|residential|business) address)"
    r"(?:[ \t]*[:：–-][ \t]*|[ \t]*(?=\r?$))|(?:address|주소)[ \t]*[:：][ \t]*))"
    r"[^\r\n]*(?:\r?\n(?![ \t]*(?:$|\d+[.)][ \t]+|[A-Za-z][\w /-]{1,30}:))[^\r\n]+)*"
)
_CONTACT_LABEL = re.compile(
    r"(?im)^([ \t]*(?:e-?mail|(?:telephone|phone|tel|fax|mobile)(?: number)?|website|web site|이메일|전화번호)"
    r"[ \t]*[:：–-][ \t]*)[^\r\n]+"
)
_CONTACT_FIELDS = {
    "address", "addresses", "address_for_service", "service_address", "mailing_address", "postal_address",
    "street_address", "address1", "address2", "line1", "line2", "postal_code", "postcode", "zip_code",
    "email", "emails", "email_address", "phone", "phone_number", "phone_numbers", "telephone",
    "fax", "mobile", "website", "websites", "website_url",
}


def _known_pattern(values: set[str]) -> re.Pattern | None:
    # Match spelling as recorded, tolerating whitespace, OCR line breaks and punctuation between words.
    words = (re.findall(r"[^\W_]+", value) for value in sorted(values, key=lambda v: (-len(v), v)))
    phrases = [r"[-–—\s.,/'’#]+".join(map(re.escape, parts)) for parts in words if parts]
    return re.compile(r"(?<!\w)(?:" + "|".join(phrases) + r")(?!\w)", re.I) if phrases else None


def _phones_pattern(values: set[str]) -> re.Pattern | None:
    # Phone identifiers in evidence commonly have different punctuation from the saved contact.
    numbers = {re.sub(r"\D", "", value) for value in values}
    numbers |= {digits[1:] for digits in numbers if len(digits) == 11 and digits.startswith("1")}
    patterns = [r"[(). \t-]*".join(number) for number in sorted(numbers, key=lambda v: (-len(v), v)) if len(number) >= 3]
    return re.compile(r"(?<!\w)\+?\(?(?:" + "|".join(patterns) + r")(?!\w)") if patterns else None


class Masker:
    def __init__(self, known: re.Pattern | None = None, phones: re.Pattern | None = None):
        self.known = known
        self.phones = phones

    def text(self, value: str) -> str:
        if not isinstance(value, str):
            raise TypeError("Contact masking expects text.")
        value = _ADDRESS_LABEL.sub(lambda match: match[1] + MASK, value)
        value = _CONTACT_LABEL.sub(lambda match: match[1] + MASK, value)
        for pattern in (_EMAIL, _WEBSITE, self.phones, _PHONE, self.known, _STREET, _POSTAL):
            if pattern is not None:
                value = pattern.sub(MASK, value)
        return value

    def payload(self, value):
        """Mask JSON values and any contact strings used as dynamic keys before serialization."""
        if isinstance(value, dict):
            return {
                self.text(key) if isinstance(key, str) else key: (
                    MASK if key in _CONTACT_FIELDS and item and not isinstance(item, bool) else self.payload(item)
                )
                for key, item in value.items()
            }
        if isinstance(value, (list, tuple)):
            return [self.payload(item) for item in value]
        if isinstance(value, str):
            return self.prompt(value)
        return value

    def prompt(self, value: str) -> str:
        if value.lstrip().startswith(("{", "[")):
            try:
                parsed = json.loads(value)
            except json.JSONDecodeError:
                pass
            else:
                masked = self.payload(parsed)
                return value if masked == parsed else json.dumps(masked, ensure_ascii=False)
        return self.text(value)


GENERIC = Masker()


def for_case(proceeding) -> Masker:
    if proceeding is None:
        return GENERIC
    ids = case_people.connected_party_ids(proceeding)
    known, phones = set(), set()
    for kind, value in PartyIdentifier.objects.filter(
        Q(is_contact=True) | Q(kind__in=(PartyIdentifier.Kind.EMAIL, PartyIdentifier.Kind.PHONE, PartyIdentifier.Kind.WEBSITE)),
        party_id__in=ids,
    ).order_by().values_list("kind", "value"):
        value = value.strip()
        if kind == PartyIdentifier.Kind.PHONE:
            phones.add(value)
        elif value:
            known.add(value)
            if kind == PartyIdentifier.Kind.WEBSITE:
                host = re.sub(r"^(?:https?://)?(?:www\.)?", "", value, flags=re.I).split("/", 1)[0]
                if "." in host:
                    known.add(host)

    addresses = PartyAddress.objects.filter(party_id__in=ids).filter(
        Q(proceeding=proceeding) | Q(proceeding__isnull=True)
    ).order_by().values_list("line1", "line2", "city", "region", "postal_code", "country")
    for line1, line2, city, region, postal_code, country in addresses:
        known.update(value.strip() for value in (line1, line2, postal_code) if value.strip())
        # Keep an isolated place name usable, but mask the locality when written as part of an address.
        if city and (region or postal_code):
            parts = [part.strip() for part in (city, region, postal_code, country) if part.strip()]
            known.update(" ".join(parts[:end]) for end in range(2, len(parts) + 1))
    return Masker(_known_pattern(known), _phones_pattern(phones))
