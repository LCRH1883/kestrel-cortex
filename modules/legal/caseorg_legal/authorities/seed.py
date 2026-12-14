"""Synthetic authorities for the C1 ¶12 worksheet.

Juman v. Doucette, 2008 SCC 8 is a public Supreme Court of Canada decision; it
is entered here as citation metadata only, with an invented paraphrase in the
user's own words and no text from the judgment. The second authority is
invented. Uses of these pinpoints are created by arguments.seed, after the
arguments exist.
"""

from django.db import transaction

from .models import Authority, AuthorityPinpoint, PinpointUse

AUTHORITIES = [
    {
        "style_of_cause": "Juman v. Doucette",
        "neutral_citation": "2008 SCC 8",
        "reporter_citation": "[2008] 1 S.C.R. 157",
        "court": "Supreme Court of Canada",
        "year": 2008,
        "jurisdiction": "Canada",
        "url": "https://decisions.scc-csc.ca/scc-csc/scc-csc/en/2407/1/document.do",
        "notes": "Demo entry: citation metadata only. The proposition below is a synthetic paraphrase.",
        "pinpoints": [
            {
                "kind": "para", "start": "27",
                "proposition": (
                    "Documents a party obtains through discovery come with an implied undertaking: they are "
                    "for use in that action only, unless the producing party or the court permits otherwise."
                ),
            },
        ],
    },
    {
        "style_of_cause": "Halvorsen v. Kestrel Strata Management Ltd. (synthetic)",
        "neutral_citation": "2021 BCSC 9901",
        "reporter_citation": "",
        "court": "Supreme Court of British Columbia (synthetic)",
        "year": 2021,
        "jurisdiction": "British Columbia",
        "url": "",
        "notes": "Invented authority for demo data. Do not cite.",
        "pinpoints": [
            {
                "kind": "para", "start": "14", "end": "16",
                "proposition": (
                    "An owner's written request for approval stays pending until the manager decides it in "
                    "writing; silence is not a refusal, and work cannot be halted on the strength of it."
                ),
                "quote": "",
            },
        ],
    },
]


def authority(neutral_citation: str) -> Authority | None:
    return Authority.objects.filter(neutral_citation=neutral_citation).first()


def pinpoint(neutral_citation: str, start: str) -> AuthorityPinpoint | None:
    return AuthorityPinpoint.objects.filter(
        authority__neutral_citation=neutral_citation, start=start
    ).order_by("id").first()


@transaction.atomic
def seed(user) -> list[str]:
    out = []
    for spec in AUTHORITIES:
        spec = dict(spec)
        pins = spec.pop("pinpoints")
        auth, created = Authority.objects.get_or_create(
            neutral_citation=spec["neutral_citation"], defaults={**spec, "is_synthetic": True, "created_by": user}
        )
        for p in pins:
            AuthorityPinpoint.objects.get_or_create(
                authority=auth, kind=p["kind"], start=p["start"],
                defaults={"end": p.get("end", ""), "proposition": p["proposition"], "quote": p.get("quote", ""),
                          "created_by": user},
            )
        out.append(f"authorities: {auth.citation}{'' if created else ' (exists)'}")
    return out


@transaction.atomic
def remove_synthetic() -> int:
    """Uses and notes in synthetic proceedings, synthetic authorities, and anything citing synthetic evidence."""
    from .models import AuthorityNote

    count, _ = PinpointUse.objects.filter(proceeding__is_synthetic=True).delete()
    n, _ = AuthorityNote.objects.filter(proceeding__is_synthetic=True).delete()
    count += n
    # Pinpoints anchored in synthetic evidence would block removing that evidence.
    n, _ = AuthorityPinpoint.objects.filter(anchor__version__evidence_item__is_synthetic=True).delete()
    count += n
    synthetic = Authority.objects.filter(is_synthetic=True)
    count += synthetic.count()
    synthetic.delete()
    Authority.objects.filter(evidence_item__is_synthetic=True).update(evidence_item=None)
    return count

