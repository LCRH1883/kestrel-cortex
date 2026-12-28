"""People CSV: export a case's parties, and import them with a preview first.

Columns: name, kind, short name, roles, emails, phones. Several roles, emails or phones share one cell, separated
by semicolons. Import matches a person by exact name (or creates one), adds the roles they do not have yet (side
Neutral; change it afterwards) and the emails and phones they do not have yet. Nothing is removed or renamed.

Cells are formula-safe both ways: an exported cell that a spreadsheet could run as a formula starts with an
apostrophe (``documents.csv_export.text_cell``); on import that apostrophe is taken off again.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json

from django.db import transaction

from caseorg_core.documents.csv_export import text_cell

from . import parties as party_services
from .merge_models import merged_ids
from .models import Party, PartyIdentifier, Proceeding, ProceedingParty
from .party_models import normalize_identifier
from .roles import counted

COLUMNS = ["name", "kind", "short name", "roles", "emails", "phones"]
MAX_ROWS = 2000
MAX_BYTES = 1_000_000

ROLE_BY_WORD = {}
for value, label in ProceedingParty.Role.choices:
    ROLE_BY_WORD[value.lower()] = value
    ROLE_BY_WORD[label.lower()] = value
KIND_BY_WORD = {v.lower(): v for v in Party.Kind.values} | {l.lower(): v for v, l in Party.Kind.choices}


class CsvError(ValueError):
    pass


class StalePreview(CsvError):
    pass


def _split(cell: str) -> list[str]:
    return [p.strip() for p in (cell or "").split(";") if p.strip()]


def export_csv(proceeding: Proceeding) -> str:
    rows: dict[int, dict] = {}
    links = (counted(ProceedingParty.objects.filter(proceeding=proceeding))
             .exclude(status=ProceedingParty.Status.REMOVED)
             .select_related("party"))
    role_rank = {value: i for i, value in enumerate(ProceedingParty.Role.values)}
    for pp in sorted(links, key=lambda pp: (role_rank.get(pp.role, 99), pp.order)):
        row = rows.setdefault(pp.party_id, {"party": pp.party, "roles": []})
        row["roles"].append(pp.get_role_display())
    contacts: dict[int, dict[str, list[str]]] = {}
    for ident in PartyIdentifier.objects.filter(party_id__in=rows, kind__in=["email", "phone"]).order_by("id"):
        contacts.setdefault(ident.party_id, {"email": [], "phone": []})[ident.kind].append(ident.value)
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(COLUMNS)
    for party_id, row in sorted(rows.items(), key=lambda kv: kv[1]["party"].name.lower()):
        party = row["party"]
        found = contacts.get(party_id, {"email": [], "phone": []})
        writer.writerow([text_cell(v) for v in (
            party.name, party.get_kind_display(), party.short_name, "; ".join(row["roles"]),
            "; ".join(found["email"]), "; ".join(found["phone"]),
        )])
    return out.getvalue()


def _unprotect(cell: str) -> str:
    """Take off the apostrophe an export put before a formula-like cell, so a round trip gives the same text."""
    cell = (cell or "").strip()
    if cell.startswith("'") and text_cell(cell[1:]) == cell:
        return cell[1:]
    return cell


def _read(text: str) -> list[dict]:
    if not isinstance(text, str) or not text.strip():
        raise CsvError("The file is empty.")
    if "\x00" in text:
        raise CsvError("The file contains a null character. Save it as UTF-8 CSV and try again.")
    try:
        if len(text.encode("utf-8")) > MAX_BYTES:
            raise CsvError("The file is too large (1 MB at most).")
        return _rows(csv.reader(io.StringIO(text.lstrip("\ufeff"), newline=""), strict=True))
    except (csv.Error, UnicodeError) as exc:
        raise CsvError("Check the quoting and text encoding of the CSV file.") from exc


def _rows(reader) -> list[dict]:
    header = [h.strip().lower().replace("_", " ") for h in next(reader, [])]
    if "name" not in header:
        raise CsvError("The first row must name the columns, with at least a name column.")
    for column in COLUMNS:
        if header.count(column) > 1:
            raise CsvError(f"The column {column} appears more than once.")
    rows = []
    for number, cells in enumerate(reader, start=2):
        if not any(c.strip() for c in cells):
            continue
        if len(rows) >= MAX_ROWS:
            raise CsvError(f"At most {MAX_ROWS} people at a time.")
        if any(c.strip() for c in cells[len(header):]):
            raise CsvError(f"Row {number} has more values than column headings.")
        values = {col: _unprotect(cells[i]) if i < len(cells) else "" for i, col in enumerate(header) if col in COLUMNS}
        rows.append({"line": number, **{c: values.get(c, "") for c in COLUMNS}})
    return rows


def _match(name: str, proceeding: Proceeding) -> tuple[Party | None, str | None]:
    found = list(Party.objects.filter(name=name).exclude(id__in=merged_ids()))
    if len(found) > 1:
        in_case = [p for p in found if p.roles.filter(proceeding=proceeding).exists()]
        if len(in_case) == 1:
            return in_case[0], None
        return None, f"{len(found)} people are called {name}; add this one by hand."
    return (found[0] if found else None), None


def plan(proceeding: Proceeding, text: str) -> list[dict]:
    """What the import would do, row by row. Nothing is written."""
    out = []
    seen: set[str] = set()
    for row in _read(text):
        name = row["name"]
        item = {"line": row["line"], "name": name, "action": "error", "notes": [], "add_roles": [],
                "add_emails": [], "add_phones": [], "kind": "", "short_name": row["short name"]}
        out.append(item)
        if not name:
            item["notes"].append("No name.")
            continue
        if len(name) > 200 or len(item["short_name"]) > 60:
            item["notes"].append("Use at most 200 characters for the name and 60 for the short name.")
            continue
        if name in seen:
            item["notes"].append("This name is on an earlier row.")
            continue
        seen.add(name)
        kind = KIND_BY_WORD.get(row["kind"].lower(), None) if row["kind"] else Party.Kind.PERSON
        if kind is None:
            item["notes"].append(f"Kind must be Person or Organization, not {row['kind']}.")
            continue
        item["kind"] = kind
        roles, problems = [], []
        for word in _split(row["roles"]):
            role = ROLE_BY_WORD.get(word.lower())
            if role is None:
                problems.append(f"Unknown role: {word}.")
            elif role in party_services.NOT_A_PARTY_ROLES:
                problems.append(party_services.WITNESS_MOVED)
            elif role not in roles:
                roles.append(role)
        if problems:
            item["notes"].extend(problems)
            continue
        party, err = _match(name, proceeding)
        if err:
            item["notes"].append(err)
            continue
        if party and row["kind"] and party.kind != kind:
            item["notes"].append("The kind differs from the existing person or organization with this name.")
            continue
        if party:
            item["kind"] = party.kind
        have_roles = set(party.roles.filter(proceeding=proceeding).values_list("role", flat=True)) if party else set()
        if not roles and not have_roles:
            item["notes"].append("Give at least one role, such as Plaintiff or Defendant.")
            continue
        item["add_roles"] = [r for r in roles if r not in have_roles]
        have = {(i.kind, i.normalized) for i in party.identifiers.all()} if party else set()
        for kind_key, cell, target in (("email", row["emails"], "add_emails"), ("phone", row["phones"], "add_phones")):
            for value in _split(cell):
                key = (kind_key, normalize_identifier(kind_key, value))
                if max(len(value), len(key[1])) > 300:
                    item["notes"].append(f"Use at most 300 characters for each {kind_key}.")
                    break
                if kind_key == "phone" and not key[1].lstrip("+"):
                    item["notes"].append("Each phone number needs at least one digit.")
                    break
                if key not in have:
                    have.add(key)
                    item[target].append(value)
        if item["notes"]:
            item.update(add_roles=[], add_emails=[], add_phones=[])
            continue
        item["party_id"] = party.id if party else None
        if party is None:
            item["action"] = "create"
        elif item["add_roles"] or item["add_emails"] or item["add_phones"]:
            item["action"] = "update"
        else:
            item["action"] = "same"
        if item["add_roles"]:
            item["notes"].append("New roles start on the Neutral side; change the side afterwards if needed.")
    return out


def review_key(proceeding: Proceeding, rows: list[dict]) -> str:
    """Bind the preview to this case, the proposed changes and the actual people matched."""
    plan_bytes = json.dumps([proceeding.pk, bool(proceeding.court_file_number), rows],
                            sort_keys=True, ensure_ascii=False).encode()
    return hashlib.sha256(plan_bytes).hexdigest()


@transaction.atomic
def apply(proceeding: Proceeding, text: str, *, expected: str | None = None) -> dict:
    proceeding = Proceeding.objects.select_for_update().get(pk=proceeding.pk)
    rows = plan(proceeding, text)
    if expected is not None and expected != review_key(proceeding, rows):
        raise StalePreview("The people or proposed changes have changed. Choose the file again to review a fresh preview.")
    counts = {"created": 0, "updated": 0, "unchanged": 0, "skipped": 0}
    for item in rows:
        if item["action"] == "error":
            counts["skipped"] += 1
            continue
        if item["action"] == "same":
            counts["unchanged"] += 1
            continue
        if item["action"] == "create":
            party = Party.objects.create(name=item["name"], kind=item["kind"], short_name=item["short_name"])
            counts["created"] += 1
        else:
            party = Party.objects.get(pk=item["party_id"])
            counts["updated"] += 1
        for role in item["add_roles"]:
            last = (ProceedingParty.objects.filter(proceeding=proceeding, role=role)
                    .order_by("-order").values_list("order", flat=True).first())
            ProceedingParty.objects.create(
                proceeding=proceeding, party=party, role=role, side=ProceedingParty.Side.NEUTRAL,
                order=(last or 0) + 1,
                status=ProceedingParty.Status.NAMED if proceeding.court_file_number else ProceedingParty.Status.PROPOSED,
            )
        for kind_key, values in (("email", item["add_emails"]), ("phone", item["add_phones"])):
            for value in values:
                if not party.identifiers.filter(kind=kind_key, normalized=normalize_identifier(kind_key, value)).exists():
                    PartyIdentifier.objects.create(party=party, kind=kind_key, value=value, is_contact=True)
    party_services.refresh_title(proceeding)
    return {**counts, "rows": rows}
