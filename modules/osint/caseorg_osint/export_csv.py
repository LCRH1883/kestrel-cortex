"""Produce the spreadsheet-safe recipient view for both preview and download."""

import csv
import io
import json

from rest_framework.exceptions import ValidationError

from caseorg_core.documents.csv_export import text_cell

from .export_selection import selection
from .reports import preview_token, verified_sources

MAX_RECORDS = 80
COLUMNS = {
    "entities": ("entity_id", "label", "kind", "aliases", "namespace", "identifier"),
    "relationships": ("relationship_id", "source_id", "source_label", "relationship",
                      "target_id", "target_label", "confidence"),
    "events": ("event_id", "title", "date_start", "date_end", "precision", "approximate",
               "confidence", "relationship_id"),
    "places": ("place_id", "title", "latitude", "longitude", "radius_km", "precision",
               "confidence", "entity_id", "event_id"),
}
PROVENANCE = ("citation_role", "cited_record_id", "anchor_id", "original_id",
              "original_version", "filename", "locator", "sha256")


def _record(kind, row):
    if kind == "entities":
        return row.pk, row.label, row.kind, json.dumps(row.aliases, ensure_ascii=False), row.namespace, row.identifier
    if kind == "relationships":
        return row.pk, row.source_id, row.source.label, row.kind, row.target_id, row.target.label, row.confidence
    if kind == "events":
        return (row.pk, row.title, row.date_start, row.date_end, row.precision,
                str(row.approximate).lower(), row.confidence, row.relationship_id)
    return (row.pk, row.title, row.latitude, row.longitude, row.radius_km, row.precision,
            row.confidence, row.entity_id, row.event_id)


def _cell(value):
    # Never convert typed negative coordinates to escaped text.
    if isinstance(value, str):
        return text_cell(value)
    return "" if value is None else str(value)


def export_table(inv, user, kind, ids):
    selected, versions = selection(inv, user, kind, ids, for_report=True)
    required = {anchor for _, refs in selected for _, _, anchor in refs}
    if len(required) > 80:
        raise ValidationError({"ids": "Choose fewer records. Include up to 80 distinct citations per CSV file."})
    # Includes linked events, relationship endpoints and identifier evidence.
    # The report verifier rechecks sharing, locks originals and verifies pinned bytes.
    anchors = verified_sources(required, inv, user, for_report=True)
    columns = COLUMNS[kind] + PROVENANCE
    rows = []
    for record, refs in selected:
        fields = _record(kind, record)
        for role, record_id, pk in refs:
            anchor = anchors[pk]
            source = anchor.acquisition
            evidence = (role, record_id, pk, source.pk, source.version, source.filename, anchor.locator, source.sha256)
            rows.append([_cell(value) for value in (*fields, *evidence)])
    table = {"kind": kind, "ids": ids, "columns": columns, "rows": rows,
             "original_count": len({a.acquisition_id for a in anchors.values()})}
    return {**table, "preview_token": preview_token({"investigation": inv.pk, "versions": versions, **table})}


def csv_bytes(table):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writerow(table["columns"])
    writer.writerows(table["rows"])
    return stream.getvalue().encode("utf-8-sig")
