"""Read a filed pleading's first pages and endorsement: court, registry, file number, the style of proceeding
the address for service, and the lawyer who signed it (with the firm named in the address for service).

Pure text parsing, so it can be tested without files. The result is a proposal; nothing is saved here.
BC Supreme Court pleadings print, near the top:

    No. S-123456
    Vancouver Registry
    In the Supreme Court of British Columbia
    Between
    JANE SMITH
    Plaintiff
    and
    ACME HOLDINGS LTD. and BETA CORP.
    Defendants
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

FILE_NO_RE = re.compile(r"^\s*(?:court\s+file\s+|action\s+)?no\.?\s*:?\s*([A-Z]{0,4}[-‐–]?\d[\d\-‐–/]*)\s*$", re.IGNORECASE)
REGISTRY_RE = re.compile(r"^\s*([A-Za-z][A-Za-z .'\-]{1,40}?)\s+registry\s*$", re.IGNORECASE)
COURT_RE = re.compile(r"^\s*in\s+the\s+((?:supreme\s+court|court\s+of\s+appeal|provincial\s+court)\b.*?)\s*$", re.IGNORECASE)
BETWEEN_RE = re.compile(r"^\s*between\s*:?\s*$", re.IGNORECASE)
AND_RE = re.compile(r"^\s*and\s*:?\s*$", re.IGNORECASE)
ROLE_WORDS = {
    "plaintiff": "plaintiff",
    "defendant": "defendant",
    "petitioner": "petitioner",
    "respondent": "respondent",
    "third party": "third_party",
    "plaintiff by counterclaim": "plaintiff_cc",
    "defendant by counterclaim": "defendant_cc",
}
ROLE_RE = re.compile(
    r"^\s*(plaintiffs?|defendants?|petitioners?|respondents?|third\s+part(?:y|ies)|"
    r"(?:plaintiffs?|defendants?)\s+by\s+(?:way\s+of\s+)?counterclaim)\s*$",
    re.IGNORECASE,
)
SERVICE_RE = re.compile(r"^\s*(?!fax|e-?mail)([\w’'\s]*?)address\s+for\s+service\s*:?\s*(.*)$", re.IGNORECASE)
EMAIL_SERVICE_RE = re.compile(r"e-?mail\s+address\s+for\s+service[^:]*:\s*([^\s@]+@[^\s@]+\.\w+)", re.IGNORECASE)
SERVICE_STOP_RE = re.compile(r"(fax|e-?mail|place\s+of\s+trial|address\s+of\s+the\s+registry|date\s*:|signature)", re.IGNORECASE)
POSTAL_RE = re.compile(r"\b([A-Z]\d[A-Z])\s?(\d[A-Z]\d)\b")
PROVINCES = ("BC", "B.C.", "British Columbia", "AB", "Alberta", "ON", "Ontario")
# The endorsement's signature line: "Signature of [ ] plaintiff [x] lawyer for plaintiff(s)", then the name.
LAWYER_TICKED_RE = re.compile(r"(?:\[\s*[xX✓✔]\s*\]|[☒☑])\s*lawyer\s+for", re.IGNORECASE)
LAWYER_SIGNATURE_RE = re.compile(r"^\s*signature\s+of\s+(?:the\s+)?lawyer\s+for\b", re.IGNORECASE)
LAWYER_NAMED_RE = re.compile(
    r"^\s*(?:name\s+of\s+)?(?:lawyer|counsel|solicitor)(?:\s+for\s+[\w\s()']+?)?\s*:\s*(.+?)\s*$", re.IGNORECASE
)
FIRM_RE = re.compile(
    r"\b(llp|law\s+corp(?:oration)?|barristers?|solicitors?|lawyers|law\s+(?:group|office|firm)|legal|law)\b",
    re.IGNORECASE,
)
PERSON_NAME_RE = re.compile(r"^[A-Za-zÀ-ÿ'’.\-]+(?:\s+[A-Za-zÀ-ÿ'’.\-]+){1,4}$")
HEADER_LINES = 60  # the heading and style of proceeding are on the first page
SMALL_WORDS = {"and", "of", "the", "de", "la", "du", "von", "van"}
KEEP_UPPER = {"BC", "LLP", "LLC", "ULC", "II", "III", "IV", "ICBC", "RBC", "TD"}


@dataclass
class StyledParty:
    name: str
    role: str  # ProceedingParty.Role value


@dataclass
class ServiceAddress:
    label: str  # e.g. "Plaintiff's"
    lines: list[str]
    email: str = ""


@dataclass
class Signer:
    name: str
    firm: str = ""


@dataclass
class PleadingHeader:
    file_number: str = ""
    registry: str = ""
    court: str = ""
    parties: list[StyledParty] = field(default_factory=list)
    service: list[ServiceAddress] = field(default_factory=list)
    lawyers: list[Signer] = field(default_factory=list)


def tidy_name(raw: str) -> str:
    """'ACME HOLDINGS LTD.' -> 'Acme Holdings Ltd.'; names already in mixed case are kept."""
    name = re.sub(r"\s+", " ", raw).strip(" ,;")
    letters = [c for c in name if c.isalpha()]
    if not letters or sum(c.isupper() for c in letters) / len(letters) < 0.8:
        return name  # already in mixed case
    words = []
    for i, w in enumerate(name.split(" ")):
        bare = w.strip(".,()")
        if bare in KEEP_UPPER:
            words.append(w)
        elif i and w.lower() in SMALL_WORDS:
            words.append(w.lower())
        else:
            words.append("-".join(part[:1].upper() + part[1:].lower() for part in w.split("-")))
    joined = re.sub(r"\bMc([a-z])", lambda m: "Mc" + m.group(1).upper(), " ".join(words))
    return re.sub(r"\b([OD])(['’])([a-z])", lambda m: m.group(1) + m.group(2) + m.group(3).upper(), joined)


def _role(line: str) -> str:
    words = re.sub(r"\s+", " ", line.strip().lower())
    if words.startswith("third part"):
        return "third_party"
    for word in ("plaintiff", "defendant", "petitioner", "respondent"):
        if words.startswith(word):
            return ROLE_WORDS[f"{word} by counterclaim"] if "counterclaim" in words and word in ("plaintiff", "defendant") else word
    return ""


def _split_names(lines: list[str]) -> list[str]:
    joined = " ".join(x.strip() for x in lines if x.strip())
    joined = re.sub(r",?\s+and\s+(?=[A-Z])", ", ", joined)
    return [tidy_name(n) for n in re.split(r"\s*[,;]\s*(?=[A-Z])", joined) if tidy_name(n)]


def _style(lines: list[str]) -> list[StyledParty]:
    start = next((i for i, x in enumerate(lines) if BETWEEN_RE.match(x)), None)
    if start is None:
        return []
    out: list[StyledParty] = []
    names: list[str] = []
    for line in lines[start + 1:]:
        if not line.strip() or AND_RE.match(line):
            continue
        if ROLE_RE.match(line):
            role = _role(line)
            out += [StyledParty(n, role) for n in _split_names(names) if role]
            names = []
            continue
        if re.match(r"^\s*(notice|response|petition|reply|counterclaim|third\s+party\s+notice)\b", line, re.IGNORECASE) and out:
            break  # the document's own title follows the style of proceeding
        names.append(line)
        if len(names) > 12:
            break
    return out


def _service(lines: list[str]) -> list[ServiceAddress]:
    out: list[ServiceAddress] = []
    for i, line in enumerate(lines):
        m = SERVICE_RE.match(line)
        if not m:
            continue
        collected = [m.group(2).strip()] if m.group(2).strip() else []
        for nxt in lines[i + 1:i + 6]:
            if not nxt.strip() or SERVICE_STOP_RE.search(nxt) or SERVICE_RE.match(nxt):
                break
            collected.append(nxt.strip())
        if collected:
            out.append(ServiceAddress(label=m.group(1).strip(), lines=collected))
    text = "\n".join(lines)
    email = EMAIL_SERVICE_RE.search(text)
    if email and out:
        out[0].email = email.group(1).rstrip(".,;")
    return out


def _person_line(line: str) -> str:
    """The line as a person's name, or "" when it reads as something else (a date, a form label, a blank)."""
    text = re.sub(r"\s+", " ", line.strip(" _\t,;"))
    if not text or ":" in text or any(c.isdigit() for c in text) or not PERSON_NAME_RE.match(text):
        return ""
    if FIRM_RE.search(text) or re.match(r"^(signature|date|lawyer|plaintiff|defendant|counsel)\b", text, re.IGNORECASE):
        return ""
    return tidy_name(text)


def firm_name(service: list[ServiceAddress]) -> str:
    """The firm, when the address for service starts with one ("Smith Law LLP", "c/o Lee & Co., Barristers")."""
    if not service:
        return ""
    first = re.sub(r"^\s*c/o\s+", "", service[0].lines[0], flags=re.IGNORECASE).strip(" ,")
    return tidy_name(first) if first and FIRM_RE.search(first) and not first[:1].isdigit() else ""


def _lawyers(lines: list[str], service: list[ServiceAddress]) -> list[Signer]:
    """Lawyers named in the endorsement: a ticked "lawyer for" signature line followed by the printed name, or
    a "Lawyer: …" / "Name of lawyer: …" line. An unticked signature box names nobody."""
    names: list[str] = []
    for i, line in enumerate(lines):
        if m := LAWYER_NAMED_RE.match(line):
            names.append(_person_line(m.group(1)))
            continue
        if LAWYER_TICKED_RE.search(line) or LAWYER_SIGNATURE_RE.match(line):
            names.append(next((n for n in map(_person_line, lines[i + 1:i + 4]) if n), ""))
    firm = firm_name(service)
    seen: set[str] = set()
    out = []
    for n in names:
        if n and n.lower() not in seen:
            seen.add(n.lower())
            out.append(Signer(n, firm))
    return out


def parse(pages: list[tuple[int, str]]) -> PleadingHeader:
    all_lines = [ln for _, text in pages for ln in (text or "").splitlines()]
    head = [ln for ln in all_lines[:HEADER_LINES]]
    h = PleadingHeader()
    for line in head:
        if not h.file_number and (m := FILE_NO_RE.match(line)):
            h.file_number = re.sub(r"[‐–]", "-", m.group(1)).upper()
        elif not h.registry and (m := REGISTRY_RE.match(line)) and "court" not in line.lower():
            h.registry = tidy_name(m.group(1).strip())
        elif not h.court and (m := COURT_RE.match(line)):
            h.court = tidy_name(m.group(1)).replace("Of", "of").replace("British columbia", "British Columbia")
            h.court = h.court[:1].upper() + h.court[1:]
    h.parties = _style(head)
    h.service = _service(all_lines)
    h.lawyers = _lawyers(all_lines, h.service)
    return h


def split_address(lines: list[str]) -> dict:
    """Best-effort fields for a PartyAddress from printed address lines; the user checks them."""
    text = ", ".join(lines)
    parts = [p.strip() for p in re.split(r",|\n", text) if p.strip()]
    out = {"line1": "", "line2": "", "city": "", "region": "", "postal_code": "", "country": ""}
    m = POSTAL_RE.search(text)
    if m:
        out["postal_code"] = f"{m.group(1)} {m.group(2)}"
        parts = [POSTAL_RE.sub("", p).strip() for p in parts]
        parts = [p for p in parts if p]
    for prov in PROVINCES:
        for i, p in enumerate(parts):
            if p == prov or p.endswith(" " + prov):
                out["region"] = "BC" if prov in ("B.C.", "British Columbia") else prov
                rest = p[: -len(prov)].strip()
                parts[i] = rest
                if rest:
                    out["city"] = rest
                    parts.pop(i)
                else:
                    parts.pop(i)
                    if i > 0 and not out["city"]:
                        out["city"] = parts.pop(i - 1)
                break
        if out["region"]:
            break
    if parts:
        out["line1"] = parts[0]
    if len(parts) > 1:
        out["line2"] = ", ".join(parts[1:])
    return {k: v[:200] for k, v in out.items()}
