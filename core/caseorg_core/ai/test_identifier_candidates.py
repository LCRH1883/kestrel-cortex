"""Synthetic candidate examples; these are not identity or validity assertions."""

import unicodedata

import pytest

from caseorg_core.ai.services import identifier_candidates as identifiers


def test_candidates_keep_exact_offsets_and_source_order():
    text = "😀 연락처 Alex+case@example.test; Phone: +1 (604) 555-0123; Invoice no. AB-123/4."
    scan = identifiers.scan_identifiers(text)
    assert not scan.refused
    assert [(c.kind, c.written) for c in scan.candidates] == [
        ("email", "Alex+case@example.test"),
        ("phone", "+1 (604) 555-0123"),
        ("invoice", "AB-123/4"),
    ]
    assert all(text[c.start:c.end] == c.written for c in scan.candidates)


@pytest.mark.parametrize("text", [
    "Contact jane..doe@example.test",
    "Contact jane@example.test..invalid",
    "Phone: 123-456",
    "Phone: 1234567890123456",
    "Phone: (604 555-0123",
    "Phone: 604) 555(0123",
    "Phone:\n604-555-0123",
    "Invoice number unknown",
    "call 604-555-0123",
    "identifier AB-123/4",
    "Invoice no. " + "A" * 64 + "1",
])
def test_unsupported_or_malformed_forms_do_not_create_candidates(text):
    assert identifiers.scan_identifiers(text).candidates == ()


def test_refuses_unanchorable_or_excessive_text_without_partial_results(monkeypatch):
    assert identifiers.scan_identifiers(unicodedata.normalize("NFD", "김서연")).refused == "not_nfc"
    assert identifiers.scan_identifiers("x" * (identifiers.MAX_TEXT + 1)).refused == "too_long"
    monkeypatch.setattr(identifiers, "MAX_RESULTS", 1)
    result = identifiers.scan_identifiers("a@example.test and b@example.test")
    assert result.refused == "too_many" and result.candidates == ()


def test_invoice_number_label_keeps_the_reference_not_the_label():
    result = identifiers.scan_identifiers("Invoice number AB-123")
    assert [(c.kind, c.written) for c in result.candidates] == [("invoice", "AB-123")]


def test_labelled_addresses_preserve_exact_spans():
    text = "😀 Address: 123 Example Street, Suite 4  \n주소： 서울시 예시로 123\n"
    result = identifiers.scan_identifiers(text)
    assert [(c.kind, c.written) for c in result.candidates] == [
        ("address", "123 Example Street, Suite 4"),
        ("address", "서울시 예시로 123"),
    ]
    assert all(text[c.start:c.end] == c.written for c in result.candidates)


@pytest.mark.parametrize("text", [
    "123 Example Street",
    "Email address: alex@example.test",
    "Address: unknown",
    "Address: 123",
    "Address: 123 Example Street; Phone: 604-555-0123",
    "Address: 123 Example Street\tEmail: a@example.test",
    "Address: " + "A" * 160 + "1",
])
def test_address_preview_rejects_unlabelled_or_ambiguous_lines(text):
    assert not [c for c in identifiers.scan_identifiers(text).candidates if c.kind == "address"]


@pytest.mark.parametrize("written", [
    "$1,234.50", "CAD 1,234.50", "1234", "-$15.75", "(USD 1,234.5678)", "₩12,345", "+42.1",
])
def test_labelled_amounts_preserve_literal_spans(written):
    text = f"😀 Amount: {written}  \n"
    [candidate] = identifiers.scan_identifiers(text).candidates
    assert (candidate.kind, candidate.written) == ("amount", written)
    assert text[candidate.start:candidate.end] == written


def test_korean_amount_label():
    text = "금액： ₩12,345"
    [candidate] = identifiers.scan_identifiers(text).candidates
    assert candidate.kind == "amount" and text[candidate.start:candidate.end] == "₩12,345"


@pytest.mark.parametrize("text", [
    "$1,234.50", "Amount: 12,34", "Amount: 1.23456", "Amount: 1,234.50 USD",
    "Amount: -($12)", "Amount: $12; tax: $2", "Amount:\n$12",
    "Amount: " + "1" * 41, "Amount: 123abc", "Amount: $12.00.",
])
def test_amount_preview_does_not_return_partial_or_unlabelled_values(text):
    assert not [c for c in identifiers.scan_identifiers(text).candidates if c.kind == "amount"]


def test_amounts_count_towards_all_or_nothing_limit(monkeypatch):
    monkeypatch.setattr(identifiers, "MAX_RESULTS", 1)
    result = identifiers.scan_identifiers("Amount: $12\nAmount: $13")
    assert result.refused == "too_many" and result.candidates == ()


def test_existing_name_date_engine_does_not_emit_new_kinds():
    from caseorg_core.ai.services.mention_candidates import scan

    assert scan("Email a@example.test", {}).mentions == ()
