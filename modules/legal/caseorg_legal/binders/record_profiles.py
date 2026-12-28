"""Suggested sections and orders for each kind of court record. Guidance only, never a rule check."""

from __future__ import annotations

from .models import Audience, RecordProfile

RECORD_PROFILE_GUIDANCE: dict[str, dict] = {
    RecordProfile.PRIVATE_PREP: {
        "label": RecordProfile.PRIVATE_PREP.label,
        "rule_ref": "Internal work product",
        "audience_default": Audience.PRIVATE,
        "required_sections": [
            "Working index",
            "Annotated documents & notes",
            "Draft argument / examination outlines",
        ],
        "excluded_items": [
            "Do not file or serve as a formal court record",
        ],
    },
    RecordProfile.PAPER_APP_RECORD: {
        "label": RecordProfile.PAPER_APP_RECORD.label,
        "rule_ref": "BC Supreme Court Civil Rules, Rule 8-1(15)",
        "audience_default": Audience.SHAREABLE,
        "required_sections": [
            "Title page (style of proceeding, parties, hearing date & time estimate)",
            "Index",
            "Notice of Application",
            "Application Response(s)",
            "Affidavits relied on",
            "Written argument (if application > 2 hours or directed)",
            "Draft order (if required)",
        ],
        "excluded_items": [
            "Affidavits of service",
            "Copies of authorities (unless consented/directed)",
            "Written argument where time estimate is 2 hours or less (unless directed)",
        ],
    },
    RecordProfile.PD72_ELECTRONIC: {
        "label": RecordProfile.PD72_ELECTRONIC.label,
        "rule_ref": "BC Supreme Court Practice Direction PD-72",
        "audience_default": Audience.SHAREABLE,
        "required_sections": [
            "Title page & hyperlinked index",
            "Notice of Application & Application Response(s)",
            "Affidavits relied on",
            "Copies of relied-on authorities (single searchable, bookmarked, hyperlinked PDF)",
            "Draft order",
        ],
        "excluded_items": [
            "Applications > 30 min or not before an associate judge",
            "Affidavits of service",
            "Unbookmarked or non-searchable scanned PDFs",
        ],
    },
    RecordProfile.PETITION_RECORD: {
        "label": RecordProfile.PETITION_RECORD.label,
        "rule_ref": "BC Supreme Court Civil Rules, Rule 16-1(11)",
        "audience_default": Audience.SHAREABLE,
        "required_sections": [
            "Title page & index",
            "Petition",
            "Response(s) to Petition",
            "Affidavits relied on",
            "Written argument (if hearing > 2 hours or directed)",
        ],
        "excluded_items": [
            "Affidavits of service",
            "Copies of authorities (file separately unless directed)",
        ],
    },
    RecordProfile.CONDENSED_BOOK: {
        "label": RecordProfile.CONDENSED_BOOK.label,
        "rule_ref": "BC Supreme Court Practice Direction PD-75",
        "audience_default": Audience.SHAREABLE,
        "required_sections": [
            "Table of contents",
            "Key excerpts of pleadings, affidavits & transcripts referred to in oral argument",
            "Key excerpts of relied-on authorities (tabbed/highlighted)",
        ],
        "excluded_items": [
            "Full copies of documents already in the main record (excerpts only)",
            "New evidence not in the record",
        ],
    },
    RecordProfile.TRIAL_RECORD: {
        "label": RecordProfile.TRIAL_RECORD.label,
        "rule_ref": "BC Supreme Court Civil Rules, Rule 12-3",
        "audience_default": Audience.SHAREABLE,
        "required_sections": [
            "Index",
            "Pleadings (Notice of Civil Claim, Response, Counterclaim, Reply)",
            "Particulars & Case Plan Order (if any)",
            "Orders affecting the conduct of the trial",
            "Trial brief(s) (if applicable)",
        ],
        "excluded_items": [
            "Affidavits and exhibits (belong in trial document book)",
            "Copies of authorities",
            "Affidavits of service",
        ],
    },
    RecordProfile.TRIAL_DOC_BOOK: {
        "label": RecordProfile.TRIAL_DOC_BOOK.label,
        "rule_ref": "BC Supreme Court Civil Rules, Part 12",
        "audience_default": Audience.SHAREABLE,
        "required_sections": [
            "Index of documents / authorities",
            "Agreed or proposed trial documents (tabbed & numbered)",
            "Relied-on case law & statutory authorities (Book of Authorities)",
        ],
        "excluded_items": [
            "Privileged documents",
            "Unproduced or undisclosed documents without leave",
        ],
    },
}


def profile_guidance(record_profile: str) -> dict:
    """Return rule-profile guidance for a Binder.record_profile value."""
    return RECORD_PROFILE_GUIDANCE.get(record_profile, RECORD_PROFILE_GUIDANCE[RecordProfile.PRIVATE_PREP])
