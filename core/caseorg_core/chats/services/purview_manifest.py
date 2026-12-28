"""Reading a Purview eDiscovery (Premium) direct export folder: what it is, its files and its item report.

    Reports-<export name>-<date>/   Items_0_<date>.csv (one row per item), Summary, Locations, Settings
    Items.1.001.<name>_files/Exchange/<mailbox>/TeamsMessagesData/*.html    chat transcripts
    Items.1.001.<name>_files/Exchange/<mailbox>/SkypeSpacesData/...         meeting chats (other layouts)

The Items CSV is the manifest. Columns are found by header name, whatever their order, and any of them may
be missing: a fact that is not in the report is simply left blank. Nothing here follows a symlink or writes.
"""

from __future__ import annotations

import codecs
import csv
import hashlib
import io
import os
import re
import stat
from dataclasses import dataclass, field
from pathlib import Path

REPORTS_RE = re.compile(r"^Reports-(?P<rest>.+)$", re.IGNORECASE)
# The date ends the folder name as Purview wrote it (e.g. 12.05.2026-0937AM); it is kept as written.
REPORT_DATE_RE = re.compile(r"^(?P<name>.+?)-(?P<date>\d{1,4}[._-]\d{1,2}[._-]\d{1,4}(?:[-_ T].*)?)$")
ITEMS_DIR_RE = re.compile(r"^Items\..*_files$", re.IGNORECASE)
ITEMS_CSV_RE = re.compile(r"^Items_\d+_.*\.csv$", re.IGNORECASE)
FIRST_ITEMS_CSV_RE = re.compile(r"^Items_0_.*\.csv$", re.IGNORECASE)
TRANSCRIPT_DIR = "teamsmessagesdata"
HTML_SUFFIXES = (".html", ".htm")
GAP_RE = re.compile(r"error|fail|unable|not (?:retriev|export|download|found)", re.IGNORECASE)
DETECT_MAX_DIRS = 2000
MANIFEST_MAX_BYTES = 512 * 1024 * 1024
MANIFEST_MAX_ROWS = 1_000_000
FIELD_MAX = 200

# Header names (lower case, letters and digits only) for each fact, most specific first.
COLUMNS = {
    "conversation_name": ("conversationname", "conversationtopic", "subjecttitle", "subject", "title"),
    "thread_id": ("threadid", "conversationid", "conversationthreadid"),
    "participants": ("participants", "threadparticipants", "recipients"),
    "custodian": ("custodian", "custodians", "custodianname", "mailbox", "locationname", "location"),
    "status": ("itemstatus", "status", "exportstatus", "retrievalstatus", "processingstatus", "errortype", "error"),
    "date": ("date", "itemdate", "sent", "created"),
}
PATH_COLUMNS = ("exportnativepath", "nativepath", "exportpath", "filepath", "compoundpath", "path",
                "nativefilename", "exportfilename", "filename", "name")
KNOWN_HEADERS = set(PATH_COLUMNS).union(*COLUMNS.values())


class ManifestError(Exception):
    pass


def _lstat_mode(p: Path) -> int:
    try:
        return p.lstat().st_mode
    except OSError:
        return 0


def _real_dir(p: Path) -> bool:
    return stat.S_ISDIR(_lstat_mode(p))


def _real_file(p: Path) -> bool:
    return stat.S_ISREG(_lstat_mode(p))


def _children(folder: Path) -> list[Path]:
    try:
        return sorted(folder.iterdir(), key=lambda p: p.name)
    except OSError:
        return []


def reports_dirs(folder: Path) -> list[Path]:
    return [p for p in _children(folder) if REPORTS_RE.match(p.name) and _real_dir(p)]


def items_dirs(folder: Path) -> list[Path]:
    return [p for p in _children(folder) if ITEMS_DIR_RE.match(p.name) and _real_dir(p)]


def manifest_files(reports: Path) -> list[Path]:
    return [p for p in _children(reports) if ITEMS_CSV_RE.match(p.name) and _real_file(p)]


def _has_transcript(items: Path) -> bool:
    seen = 0
    for base, dirs, files in os.walk(items, followlinks=False):
        seen += 1
        if seen > DETECT_MAX_DIRS:
            return False
        dirs.sort()
        if Path(base).name.lower() == TRANSCRIPT_DIR and any(f.lower().endswith(HTML_SUFFIXES) for f in files):
            return True
    return False


def is_export(folder: Path) -> bool:
    """A Reports-*/Items_0_*.csv item report and at least one Items.*_files/**/TeamsMessagesData/*.html."""
    try:
        if not _real_dir(folder):
            return False
        has_report = any(FIRST_ITEMS_CSV_RE.match(m.name) for r in reports_dirs(folder) for m in manifest_files(r))
        return has_report and any(_has_transcript(d) for d in items_dirs(folder))
    except (OSError, ValueError):
        return False


@dataclass
class ExportFile:
    path: Path
    relative: str  # inside the export folder, "/" separated
    custodian: str  # the mailbox folder under Exchange/, "" when the file is elsewhere


@dataclass
class Layout:
    folder: Path
    export_name: str
    export_date: str
    manifests: list[Path]
    html: list[ExportFile] = field(default_factory=list)
    other_files: int = 0  # images and other files next to the transcripts; not imported by this step


def _report_facts(reports: Path) -> tuple[str, str]:
    rest = REPORTS_RE.match(reports.name).group("rest")
    m = REPORT_DATE_RE.match(rest)
    return (m.group("name"), m.group("date")) if m else (rest, "")


def _custodian(parts: tuple[str, ...]) -> str:
    # Items.*_files / Exchange / <mailbox> / TeamsMessagesData / file
    return parts[2] if len(parts) > 3 and parts[1].lower() == "exchange" else ""


def layout(folder: Path) -> Layout:
    """Every HTML file under the export's Items.*_files folders, in a stable order."""
    reports = [r for r in reports_dirs(folder) if manifest_files(r)]
    if not reports or not items_dirs(folder):
        raise ManifestError("That folder is not a Purview export (no Reports-… folder with an Items CSV, "
                            "or no Items…_files folder)")
    name, date = _report_facts(reports[0])
    out = Layout(folder=folder, export_name=name, export_date=date,
                 manifests=[m for r in reports for m in manifest_files(r)])
    for items in items_dirs(folder):
        for base, dirs, files in os.walk(items, followlinks=False):
            dirs.sort()
            for fname in sorted(files):
                path = Path(base) / fname
                if fname.startswith(".") or not _real_file(path):
                    continue
                if not fname.lower().endswith(HTML_SUFFIXES):
                    out.other_files += 1
                    continue
                parts = path.relative_to(folder).parts
                out.html.append(ExportFile(path=path, relative="/".join(parts), custodian=_custodian(parts)))
    out.html.sort(key=lambda f: f.relative)
    return out


# ------------------------------------------------------------------ the Items CSV


def _key(header: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (header or "").lower())


def _norm_path(value: str) -> str:
    return re.sub(r"/+", "/", value.strip().replace("\\", "/")).strip("/").lower()


@dataclass
class Row:
    number: int  # line of the report as a spreadsheet shows it (the header is 1)
    report: str
    facts: dict  # conversation_name, thread_id, participants, custodian, status, date ("" when absent)
    paths: list[str]

    @property
    def is_gap(self) -> bool:
        return bool(GAP_RE.search(self.facts["status"]))

    def summary(self) -> dict:
        return {"report": self.report, "row": self.number, **self.facts}


@dataclass
class Manifest:
    rows: list[Row] = field(default_factory=list)
    files: list[dict] = field(default_factory=list)  # {name, sha256, rows}
    columns: dict = field(default_factory=dict)  # fact -> header used
    missing: list[str] = field(default_factory=list)
    _by_name: dict = field(default_factory=dict)

    def gaps(self) -> list[dict]:
        return [r.summary() for r in self.rows if r.is_gap]

    def row_for(self, relative: str) -> Row | None:
        """The report row naming this file: by path when the report gives one, else by a unique file name."""
        rel = _norm_path(relative)
        found = self._by_name.get(rel.rsplit("/", 1)[-1], [])
        paths = [(p, r) for p, r in found if "/" in p]
        if paths:
            exact = [(p, r) for p, r in paths if p == rel]
            found = exact or [(p, r) for p, r in paths if "/" in rel and
                              (rel.endswith("/" + p) or p.endswith("/" + rel))]
        rows = {id(r): r for _, r in found}
        return next(iter(rows.values())) if len(rows) == 1 else None

    def match_files(self, files: list[ExportFile]) -> dict[str, Row]:
        """Check the other direction too. A row can safely describe only one file in the whole export."""
        unique: dict[int, tuple[str, Row] | None] = {}
        for file in files:
            row = self.row_for(file.relative)
            if row:
                unique[id(row)] = None if id(row) in unique else (file.relative, row)
        return dict(pair for pair in unique.values() if pair)


def _pick(headers: dict[str, str], names: tuple[str, ...]) -> str | None:
    return next((headers[n] for n in names if n in headers), None)


def read_manifest(paths: list[Path], opener) -> Manifest:
    """Read the Items CSV files. ``opener`` opens a regular file for reading without following links."""
    csv.field_size_limit(max(csv.field_size_limit(), 16 * 1024 * 1024))
    out = Manifest()
    for path in paths:
        digest = hashlib.sha256()
        with opener(path) as raw:
            if os.fstat(raw.fileno()).st_size > MANIFEST_MAX_BYTES:
                raise ManifestError(f"The item report {path.name} is too large to read")
            data = raw.read()
        digest.update(data)
        try:
            encoding = "utf-16" if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)) else "utf-8-sig"
            text = data.decode(encoding)
            if "\x00" in text:
                raise ManifestError(f"The item report {path.name} contains a null character")
            reader = csv.reader(io.StringIO(text, newline=""), strict=True)
            names = next(reader, [])
            headers = {}
            for name in names:
                key = _key(name)
                if key in KNOWN_HEADERS and key in headers:
                    raise ManifestError(f"The item report {path.name} has a repeated column heading")
                headers[key] = name
            cols = {fact: _pick(headers, names) for fact, names in COLUMNS.items()}
            path_cols = [headers[n] for n in PATH_COLUMNS if n in headers]
            count = 0
            for number, cells in enumerate(reader, start=2):
                if not any(c.strip() for c in cells):
                    continue
                if any(c.strip() for c in cells[len(names):]):
                    raise ManifestError(f"Row {number} of {path.name} has more values than column headings")
                record = dict(zip(names, cells))
                count += 1
                if len(out.rows) >= MANIFEST_MAX_ROWS:
                    raise ManifestError("The item report has too many rows to read")
                facts = {fact: (record.get(col) or "").strip()[:FIELD_MAX * (10 if fact == "participants" else 1)]
                         if col else "" for fact, col in cols.items()}
                row = Row(number=number, report=path.name, facts=facts,
                          paths=[p for p in (_norm_path(record.get(c) or "") for c in path_cols) if p])
                out.rows.append(row)
                for p in row.paths:
                    out._by_name.setdefault(p.rsplit("/", 1)[-1], []).append((p, row))
        except (csv.Error, UnicodeError) as exc:
            raise ManifestError(f"The item report {path.name} can't be read as CSV: {exc}") from exc
        out.files.append({"name": path.name, "sha256": digest.hexdigest(), "rows": count})
        for fact, col in cols.items():
            if col:
                out.columns.setdefault(fact, col)
    out.missing = [fact for fact in COLUMNS if fact not in out.columns]
    return out
