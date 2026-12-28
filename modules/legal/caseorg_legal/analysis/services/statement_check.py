"""Check how a bank statement would be read, using the statement importer itself, and store nothing.

The result is a shareable format report (caseorg_core.extraction.format_report): counts, column kinds, row numbers and
reasons only.
"""

from pathlib import Path
from types import SimpleNamespace

from caseorg_core.documents.detect import UnsupportedFile, detect
from caseorg_core.extraction import pdf, sheets
from caseorg_core.extraction.format_report import MAX_CHECK_BYTES, Report, uploaded_copy
from caseorg_core.extraction.tables import timed_pdf_rows, worksheet_rows

from .document_layouts import MONEY
from .statement_pdf import signed_statement_rows
from .statement_values import (
    amount_problem, date_problem, direction_word, heading_currency, money_currency, money_word, parse_date,
    parse_money,
)
from .transactions import PDF_RULE, RULE, classify, column_keys, suggest, too_wide

LAYOUTS = ("csv", "xlsx", "pdf")
MAX_PAGES = 40
PAGE_BATCH = 5
# What each kind of row that is not a transaction is called in the report.
SKIPPED = {
    "header": "heading", "repeated header": "repeated_heading", "before header": "before_heading",
    "unmapped": "no_headings_yet", "context": "no_date_or_amount", "possible continuation": "wrapped_text",
    "page text": "outside_table", "possible footer": "outside_table",
}


def check(upload):
    report = Report(LAYOUTS)
    if upload.size > MAX_CHECK_BYTES:
        return report.build("too_large")
    suffix = Path(upload.name or "").suffix.lower()
    if suffix == ".xls":
        return report.build("old_excel")
    with uploaded_copy(upload, suffix if suffix in (".csv", ".xlsx", ".pdf") else "") as (path, digest):
        try:
            kind = detect(path, path.name)[0]
        except UnsupportedFile:
            return report.build("not_supported")
        if kind not in LAYOUTS:
            return report.build("not_supported")
        report.layout = str(kind)
        try:
            rows = _pdf(path, digest, report) if kind == "pdf" else _sheet(path, digest, kind, report)
        except pdf.StepFailed as exc:
            return report.build("locked" if exc.step == "locked" else "unreadable")
        except TimeoutError:
            return report.build("took_too_long")
        except Exception:  # noqa: BLE001 - PDF readers raise many types, and their messages can quote the file
            return report.build("unreadable")
    return _report(rows, kind, report)


def _place(block, number):
    if getattr(block, "page", None):
        return {"page": block.page, "row": number}
    sheet = block.geometry["sheet"]
    return {"sheet": sheet, "row": number} if sheet > 1 else {"row": number}


def _sheet(path, digest, kind, report):
    result = sheets.extract(path, digest, None, "", kind=kind)
    previous = {}
    for section in result.sections:
        sheet, row = section.geometry["sheet"], section.geometry["row"]
        hidden = set(result.details.get("hidden_locations", {}).get(str(sheet), {}).get("rows", ()))
        for blank in range(previous.get(sheet, 0) + 1, row):
            if blank not in hidden:
                report.skip("blank", {"sheet": sheet, "row": blank} if sheet > 1 else {"row": blank})
        previous[sheet] = row
    if result.details.get("hidden_sheets"):
        report.note("hidden_sheets")
    for sheet, hidden in result.details.get("hidden_locations", {}).items():
        for row in hidden.get("rows", ()):
            report.skip("hidden", {"sheet": int(sheet), "row": row})
    return [(block, *row) for block in result.sections for row in worksheet_rows(block)]


def _pdf(path, digest, report):
    scanned = set(pdf.scanned_pages(path))
    blocks = []
    with pdf._open(path) as doc:
        for number, page in enumerate(doc.pages, 1):
            if number in scanned:
                report.skip("page_scanned", {"page": number})
            elif number > MAX_PAGES:
                report.skip("page_not_checked", {"page": number})
                report.note("first_pages_only")
            else:
                blocks.append(pdf.page_text(page, number, "embedded"))
                page.flush_cache()
    run = SimpleNamespace(pk=None, rendition_id=None,
                          version=SimpleNamespace(blob=SimpleNamespace(path=path, sha256=digest)))
    rows = []
    for start in range(0, len(blocks), PAGE_BATCH):
        rows.extend(timed_pdf_rows(run, blocks[start:start + PAGE_BATCH], include_context=True))
    return list(signed_statement_rows(rows))


def _report(raw, kind, report):
    item = SimpleNamespace(options={}, rule=PDF_RULE if kind == "pdf" else RULE, version=SimpleNamespace(kind=kind))
    rows, mapping = [], {}
    for what, block, key, locator, cells, number, headers in classify(raw, {}, mapping, kind != "pdf"):
        if what == "transaction":
            rows.append((SimpleNamespace(item=item, cells=cells, headers=headers), _place(block, number)))
        else:
            report.skip(SKIPPED[what], _place(block, number))
    report.read = len(rows)
    if mapping:
        # The columns of the table that gave the most rows, or of the first table when none did.
        sizes = [row.headers for row, _ in rows]
        headers = max(mapping.values(), key=sizes.count)
        report.columns = [k or "other" for k in column_keys(headers, {}, len(headers))]
    if not rows:
        if any(entry["reason"] == "page_scanned" for entry in report.build()["skipped_rows"]):
            return report.build("scanned")
        return report.build("no_rows" if mapping else "no_headings")
    order = _date_order([row for row, _ in rows])
    if order:
        report.date_order = order
        report.note("date_order_from_file")
        item.options["date_order"] = order
    for row, place in rows:
        for name, reason in _unclear(row):
            report.unclear(name, reason, place)
    return report.build()


def _cells(row, *names):
    keys = column_keys(row.headers, {}, len(row.cells))
    return [(key, cell) for key, cell in zip(keys, row.cells) if key in names]


def _dates(row):
    """The date cells the importer uses: the transaction date, or the posting date when there is no other."""
    return _cells(row, "date") or _cells(row, "posting_date")


def _date_order(rows):
    """"dmy" or "mdy" when only that order fits every date in the file; "" when unneeded or undecided."""
    unclear = [cell["value"] for row in rows for _, cell in _dates(row)
               if date_problem(cell["value"]) == "day_month_unclear"]
    fits = [order for order in ("dmy", "mdy") if unclear and all(parse_date(v, order) for v in unclear)]
    return fits[0] if len(fits) == 1 else ""


def _unclear(row):
    """(field, reason) for each value the importer would leave for the reviewer."""
    values = suggest(row)
    if not values["date"]:
        cells = _dates(row)
        yield "date", date_problem(cells[0][1]["value"]) if len(cells) == 1 else "not_a_date"
    if too_wide(row):
        yield "amount", "too_many_columns"
        return
    money = [(key, cell) for key, cell in _cells(row, *MONEY) if cell["value"].strip()]
    if values["column"] is None:
        unreadable = [cell for _, cell in money if not parse_money(cell["value"])]
        empty = all(not parse_money(cell["value"]).strip("0.") for _, cell in money)
        yield "amount", (amount_problem(unreadable[0]["value"]) if unreadable else "zero" if empty else "both_columns")
    elif "cached" in money[0][1] and not values["amount"]:
        yield "amount", "formula"
    elif not values["amount"]:
        yield "amount", amount_problem(row.cells[values["column"]]["value"])
    elif not values["amount"].strip("0."):
        yield "amount", "zero"
    elif not values["direction"]:
        raw = row.cells[values["column"]]["value"]
        single = column_keys(row.headers, {}, len(row.cells))[values["column"]] == "amount"
        worded = money_word(raw) or any(direction_word(cell["value"]) for _, cell in _cells(row, "type"))
        yield "direction", "conflict" if worded or not single else "sign_only"
    if not values["currency"]:
        column = values["column"]
        stated = column is not None and (money_currency(row.cells[column]["value"]) or heading_currency(row.headers[column]))
        yield "currency", "conflict" if stated else "not_stated"
