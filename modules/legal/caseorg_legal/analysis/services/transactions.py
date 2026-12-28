"""Map dated statement rows conservatively. Every proposed value still requires review."""

import re
from decimal import Decimal
from hashlib import sha256

from caseorg_core.extraction.tables import timed_pdf_rows, worksheet_rows
from caseorg_core.sync.identity import uuid_for

from ..document_models import DocumentRow
from .document_layouts import FIELDS, MONEY
from .statement_pdf import signed_statement_rows
from .statement_values import (
    direction_word, heading_currency, heading_name, is_negative, money_currency, money_word, parse_date, parse_money,
)

# Column detection changed: more headings are recognised. A checkpoint from an earlier rule must
# not resume partway through a statement using different boundaries.
RULE = "statement-v4"
PDF_RULE = "statement-pdf-v5"
# Completed runs of these rules keep their stored, citable rows and stay reviewable.
EARLIER_RULES = ("statement-v3", "statement-pdf-v4")
SIGNED_PDF_RULES = (PDF_RULE, "statement-pdf-v4")


def field(value):
    text = heading_name(value)
    return next((k for k, names in FIELDS.items() if text in names), "")


def header(cells):
    values = [cell.get("statement_heading", cell["value"]).strip()[:80] for cell in cells]
    keys = {field(value) for value in values}
    return values if keys.intersection(("date", "posting_date")) and keys.intersection(MONEY) else None


def column_keys(headers, options, width):
    if "mapping" in options:
        columns = {idx: name for name, idx in options["mapping"].items()}
        return [columns.get(i, "") for i in range(width)]
    names = [heading_name(h) for h in headers]
    # Beside a description, "Details" holds the word DEBIT or CREDIT (Chase).
    return ["type" if name == "details" and "description" in names else field(name) for name in names]


def too_wide(row):
    """A CSV row with more filled cells than headings, e.g. an unquoted "1,234.00": its columns have shifted."""
    return (bool(row.headers) and any(c["value"].strip() for c in row.cells[len(row.headers):])
            and "mapping" not in row.item.options and row.item.version.kind == "csv")


def _money_cells(row, keys):
    """The filled amount cells, leaving out a zero that only fills the other column."""
    money = [(i, key, c) for i, (key, c) in enumerate(zip(keys, row.cells))
             if key in MONEY and c["value"].strip()]
    pair = sorted(key for _, key, _ in money)
    if pair in (["credit", "debit"], ["amount", "amount"]) and all("cached" not in c for _, _, c in money):
        amounts = [parse_money(c["value"]) for _, _, c in money]
        if all(amounts):
            nonzero = [entry for entry, amount in zip(money, amounts) if Decimal(amount) != 0]
            if len(nonzero) == 1:
                money = nonzero
    return money


def _amount_direction(row, keys, cell, raw, amount):
    """Direction of a single amount column: a word in the file, or the account convention the reviewer chose."""
    negative = is_negative(raw)
    words = {direction_word(c["value"]) for key, c in zip(keys, row.cells) if key == "type"} | {money_word(raw)}
    words.discard("")
    if words:
        word = words.pop()
        return "" if words or (negative and word == "credit") else word
    convention = row.item.options.get("convention")
    if convention not in {"credit_increases", "debit_increases"} or Decimal(amount) <= 0 or _uncertain([cell]):
        return ""  # Never assume the sign convention.
    if row.item.version.kind == "pdf" and (keys.count("balance") != 1 or row.item.rule not in SIGNED_PDF_RULES
                                           or "start" not in cell):
        return ""
    if "cached" in cell:
        return ""
    return "debit" if negative == (convention == "credit_increases") else "credit"


def _currency(row, keys, values, index, raw):
    """The currency the row states. The reviewer's default applies only when it states none."""
    explicit = values.get("currency", "").upper()
    heading = heading_currency(row.headers[index]) if index is not None and index < len(row.headers) else ""
    stated = {c for c in (explicit, money_currency(raw), heading) if c}
    if len(stated) > 1:
        return ""
    currency = stated.pop() if stated else row.item.options.get("currency", "")
    return currency if re.fullmatch("[A-Z]{3}", currency) else ""


def suggest(row):
    options = row.item.options
    keys = column_keys(row.headers, options, len(row.cells))
    values = {key: cell["value"].strip() for key, cell in zip(keys, row.cells)
              if key and keys.count(key) == 1}
    if keys.count("description") > 1:
        parts = [c["value"].strip() for key, c in zip(keys, row.cells) if key == "description"]
        values["description"] = " ".join(dict.fromkeys(p for p in parts if p))
    shifted = too_wide(row)
    money = [] if shifted else _money_cells(row, keys)
    index, direction, cell = money[0] if len(money) == 1 else (None, "", {})
    raw = cell.get("value", "").strip()
    amount = parse_money(raw)
    if not amount:
        direction = ""
    elif direction == "amount":
        direction = _amount_direction(row, keys, cell, raw, amount)
    elif is_negative(raw) or money_word(raw) not in ("", direction):
        direction = ""
    order = options.get("date_order", "iso")
    posting = parse_date(values.get("posting_date", ""), order)
    return {
        # Some exports give only the posting date. It is then the only date the row has.
        "date": parse_date(values.get("date", ""), order) if "date" in keys else posting,
        "posting_date": posting,
        "account": (values.get("account", "") or options.get("account_ref", ""))[:120],
        "balance": "" if shifted else parse_money(values.get("balance", ""), signed=True),
        "description": values.get("description", "")[:500],
        "currency": _currency(row, keys, values, index, raw),
        "direction": direction, "amount": amount, "column": index,
    }


def _uncertain(cells):
    return any("word_spans" in c or c.get("merged") or c.get("crosses_boundary") or c.get("column_span", 1) > 1
               or c.get("row_span", 1) > 1 for c in cells)


def _possible_balance(description):
    return re.search(r"\b(?:subtotal|total|opening balance|closing balance|carried forward)\b",
                     description, re.I)


def _contains_error(cells):
    return any(c.get("type") == "e" or c.get("cache_state") == "error" for c in cells)


def requires_check(row, proposed):
    return (bool(getattr(row, "seen_before", False)) or _uncertain(row.cells) or _contains_error(row.cells)
            or any(c.get("hidden") for c in row.cells) or too_wide(row) or bool(_possible_balance(proposed["description"])))


def warnings(row, proposed):
    messages = []
    if not proposed["date"]:
        messages.append("Confirm the transaction date.")
    if not proposed["direction"] or not proposed["amount"]:
        messages.append("Check the amount and debit or credit direction.")
    if not proposed["currency"]:
        messages.append("Choose the currency from the statement.")
    if too_wide(row):
        messages.append("This row has more columns than the headings. Check the amount against the original.")
    if any("cached" in c for c in row.cells):
        messages.append("Formula results can be missing or out of date.")
    if _contains_error(row.cells):
        messages.append("This row contains a spreadsheet error. Check the original workbook.")
    if any(c.get("hidden") for c in row.cells):
        messages.append("This row includes cells hidden in the original workbook.")
    if _uncertain(row.cells):
        messages.append("Check the column boundaries and wrapped text.")
    if _possible_balance(proposed["description"]):
        messages.append("Possible subtotal or balance. Confirm this is a transaction.")
    return messages


def _preview(item, key, locator, cells, kind, number):
    # Bounded first and last samples include context that must not enter the ledger.
    sample = {"table": key, "locator": locator, "row": number, "kind": kind,
              "cells": [c["value"][:96] for c in cells[:32]]}
    if key.startswith("p"):
        sample["page"] = int(key[1:].split(":")[0])
        if "page_context" in cells[0]:
            sample["outside"] = True
    if not sample.get("outside") and _uncertain(cells):
        sample["uncertain"] = True
    if len(cells) > 32 or any(len(c["value"]) > 96 for c in cells[:32]):
        sample["clipped"] = True
    item.preview.append(sample)
    if len(item.preview) > 24:
        del item.preview[16]
        item.preview[16]["gap"] = True


def row_keys(reading, source_hash, locator, cells, text):
    """Identify the row in this reading and the same source row across readings."""
    spans = [(c.get("start"), c.get("end"), c["value"]) for c in cells]
    fingerprint = sha256(f"{reading}/{locator}/{spans!r}".encode()).hexdigest()
    source_key = sha256(f"{source_hash}/{locator}/{spans!r}/{text}".encode()).hexdigest()
    return fingerprint, source_key


def classify(raw, options, mapping, spreadsheet, previous=("", "")):
    """Say what each source row is, in order: (kind, block, table, locator, cells, number, headers).

    ``mapping`` holds the headings of each table and is updated in place. ``previous`` is the table and kind of the row
    before this batch. Only the kind "transaction" becomes a row to review; every other kind is a skipped row.
    """
    for block, key, locator, cells in raw:
        number = int(locator.rsplit(":r", 1)[1])
        kind = _kind(cells, key, number, options, mapping, spreadsheet, previous)
        previous = (key, kind)
        yield kind, block, key, locator, cells, number, mapping.get(key, [])


def _kind(cells, key, number, options, mapping, spreadsheet, previous):
    if not spreadsheet and "page_context" in cells[0]:
        # Even with an explicit mapping, never turn loose text into transactions.
        return "possible footer" if cells[0]["page_context"] == "below" else "page text"
    override = options.get("header_row")
    names = header(cells)
    if override and number < override:
        return "before header"
    if names and mapping.get(key) == names and override != number:
        return "repeated header"
    if override == number or (names and not override):
        mapping[key] = names or [cell["value"].strip()[:80] for cell in cells]
        return "header"
    headers = mapping.get(key, [])
    if not headers and (not options.get("mapping") or override):
        return "unmapped"
    fields = [(k, c["value"].strip()) for k, c in zip(column_keys(headers, options, len(cells)), cells)]
    has_date = any(k in ("date", "posting_date") and any(ch.isdigit() for ch in v) for k, v in fields)
    has_money = any(k in MONEY and v for k, v in fields)
    if has_date and has_money:
        return "transaction"
    continuation = (not spreadsheet and not has_date and not has_money and previous[0] == key
                    and previous[1] in ("transaction", "possible continuation")
                    and any(k == "description" and v for k, v in fields))
    return "possible continuation" if continuation else "context"


def rows_for(item, blocks):
    run, options = item.run, item.options
    spreadsheet = item.version.kind != "pdf"
    raw = (((b, *r) for b in blocks for r in worksheet_rows(b)) if spreadsheet
           else timed_pdf_rows(run, blocks, options=options.get("pdf"), include_context=True))
    if not spreadsheet and item.rule == PDF_RULE and not (options.get("pdf") or {}).get("columns"):
        raw = signed_statement_rows(raw)
    mapping = dict(item.mapping)
    identity = uuid_for(run)
    if not identity:
        raise ValueError("Missing reading identity")
    last = item.preview[-1] if item.preview else {}
    rows = []
    for kind, block, key, locator, cells, number, headers in classify(
            raw, options, mapping, spreadsheet, (last.get("table", ""), last.get("kind", ""))):
        _preview(item, key, locator, cells, kind, number)
        if kind != "transaction":
            continue
        digest, source_key = row_keys(identity, item.source_hash, locator, cells, block.text)
        rows.append(DocumentRow(item=item, block=block, locator=locator, cells=cells,
                                headers=headers, fingerprint=digest, source_key=source_key))
    return rows, mapping if spreadsheet else {}
