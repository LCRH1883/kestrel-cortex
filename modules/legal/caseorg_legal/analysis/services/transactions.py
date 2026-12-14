"""Map dated statement rows conservatively. Every proposed value still requires review."""

import re
from datetime import date
from decimal import Decimal
from hashlib import sha256

from caseorg_core.extraction.tables import timed_pdf_rows, worksheet_rows
from caseorg_core.sync.identity import uuid_for

from ..document_models import DocumentRow
from .document_layouts import FIELDS, MONEY

# Column detection and review warnings changed. A checkpoint from v2 must
# not resume partway through a statement using different boundaries.
RULE = "statement-v3"


def field(value):
    text = " ".join(value.casefold().split())
    return next((k for k, names in FIELDS.items() if text in names), "")


def header(cells):
    values = [cell["value"].strip()[:80] for cell in cells]
    keys = {field(value) for value in values}
    return values if keys.intersection(("date", "posting_date")) and keys.intersection(MONEY) else None


def column_keys(headers, options, width):
    if "mapping" in options:
        columns = {idx: name for name, idx in options["mapping"].items()}
        return [columns.get(i, "") for i in range(width)]
    return [field(h) for h in headers]


def parse_money(value, *, signed=False):
    raw = value.strip()
    if len(raw) > 40:
        return ""
    negative = raw.startswith(("-", "("))
    if raw.startswith("(") and raw.endswith(")"):
        raw = raw[1:-1]
    elif raw.startswith(("-", "+")):
        raw = raw[1:]
    if not re.fullmatch(r"\$?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]{1,4})?", raw):
        return ""
    number = Decimal(raw.replace("$", "").replace(",", ""))
    if number >= 10**16:
        return ""
    return str(-number if signed and negative else number)


def parse_date(value, order):
    match = re.fullmatch(r"([0-9]{1,4})([/.-])([0-9]{1,2})\2([0-9]{1,4})", value)
    if not match:
        return ""
    parts = [match[1], match[3], match[4]]
    if len(parts[0]) == 4 and match[2] == "-":
        order = "ymd"
    if order == "iso":
        return ""
    values = dict(zip(order, parts))
    if len(values["y"]) != 4:
        return ""
    try:
        return date(*(int(values[k]) for k in "ymd")).isoformat()
    except ValueError:
        return ""


def suggest(row):
    options = row.item.options
    keys = column_keys(row.headers, options, len(row.cells))
    values = {key: cell["value"].strip() for key, cell in zip(keys, row.cells)
              if key and keys.count(key) == 1}
    money = [(i, key, c) for i, (key, c) in enumerate(zip(keys, row.cells))
             if key in MONEY and c["value"].strip()]
    if (len(money) == 2 and {key for _, key, _ in money} == {"debit", "credit"}
            and all("cached" not in c for _, _, c in money)):
        amounts = [parse_money(c["value"]) for _, _, c in money]
        if all(amounts):
            nonzero = [entry for entry, amount in zip(money, amounts) if Decimal(amount) != 0]
            if len(nonzero) == 1:
                money = nonzero
    index, direction, cell = money[0] if len(money) == 1 else (None, "", {})
    raw = cell.get("value", "").strip()
    amount = parse_money(raw)
    if direction == "amount" or raw.startswith(("-", "(")) or not amount:
        direction = ""  # Never assume the sign convention.
    currency = values.get("currency", "").upper() or options.get("currency", "")
    order = options.get("date_order", "iso")
    return {
        "date": parse_date(values.get("date", ""), order),
        "posting_date": parse_date(values.get("posting_date", ""), order),
        "account": (values.get("account", "") or options.get("account_ref", ""))[:120],
        "balance": parse_money(values.get("balance", ""), signed=True),
        "description": values.get("description", "")[:500],
        "currency": currency if re.fullmatch("[A-Z]{3}", currency) else "",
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
            or any(c.get("hidden") for c in row.cells) or bool(_possible_balance(proposed["description"])))


def warnings(row, proposed):
    messages = []
    if not proposed["date"]:
        messages.append("Confirm the transaction date.")
    if not proposed["direction"] or not proposed["amount"]:
        messages.append("Check the amount and debit or credit direction.")
    if not proposed["currency"]:
        messages.append("Choose the currency from the statement.")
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


def rows_for(item, blocks):
    run, options = item.run, item.options
    spreadsheet = item.version.kind != "pdf"
    raw = (((b, *r) for b in blocks for r in worksheet_rows(b)) if spreadsheet
           else timed_pdf_rows(run, blocks, options=options.get("pdf"), include_context=True))
    mapping = dict(item.mapping)
    identity = uuid_for(run)
    if not identity:
        raise ValueError("Missing reading identity")
    rows = []
    for block, key, locator, cells in raw:
        number = int(locator.rsplit(":r", 1)[1])
        if not spreadsheet and "page_context" in cells[0]:
            kind = "possible footer" if cells[0]["page_context"] == "below" else "page text"
            _preview(item, key, locator, cells, kind, number)
            continue  # Even with an explicit mapping, never turn loose text into transactions.
        override = options.get("header_row")
        names = header(cells)
        if override and number < override:
            _preview(item, key, locator, cells, "before header", number)
            continue
        if names and mapping.get(key) == names and override != number:
            _preview(item, key, locator, cells, "repeated header", number)
            continue
        if override == number or (names and not override):
            mapping[key] = [cell["value"].strip()[:80] for cell in cells]
            _preview(item, key, locator, cells, "header", number)
            continue
        headers = mapping.get(key, [])
        if not headers and (not options.get("mapping") or override):
            _preview(item, key, locator, cells, "unmapped", number)
            continue
        keys = column_keys(headers, options, len(cells))
        fields = [(k, c["value"].strip()) for k, c in zip(keys, cells)]
        has_date = any(k in ("date", "posting_date") and any(ch.isdigit() for ch in v) for k, v in fields)
        has_money = any(k in MONEY and v for k, v in fields)
        if not has_date or not has_money:
            previous = item.preview[-1] if item.preview else {}
            continuation = (not spreadsheet and not has_date and not has_money and previous.get("table") == key
                            and previous.get("kind") in ("transaction", "possible continuation")
                            and any(k == "description" and v for k, v in fields))
            _preview(item, key, locator, cells, "possible continuation" if continuation else "context", number)
            continue
        _preview(item, key, locator, cells, "transaction", number)
        digest, source_key = row_keys(identity, item.source_hash, locator, cells, block.text)
        rows.append(DocumentRow(item=item, block=block, locator=locator, cells=cells,
                                headers=headers, fingerprint=digest, source_key=source_key))
    return rows, mapping if spreadsheet else {}
