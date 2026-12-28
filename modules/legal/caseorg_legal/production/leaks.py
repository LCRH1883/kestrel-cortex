"""Leak check for the shared production folder: re-read what was written and refuse it if anything private got in.

After the folder is built, every file in the archive and the archive listing itself are read back:

- Every file name must be one the folder is allowed to hold (documents named by production number plus the
  fixed index, manifest and verifier files). Anything else, such as a search index or AI text, fails.
- A produced document must have exactly the fingerprint recorded when it was written, and neither it nor the
  stored file it came from may be a file this case may not share (privileged, restricted, not approved).
- Every generated file (index.csv, index.pdf, production.json, manifest.json, verify_pack.py) is searched for
  evidence labels, notes, tags, private reasons, other-case labels and the fingerprints of blocked files.
  index.pdf is searched by its extracted text.
- verify_pack.py's own check runs on the unpacked folder.

The documents' own content is evidence the user chose to produce, so it is checked by fingerprint, not by words:
a letter may quote a label or a note may quote a letter, and neither makes the letter a leak.
"""

from __future__ import annotations

import hashlib
import io
import re
import tempfile
import zipfile
from pathlib import Path

from django.db.models import Q

from caseorg_core.citations.models import SourceComment
from caseorg_core.documents import scope
from caseorg_core.documents.models import CaseEvidence, EvidenceFlag, EvidenceItem, UseGrant
from caseorg_core.extraction.models import Rendition
from caseorg_core.review import policy
from caseorg_core.review.models import ItemTag, PrivilegeAssessment, Restriction, ReviewDecision
from caseorg_legal.binders.export import VERIFY_PACK_PY
from caseorg_legal.binders.models import CaseAlias

from .services import ALIAS_NAMESPACE

FIXED_NAMES = {"index.csv", "index.pdf", "production.json", "manifest.json", "verify_pack.py"}
MIN_TEXT = 4  # shorter free text (a tag called "A") can't be told apart from ordinary words
LEAD = 40  # a long note is also looked for by its opening words, in case only part of it was copied

EVIDENCE_LABEL = "evidence label"
NOTE = "note"
TAG = "tag"
PRIVATE_REASON = "private reason"
OTHER_CASE = "other-case label"
OTHER_CASE_TITLE = "other case's title"
CASE_LABEL = "case label"
BLOCKED_FILE = "fingerprint of a file this case may not share"


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _add(terms: dict[str, str], kind: str, text: str, *, minimum: int = MIN_TEXT) -> None:
    text = _norm(text)
    if len(text) < minimum:
        return
    terms.setdefault(text, kind)
    if len(text) > LEAD * 2:
        terms.setdefault(text[:LEAD].strip(), kind)


def collect_terms(proceeding, item_ids: set[int]) -> dict[str, str]:
    """Words that must never appear in the shared folder, each with what kind of thing it is."""
    case_items = set(CaseEvidence.objects.filter(proceeding=proceeding).values_list("evidence_item_id", flat=True))
    items = case_items | set(item_ids)
    terms: dict[str, str] = {}
    for label in EvidenceItem.objects.filter(pk__in=items).values_list("label", flat=True):
        _add(terms, EVIDENCE_LABEL, label, minimum=2)
    for alias in CaseAlias.objects.filter(evidence_item_id__in=items).exclude(
            proceeding=proceeding, namespace=ALIAS_NAMESPACE).values("proceeding_id", "label", "notes"):
        kind = CASE_LABEL if alias["proceeding_id"] == proceeding.pk else OTHER_CASE
        _add(terms, kind, alias["label"], minimum=3)
        _add(terms, NOTE, alias["notes"])
    for code, title in (CaseEvidence.objects.filter(evidence_item_id__in=item_ids).exclude(proceeding=proceeding)
                        .values_list("proceeding__code", "proceeding__title").distinct()):
        _add(terms, OTHER_CASE, code, minimum=3)
        _add(terms, OTHER_CASE_TITLE, title)
    for origin_code, origin_label, origin_item_label, origin_title in (
        EvidenceItem.objects.filter(pk__in=items)
        .exclude(origin_case_code="")
        .values_list("origin_case_code", "origin_case_label", "origin_item_label", "origin_proceeding__title")
    ):
        _add(terms, OTHER_CASE, origin_code, minimum=3)
        _add(terms, OTHER_CASE_TITLE, origin_label)
        _add(terms, EVIDENCE_LABEL, origin_item_label, minimum=2)
        if origin_title:
            _add(terms, OTHER_CASE_TITLE, origin_title)
    for name in ItemTag.objects.filter(item_id__in=items).values_list("tag__name", flat=True).distinct():
        _add(terms, TAG, name)
    for note in EvidenceFlag.objects.filter(evidence_item_id__in=items).values_list("note", flat=True):
        _add(terms, NOTE, note)
    for body in SourceComment.objects.filter(Q(proceeding=proceeding) | Q(anchor__version__evidence_item_id__in=items)
                                             ).values_list("body", flat=True):
        _add(terms, NOTE, body)
    for text in ReviewDecision.objects.filter(item_id__in=items).values_list("rationale", flat=True):
        _add(terms, PRIVATE_REASON, text)
    for text in PrivilegeAssessment.objects.filter(item_id__in=items).values_list("private_rationale", flat=True):
        _add(terms, PRIVATE_REASON, text)
    for text in Restriction.objects.filter(Q(item_id__in=items) | Q(acquisition__evidence_item_id__in=items)
                                           ).values_list("basis", flat=True):
        _add(terms, PRIVATE_REASON, text)
    for text in UseGrant.objects.filter(acquisition__evidence_item_id__in=items).values_list("basis", flat=True):
        _add(terms, PRIVATE_REASON, text)
    for text in EvidenceItem.objects.filter(pk__in=items).values_list("trash_reason", flat=True):
        _add(terms, NOTE, text)
    return terms


def blocked_hashes(user, proceeding) -> set[str]:
    """Fingerprints of every stored file (and its PDF copies) in this case that may not be shared."""
    out: set[str] = set()
    versions = scope.all_visible_versions(proceeding).select_related("blob", "evidence_item")
    for v in versions:
        decision = policy.decide(user, proceeding, version=v, destination=policy.EXPORT_SHARED)
        if decision.allowed:
            continue
        out.add(v.blob.sha256)
        out.update(Rendition.objects.filter(source_version=v).values_list("blob__sha256", flat=True))
    return out


def _pdf_text(data: bytes) -> str:
    import pdfplumber

    with pdfplumber.open(io.BytesIO(data)) as pdf:
        return "\n".join(page.extract_text() or "" for page in pdf.pages)


def _verify_pack(zf: zipfile.ZipFile) -> list[str]:
    namespace: dict = {"__name__": "production_verify_pack"}
    exec(compile(VERIFY_PACK_PY, "verify_pack.py", "exec"), namespace)  # noqa: S102 - our own verifier source
    with tempfile.TemporaryDirectory(prefix="production-verify-") as tmp:
        zf.extractall(tmp)
        ok, errors = namespace["verify_pack"](Path(tmp))
    return [] if ok else errors


def _finding(file: str, kind: str, term: str) -> dict:
    return {"file": file, "kind": kind, "term": term,
            "message": f"{file} would contain private information ({kind}: {term[:60]})."}


LABEL_KINDS = {EVIDENCE_LABEL, OTHER_CASE, CASE_LABEL}


def check(content: bytes, *, documents: dict[str, dict], terms: dict[str, str], blocked: set[str],
          allowed_text: str = "") -> list[dict]:
    """Every problem found in the archive. ``documents`` maps each document's name in the archive to
    {"sha256": what was written, "source_sha256": the stored file it came from}.

    ``allowed_text`` is what the folder is meant to say (column headings, the production's title and recipient,
    the style of cause): a tag or note that is also an ordinary word in it ("Production") is not a leak. Labels
    and fingerprints are never excused.
    """
    findings: list[dict] = []
    allowed = _norm(allowed_text)
    words = sorted((t for t, kind in terms.items() if kind in LABEL_KINDS or t not in allowed),
                   key=len, reverse=True)
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        names = zf.namelist()
        listing = "\n".join(names)
        for term in words:
            if term in listing:
                findings.append(_finding("The archive listing", terms[term], term))
        for h in blocked:
            if h in listing:
                findings.append(_finding("The archive listing", BLOCKED_FILE, h))
        for name in names:
            if name not in FIXED_NAMES and name not in documents:
                findings.append({"file": name, "kind": "unexpected file", "term": name,
                                 "message": f"{name} is not a file a production folder may hold."})
        for name in sorted(set(FIXED_NAMES) | set(documents)):
            if name not in names:
                findings.append({"file": name, "kind": "missing file", "term": name,
                                 "message": f"{name} is missing from the production folder."})
        for name in names:
            data = zf.read(name)
            sha = hashlib.sha256(data).hexdigest()
            if name in documents:
                expected = documents[name]
                if sha != expected["sha256"]:
                    findings.append({"file": name, "kind": "changed file", "term": sha,
                                     "message": f"{name} is not the file that was written."})
                if sha in blocked or expected["source_sha256"] in blocked:
                    findings.append(_finding(name, BLOCKED_FILE, expected["source_sha256"]))
                continue
            if name.endswith(".pdf"):
                text = _norm(_pdf_text(data))
            else:
                text = _norm(data.decode("utf-8", errors="replace"))
            if sha in blocked:
                findings.append(_finding(name, BLOCKED_FILE, sha))
            for h in blocked:
                if h in text:
                    findings.append(_finding(name, BLOCKED_FILE, h))
            for term in words:
                if term in text:
                    findings.append(_finding(name, terms[term], term))
        if not findings:
            findings += [{"file": "manifest.json", "kind": "verify", "term": e, "message": e}
                         for e in _verify_pack(zf)]
    return findings
