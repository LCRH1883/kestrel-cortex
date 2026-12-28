"""The built-in claim templates: British Columbia civil checklists to review, not legal advice.

Each is a starting list of what a party usually has to prove, written for Cortex Case from the leading case named
in its source note. None has been reviewed by a lawyer. Elements are added marked "to review" and can be edited.
A nested element is a tuple ``(text, [children])``.
"""

from datetime import date

NOT_ADVICE = "Checklist to review, not legal advice."
REVIEWED_ON = date(2026, 12, 20)

BUILT_IN = [
    {
        "name": "Breach of contract",
        "jurisdiction": "BC",
        "source_note": (
            f"{NOT_ADVICE} General common law of contract as applied by British Columbia courts. Written for "
            "Cortex Case and not reviewed by a lawyer; check against current authority before relying on it."
        ),
        "elements": [
            ("A contract existed", [
                "Offer and acceptance",
                "Consideration",
                "Terms certain enough to enforce",
            ]),
            "Its terms",
            "Breach of a term",
            "Loss caused by the breach",
            "Amount of loss",
        ],
    },
    {
        "name": "Negligence",
        "jurisdiction": "BC",
        "source_note": (
            f"{NOT_ADVICE} Elements as set out in Mustapha v. Culligan of Canada Ltd., 2008 SCC 27. Written for "
            "Cortex Case and not reviewed by a lawyer; check against current authority before relying on it."
        ),
        "elements": [
            "The defendant owed the plaintiff a duty of care",
            "The defendant's conduct breached the standard of care",
            "The plaintiff suffered damage",
            "The breach caused the damage in fact",
            "The damage was not too remote (caused in law)",
        ],
    },
    {
        "name": "Negligent misrepresentation",
        "jurisdiction": "BC",
        "source_note": (
            f"{NOT_ADVICE} Elements as set out in Queen v. Cognos Inc., [1993] 1 SCR 87. Written for Cortex Case "
            "and not reviewed by a lawyer; check against current authority before relying on it."
        ),
        "elements": [
            "A duty of care based on a special relationship",
            "The representation was untrue, inaccurate or misleading",
            "The representor acted negligently in making it",
            "The representee relied on it, and the reliance was reasonable",
            "The reliance caused the representee loss",
        ],
    },
    {
        "name": "Conversion",
        "jurisdiction": "BC",
        "source_note": (
            f"{NOT_ADVICE} Elements as described in Boma Manufacturing Ltd. v. Canadian Imperial Bank of "
            "Commerce, [1996] 3 SCR 727. Written for Cortex Case and not reviewed by a lawyer; check against "
            "current authority before relying on it."
        ),
        "elements": [
            "The plaintiff owned the goods or had the right to possess them",
            "The defendant wrongfully dealt with the goods (took, used, kept or destroyed them)",
            "The dealing was inconsistent with the plaintiff's right and was a deliberate act",
        ],
    },
]
