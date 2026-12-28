"""Filter rows for list screens: each filter is a field, an operator and values ("Issue: any of A2, A3").

A list names the fields it can filter on; each row's values are read from the record as the reader may already see
it (after scope and policy), so a filter can never reveal or count what the list would not show.

Operators:
- ``any``       at least one of the values
- ``all``       every one of the values
- ``none``      none of the values
- ``empty``     the field has no value at all
- ``not_empty`` the field has at least one value
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

OPERATORS = ("any", "all", "none", "empty", "not_empty")
VALUED = ("any", "all", "none")
MAX_ROWS = 20
MAX_VALUES = 200
VALUE_MAX = 200


class FilterError(ValueError):
    """A filter that cannot be read; the message is plain language."""


def _norm(value) -> str:
    return str(value).strip().casefold()


def clean(raw, fields: Mapping[str, str]) -> list[dict]:
    """The canonical rows: known fields and operators, string values, no duplicates, valueless operators bare.

    ``fields`` maps each field key to its label (used in messages)."""
    if raw in (None, "", []):
        return []
    if not isinstance(raw, list) or len(raw) > MAX_ROWS:
        raise FilterError(f"Send at most {MAX_ROWS} filters as a list.")
    out: list[dict] = []
    for row in raw:
        if not isinstance(row, dict):
            raise FilterError("Each filter needs a field, an operator and values.")
        field, op = row.get("field"), row.get("op") or "any"
        if field not in fields:
            raise FilterError("One of the filters names a field this list does not have.")
        if op not in OPERATORS:
            raise FilterError(f"Choose how the {fields[field]} filter matches: any of, all of, none of, empty or "
                              "not empty.")
        if op not in VALUED:
            out.append({"field": field, "op": op})
            continue
        values = row.get("values")
        if not isinstance(values, list) or not values or len(values) > MAX_VALUES:
            raise FilterError(f"Choose at least one value for the {fields[field]} filter.")
        clean_values: list[str] = []
        for value in values:
            if isinstance(value, bool) or not isinstance(value, (str, int)):
                raise FilterError(f"The {fields[field]} filter has a value that is not text.")
            text = str(value).strip()
            if not text or len(text) > VALUE_MAX:
                raise FilterError(f"The {fields[field]} filter has an empty or overlong value.")
            if text not in clean_values:
                clean_values.append(text)
        out.append({"field": field, "op": op, "values": clean_values})
    return out


def matches(have: Iterable, op: str, wanted: Iterable = ()) -> bool:
    """Whether a record whose field holds ``have`` passes one filter row. Text compares without case."""
    held = {_norm(v) for v in have if v not in (None, "")}
    if op == "empty":
        return not held
    if op == "not_empty":
        return bool(held)
    want = {_norm(v) for v in wanted}
    if op == "any":
        return bool(held & want)
    if op == "all":
        return want <= held
    if op == "none":
        return not (held & want)
    raise FilterError("Unknown filter operator.")


def passes(values_of, rows: list[dict]) -> bool:
    """``values_of(field)`` gives the record's values for a field; every row must pass."""
    return all(matches(values_of(r["field"]), r["op"], r.get("values", ())) for r in rows)
