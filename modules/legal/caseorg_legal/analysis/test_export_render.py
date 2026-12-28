"""Render tests: frozen analysis snapshot -> PDF / HTML / SVG / JSON / ZIP.

Fixtures are realistic ``SnapshotData`` per kind (web/src/features/analysis/exports/types.ts). Every user text
carries a fixed-length token (TKN###) so the leak check can prove that nothing outside the data reaches a file:
the tokens found in any output are a subset of the tokens in ``data``. A "restricted" record exists in the
fixture universe but is filtered out before rendering, as the snapshot builder does; its marker must never appear.
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
import zlib

import pdfplumber
import pytest

from caseorg_legal.analysis.services import export_render, export_svg
from caseorg_legal.binders.export import STAMP_PRIVATE, STAMP_SHAREABLE

FROZEN = "2026-11-20T14:05:00+00:00"
TOKEN = re.compile(r"TKN\d{3}")
EXCLUDED_MARKER = "EXCLUDEDMARKER7Q"
PRIVATE_ONLY_MARKER = "PRIVONLYMARKER4Z"
HOSTILE = '<script>alert("x")</script> & <foreignObject> <!-- c --> ]]> <a href="http://evil.example">x</a>'

EDITION = {"label": "Trial binder, edition 1", "frozen_at": "2026-10-01T09:00:00+00:00",
           "manifest_sha256": "ab" * 32}

# The universe a snapshot builder would draw from; S-records flagged restricted are left out of `data`.
SOURCE_UNIVERSE = [
    {"evidence_label": "EV-0042", "case_labels": ["P-12", "Tab 7"], "title": "Site diary TKN001", "version": 1,
     "page_start": 5, "page_end": 5, "quote": "Crew told to stop work at noon TKN002",
     "paper": [{"edition": "Trial binder, edition 1", "volume": "2", "tab": "7", "leaf": "143"}],
     "paper_missing": False, "restricted": False},
    {"evidence_label": "EV-0901", "case_labels": [], "title": f"Bridge memo {EXCLUDED_MARKER}", "version": 2,
     "page_start": 1, "page_end": 2, "quote": f"Restricted bridge text {EXCLUDED_MARKER}", "paper": [],
     "paper_missing": True, "restricted": True},
    {"evidence_label": "EV-0077", "case_labels": ["D-3"], "title": "Email chain TKN003", "version": 1,
     "page_start": 2, "page_end": 4, "quote": "Please confirm the stop order TKN004", "paper": [],
     "paper_missing": True, "restricted": False},
    {"evidence_label": "EV-0105", "case_labels": [], "title": "Inspection photo TKN005", "version": 1,
     "page_start": None, "page_end": None, "quote": "",
     "paper": [{"edition": "Trial binder, edition 1", "volume": "1", "tab": "3", "leaf": "40"}],
     "paper_missing": False, "restricted": False},
]


def _sources() -> list[dict]:
    out = []
    for s in SOURCE_UNIVERSE:
        if s["restricted"]:
            continue
        row = {k: v for k, v in s.items() if k != "restricted"}
        row["ref"] = f"S{len(out) + 1}"
        out.append(row)
    return out


def _base(kind: str, audience: str = "private") -> dict:
    return {
        "format": "case-organizer.analysis-snapshot/1",
        "kind": kind,
        "title": f"{kind.replace('_', ' ').title()} for A12 TKN010",
        "audience": audience,
        "proceeding": {"code": "C1", "title": "Northwind Builders v. Harbour Council TKN011"},
        "frozen_at": FROZEN,
        "binder_edition": dict(EDITION),
        "scope": "Allegation A12: Contractor told to stop work TKN012",
        "filters": ["Dates 2025-03-01 to 2025-06-30", "Strict: only what this case may see"],
        "revisions": {"inputs_sha256": "cd" * 32,
                      "records": [{"kind": "event", "id": 7, "revision": 3}, {"kind": "relation", "id": 9,
                                                                                "revision": None}]},
        "legend": [{"key": "disputed", "label": "Disputed", "description": "A party contests this TKN013"}],
        "notice": "Prepared from the private working analysis. Not evidence and not a finding.",
        "sources": _sources(),
        "authorities": [{"ref": "L1", "citation": "Harbour Works Ltd v. City TKN014, 2019 BCCA 12",
                         "pinpoint": "paras. 14–16", "role": "supporting"}],
    }


def chronology_data(audience: str = "private") -> dict:
    d = _base("chronology", audience)
    d["chronology"] = {"rows": [
        {"n": 1, "date_label": "March 2025", "precision": "month", "description": "Contract signed TKN020",
         "dispute": "", "sources": ["S2"]},
        {"n": 2, "date_label": "14 April 2025", "precision": "day",
         "description": "Site manager tells crew to stop work at noon; crew leaves the site TKN021 " + HOSTILE,
         "dispute": "Disputed", "sources": ["S1", "S3"]},
        {"n": 3, "date_label": "Spring 2025", "precision": "season", "description": "Inspection carried out TKN022",
         "dispute": "Accounts differ", "sources": ["S3"]},
    ] + [
        {"n": 4 + k, "date_label": f"{k + 1} May 2025", "precision": "day",
         "description": f"Follow-up correspondence about the stop order, item {k + 1} TKN023", "dispute": "",
         "sources": ["S2"]}
        for k in range(40)
    ]}
    return d


def matrix_data(audience: str = "private") -> dict:
    d = _base("matrix", audience)
    gaps = [f"No witness for the time of the order {PRIVATE_ONLY_MARKER} TKN030"] if audience == "private" else []
    d["matrix"] = {"claims": [{
        "local_id": "A12", "title": "Contractor told to stop work TKN031",
        "elements": [
            {"label": "Instruction given TKN032", "authorities": ["L1"], "gaps": gaps, "propositions": [
                {"local_id": "P4", "text": "The site manager instructed the crew to stop TKN033",
                 "supporting": ["S1"], "contrary": ["S2"], "qualifying": [],
                 "positions": [{"party": "Plaintiff", "stance": "asserts"},
                               {"party": "Defendant", "stance": "denies"}]},
                {"local_id": "P5", "text": "The instruction was given at noon TKN034",
                 "supporting": ["S1"], "contrary": [], "qualifying": ["S3"], "positions": []},
            ]},
            {"label": "Loss caused TKN035", "authorities": [], "gaps": [], "propositions": []},
        ],
    }]}
    return d


def relationship_data(audience: str = "private") -> dict:
    d = _base("relationship", audience)
    nodes1 = [
        {"id": "N1", "label": "Stop-work incident TKN040", "kind": "incident"},
        {"id": "N2", "label": "Manager tells crew to stop work at noon TKN041 " + HOSTILE, "kind": "event"},
        {"id": "N3", "label": "Crew leaves site TKN042", "kind": "event"},
        {"id": "N4", "label": "Site manager (Harbour Council) TKN043", "kind": "party"},
        {"id": "N5", "label": "Site diary, p. 5 TKN044", "kind": "anchor"},
        {"id": "N6", "label": "Council says no order was given TKN045", "kind": "prop"},
        {"id": "N7", "label": "Email asking to confirm stop order TKN046", "kind": "event"},
        {"id": "N8", "label": "Contractor told to stop work TKN047", "kind": "claim"},
        {"id": "N9", "label": "Inspection carried out TKN048", "kind": "event"},
        {"id": "N10", "label": "Harbour Works v City, paras. 14–16 TKN049", "kind": "pin"},
    ]
    edges1 = [
        {"id": "E1", "from": "N2", "to": "N1", "label": "part of", "register": "R1"},
        {"id": "E2", "from": "N3", "to": "N1", "label": "part of", "register": "R2"},
        {"id": "E3", "from": "N4", "to": "N2", "label": "actor in", "register": "R3"},
        {"id": "E4", "from": "N2", "to": "N3", "label": "followed by", "register": "R4"},
        {"id": "E5", "from": "N5", "to": "N2", "label": "records", "register": "R5"},
        {"id": "E6", "from": "N6", "to": "N2", "label": "contradicts", "register": "R6"},
        {"id": "E7", "from": "N3", "to": "N7", "label": "followed by", "register": "R7"},
        {"id": "E8", "from": "N7", "to": "N2", "label": "refers back to", "register": "R8"},  # cycle
        {"id": "E9", "from": "N1", "to": "N8", "label": "supports allegation", "register": "R9"},
        {"id": "E10", "from": "N9", "to": "N8", "label": "bears on", "register": "R10"},
        {"id": "E11", "from": "N10", "to": "N8", "label": "authority for", "register": "R11"},
        {"id": "E12", "from": "N4", "to": "N8", "label": "named in", "register": "R12"},  # long edge
        {"id": "E13", "from": "N5", "to": "N3", "label": "records", "register": "R13"},
    ]
    nodes2 = [
        {"id": "N1", "label": "Stop-work incident TKN040", "kind": "incident"},
        {"id": "N2", "label": "Payment dispute incident TKN050", "kind": "incident"},
        {"id": "N3", "label": "Invoice withheld TKN051", "kind": "event"},
    ]
    edges2 = [
        {"id": "E1", "from": "N1", "to": "N2", "label": "led to", "register": "R14"},
        {"id": "E2", "from": "N3", "to": "N2", "label": "part of", "register": "R15"},
    ]
    register = [{"ref": e["register"], "relation": e["label"], "from": "a", "to": "b",
                 "explanation": f"Why {e['register']} holds TKN060", "sources": ["S1"]} for e in edges1 + edges2]
    d["relationship"] = {"diagrams": [
        {"n": 1, "title": "Stop-work incident TKN040", "nodes": nodes1, "edges": edges1},
        {"n": 2, "title": "Links between incidents TKN052", "nodes": nodes2, "edges": edges2},
    ], "register": register}
    return d


def proof_data(audience: str = "private") -> dict:
    d = _base("proof", audience)
    prompts = [f"Check the diary timing {PRIVATE_ONLY_MARKER} TKN070"] if audience == "private" else []
    d["proof"] = {"steps": [
        {"local_id": "ST1", "conclusion": "The crew was told to stop work TKN071",
         "reasoning": "Two independent records agree on the instruction TKN072",
         "groups": [
             {"label": "G1", "kind_label": "Convergent", "premises": [
                 {"label": "Diary records the instruction at noon TKN073", "sources": ["S1"]},
                 {"label": "Email asks to confirm the stop order TKN074", "sources": ["S2"]}]},
             {"label": "G2", "kind_label": "Linked", "premises": [
                 {"label": "Crew left the site the same afternoon TKN075", "sources": ["S3"]},
                 {"label": "No other reason to leave is recorded TKN076", "sources": []}]},
         ],
         "challenges": [{"kind_label": "Undercutter", "by": "Defendant",
                         "reasoning": "The diary was written later TKN077", "sources": ["S1"]}],
         "authorities": ["L1"], "prompts": prompts},
        {"local_id": "ST2", "conclusion": "The stop caused the delay TKN078", "reasoning": "",
         "groups": [{"label": "G1", "kind_label": "Single", "premises": [
             {"label": "Work resumed only after two weeks TKN079", "sources": ["S2"]}]}],
         "challenges": [], "authorities": [], "prompts": []},
    ], "key": [{"term": "Convergent", "meaning": "Each premise supports the conclusion alone TKN080"},
               {"term": "Undercutter", "meaning": "Attacks the link, not the premise TKN081"}]}
    return d


def key_events_data() -> dict:
    d = _base("key_events")
    d["key_events"] = {"rows": [
        {"date_label": "14 April 2025", "description": "Stop-work instruction TKN090", "priority": "High",
         "explanation": "Turns on who gave the order TKN091", "indicators": "disputed; many sources"}]}
    return d


def worksheet_data() -> dict:
    d = _base("worksheet")
    d["worksheet"] = {"arguments": [
        {"title": "The order was given TKN095", "side": "Plaintiff",
         "steps": ["Diary entry at noon TKN096", "Email the same day TKN097"],
         "gaps": ["No witness statement yet TKN098"]}]}
    return d


def deep_relationship_data(audience: str = "private") -> dict:
    """Diagram 1: 14 columns (a chain with feeders, a long edge, a cycle and a self loop). Diagram 2: one incident
    with 24 events, so its first column is taller than any page."""
    d = _base("relationship", audience)
    kinds = ["event", "incident", "party", "anchor", "prop", "claim", "pin"]
    nodes1 = [{"id": f"N{k}", "kind": kinds[k % len(kinds)],
               "label": f"Step {k} in the stop-work sequence, recorded by the site diary TKN1{k:02d}"}
              for k in range(1, 25)]
    edges1: list[dict] = []

    def edge(a, b, label):
        ref = f"R{len(edges1) + 1}"
        edges1.append({"id": f"E{len(edges1) + 1}", "from": a, "to": b, "label": label, "register": ref})

    for k in range(1, 14):
        edge(f"N{k}", f"N{k + 1}", "followed by")
    for k in range(15, 19):
        edge(f"N{k}", "N5", "actor in")
    for k in range(19, 25):
        edge(f"N{k}", "N9", "records")
    edge("N2", "N11", "refers forward to")  # long edge across several parts
    edge("N12", "N6", "refers back to")  # cycle: drawn right to left
    edge("N7", "N7", "repeats")  # self loop
    nodes2 = [{"id": "N30", "kind": "incident", "label": "Stop-work incident TKN040"}] + [
        {"id": f"N{31 + k}", "kind": "event",
         "label": f"Event {k + 1} of the incident, with a label long enough to wrap onto lines TKN041"}
        for k in range(24)]
    edges2 = [{"id": f"F{k + 1}", "from": f"N{31 + k}", "to": "N30", "label": "part of", "register": f"R{60 + k}"}
              for k in range(24)]
    register = [{"ref": e["register"], "relation": e["label"], "from": e["from"], "to": e["to"],
                 "explanation": f"Why {e['register']} holds TKN060", "sources": ["S1"]} for e in edges1 + edges2]
    d["relationship"] = {"diagrams": [
        {"n": 1, "title": "Deep sequence TKN040", "nodes": nodes1, "edges": edges1},
        {"n": 2, "title": "Tall incident TKN052", "nodes": nodes2, "edges": edges2},
    ], "register": register}
    return d


def chain_relationship_data(n_nodes: int) -> dict:
    """One diagram: a chain of ``n_nodes`` columns."""
    d = _base("relationship")
    nodes = [{"id": f"N{k}", "kind": "event", "label": f"Event {k} TKN04{k % 10}"} for k in range(1, n_nodes + 1)]
    edges = [{"id": f"E{k}", "from": f"N{k}", "to": f"N{k + 1}", "label": "followed by", "register": f"R{k}"}
             for k in range(1, n_nodes)]
    d["relationship"] = {"diagrams": [{"n": 1, "title": "Chain TKN040", "nodes": nodes, "edges": edges}],
                         "register": [{"ref": e["register"], "relation": "followed by", "from": e["from"],
                                       "to": e["to"], "explanation": "TKN060", "sources": []} for e in edges]}
    return d


BUILDERS = {
    "chronology": chronology_data,
    "matrix": matrix_data,
    "relationship": relationship_data,
    "proof": proof_data,
    "key_events": lambda audience="private": key_events_data(),
    "worksheet": lambda audience="private": worksheet_data(),
}
CASES = [(k, "private") for k in BUILDERS] + [(k, "shareable") for k in ("chronology", "matrix", "relationship",
                                                                          "proof")]


# ---------------------------------------------------------------- helpers


def _pdf_streams(pdf: bytes) -> bytes:
    out = []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", pdf, re.S):
        raw = m.group(1)
        try:
            out.append(zlib.decompress(raw))
        except zlib.error:
            out.append(raw)
    return b"\n".join(out)


def _pdf_pages(pdf: bytes) -> list[str]:
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        return [p.extract_text() or "" for p in doc.pages]


def _pdf_cells(pdf: bytes) -> list[str]:
    """Every table cell of the PDF, its wrapped lines joined again."""
    cells = []
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        for page in doc.pages:
            for table in page.extract_tables():
                for row in table:
                    cells += [re.sub(r"\s+", " ", c or "") for c in row]
    return cells


def _texts(files: dict[str, bytes]) -> dict[str, str]:
    """Everything readable in every output, the ZIP's members included."""
    out: dict[str, str] = {}
    for name, content in files.items():
        if name.endswith(".pdf"):
            out[name] = "\n".join(_pdf_pages(content)) + "\n" + _pdf_streams(content).decode("latin-1")
            out[name + ":raw"] = content.decode("latin-1")
        elif name.endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(content)) as zf:
                for member in zf.namelist():
                    out.update({f"{name}/{k}": v for k, v in _texts({member: zf.read(member)}).items()})
        else:
            out[name] = content.decode("utf-8")
    return out


def _render(data: dict) -> dict[str, bytes]:
    return {name: content for name, _, content in export_render.render(data)}


# ---------------------------------------------------------------- tests


@pytest.mark.parametrize("kind,audience", CASES)
def test_files_per_kind_and_media_types(kind, audience):
    data = BUILDERS[kind](audience)
    out = export_render.render(data)
    names = [n for n, _, _ in out]
    assert names == sorted(names)
    expected = {f"{kind}.pdf", f"{kind}.html", "snapshot.json", "export.zip"}
    if kind == "relationship":
        expected |= {"diagram-1.svg", "diagram-2.svg"}
    if kind == "proof":
        expected |= {"diagram-1.svg", "diagram-2.svg"}
    assert set(names) == expected
    media = {n: m for n, m, _ in out}
    assert media[f"{kind}.pdf"] == "application/pdf"
    assert media["export.zip"] == "application/zip"
    assert json.loads(_render(data)["snapshot.json"]) == data


@pytest.mark.parametrize("kind,audience", CASES)
def test_deterministic_bytes(kind, audience):
    data = BUILDERS[kind](audience)
    first = export_render.render(data)
    # same data, keys inserted in another order
    shuffled = json.loads(json.dumps(data, sort_keys=True))
    second = export_render.render(copy.deepcopy(shuffled))
    assert [(n, m, c) for n, m, c in first] == [(n, m, c) for n, m, c in second]
    with zipfile.ZipFile(io.BytesIO(dict((n, c) for n, _, c in first)["export.zip"])) as zf:
        infos = zf.infolist()
        assert [i.filename for i in infos] == sorted(i.filename for i in infos)
        assert {i.date_time for i in infos} == {(2026, 11, 20, 14, 5, 0)}


@pytest.mark.parametrize("kind,audience", CASES)
def test_full_content_leak_check(kind, audience):
    data = BUILDERS[kind](audience)
    allowed_tokens = set(TOKEN.findall(json.dumps(data, ensure_ascii=False)))
    if audience == "shareable":
        assert PRIVATE_ONLY_MARKER not in json.dumps(data)
    texts = _texts(_render(data))
    for name, text in texts.items():
        assert EXCLUDED_MARKER not in text, f"excluded record leaked into {name}"
        assert "EV-0901" not in text, name
        extra = set(TOKEN.findall(text)) - allowed_tokens
        assert not extra, f"{name} holds text not in the data: {extra}"
    # the visible text of the PDF and HTML still carries the data
    pdf_text = texts[f"{kind}.pdf"]
    assert "TKN010" in pdf_text and "TKN010" in texts[f"{kind}.html"]


def test_shareable_never_writes_private_only_fields_even_if_present():
    for build in (matrix_data, proof_data):
        data = build("private")
        data["audience"] = "shareable"  # a builder bug would leave gaps/prompts in; the renderer still drops them
        texts = _texts(_render(data))
        for name, text in texts.items():
            if name.endswith("snapshot.json"):
                continue  # the JSON is the data itself; the snapshot builder owns stripping it
            assert PRIVATE_ONLY_MARKER not in text, name
            assert "Review prompts" not in text and "Gaps (private)" not in text, name


@pytest.mark.parametrize("kind", ["key_events", "worksheet"])
def test_private_only_kinds_refused_for_shareable(kind):
    data = BUILDERS[kind]()
    data["audience"] = "shareable"
    with pytest.raises(export_render.RenderError):
        export_render.render(data)


ALLOWED_SVG_TAGS = {"svg", "title", "rect", "text", "g", "path", "polygon", "polyline"}


@pytest.mark.parametrize("kind", ["relationship", "proof"])
def test_svg_is_sanitised(kind):
    files = _render(BUILDERS[kind]("shareable"))
    svgs = {n: c for n, c in files.items() if n.endswith(".svg")}
    assert svgs
    for name, content in svgs.items():
        text = content.decode("utf-8")
        root = ET.fromstring(content)  # well-formed despite hostile labels
        tags = {el.tag.split("}")[-1] for el in root.iter()}
        assert tags <= ALLOWED_SVG_TAGS, (name, tags - ALLOWED_SVG_TAGS)
        for el in root.iter():
            for attr in el.attrib:
                assert "href" not in attr.lower() and not attr.lower().startswith("on"), (name, attr)
        markup = re.sub(r">[^<]*<", "><", text).lower()  # escaped label text may mention anything
        for bad in ("<script", "<foreignobject", "<!--", "<metadata", "javascript:", "href", "<image", "<use"):
            assert bad not in markup, (name, bad)
        low = text.lower()
        for bad in ("<script", "<foreignobject", "<!--", "<metadata", "<image", "<use"):
            assert bad not in low, (name, bad)
        assert re.findall(r"https?://[^\s\"']+", markup) == ["http://www.w3.org/2000/svg"]
        assert STAMP_SHAREABLE in text
    if kind == "relationship":
        d1 = svgs["diagram-1.svg"].decode("utf-8")
        assert "&lt;script&gt;" in d1 and "R12" in d1 and "N10 · Authority" in d1


@pytest.mark.parametrize("kind,audience", CASES)
def test_html_is_standalone_and_escaped(kind, audience):
    data = BUILDERS[kind](audience)
    html_text = _render(data)[f"{kind}.html"].decode("utf-8")
    low = re.sub(r">[^<]*<", "><", html_text).lower()  # markup only: escaped label text may mention anything
    for bad in ("<script", "<link", "@import", "url(", "src=", "href=", "<iframe", "<object", "<embed",
                "<!--", "javascript:", "<foreignobject"):
        assert bad not in low, bad
    assert not re.search(r"https?://", low)
    assert (STAMP_SHAREABLE if audience == "shareable" else STAMP_PRIVATE) in html_text
    if kind == "chronology":
        assert "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;" in html_text


@pytest.mark.parametrize("kind,audience", CASES)
def test_pdf_metadata_clean_and_stamped_on_every_page(kind, audience):
    pdf = _render(BUILDERS[kind](audience))[f"{kind}.pdf"]
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        meta = doc.metadata
        pages = [p.extract_text() or "" for p in doc.pages]
        annots = [p.annots for p in doc.pages]
    assert set(meta) <= {"Creator", "Producer", "CreationDate"}
    assert meta["Creator"] == meta["Producer"] == "Case Organizer"
    assert meta["CreationDate"].startswith("D:20261120140500")
    for bad in (b"/JavaScript", b"/Annots", b"/OCProperties", b"/EmbeddedFile", b"/Metadata", b"/URI",
                b"/Author", b"/Subject", b"/Keywords", b"/Title", b"fpdf", b"PyFPDF"):
        assert bad not in pdf, bad
    assert all(not a for a in annots)
    stamp = STAMP_SHAREABLE if audience == "shareable" else STAMP_PRIVATE
    total = len(pages)
    for k, text in enumerate(pages, start=1):
        assert stamp in text, f"page {k} lacks the stamp"
        assert f"Page {k} of {total}" in text


@pytest.mark.parametrize("kind", ["chronology", "relationship"])
def test_source_index_paper_locations(kind):
    data = BUILDERS[kind]("private")
    files = _render(data)
    for name in (f"{kind}.pdf", f"{kind}.html"):
        if name.endswith(".pdf"):
            text = " | ".join(_pdf_cells(files[name])) + " " + "\n".join(_pdf_pages(files[name]))
        else:
            text = _texts({name: files[name]})[name]
        flat = re.sub(r"\s+", " ", text)
        assert "Source index" in flat
        assert "Trial binder, edition 1 · vol 2 · tab 7 · leaf 143" in flat, name
        assert "No binder placement in this edition" in flat, name
        assert "EV-0042" in flat and "P-12" in flat and "v1 · p. 5" in flat
        assert "pp. 2–4" in flat
        assert "Harbour Works Ltd v. City TKN014" in flat and "paras. 14–16" in flat
    no_edition = copy.deepcopy(data)
    no_edition["binder_edition"] = None
    for s in no_edition["sources"]:
        s["paper"], s["paper_missing"] = [], True
    html_text = _render(no_edition)[f"{kind}.html"].decode("utf-8")
    assert "No binder edition chosen for this export" in html_text
    assert "leaf 143" not in html_text


def test_source_index_prints_chat_locations_with_the_same_quote():
    data = chronology_data()
    chat = dict(data["sources"][0], title="Synthetic chat", page_start=None, page_end=None, paper=[],
                paper_missing=True, quote="Meet at noon?")
    data["sources"] = [
        dict(chat, ref="S1", locator_label="messages 1–2"),
        dict(chat, ref="S2", locator_label="messages 4–5"),
        dict(chat, ref="S3"),  # An older snapshot source with no location.
    ]
    files = _render(data)
    expected = ["v1 · messages 1–2", "v1 · messages 4–5"]
    html = files["chronology.html"].decode().split("<h2>Source index</h2>", 1)[1]
    assert all(f"{location}</td>" in html for location in expected)
    assert html.index(expected[0]) < html.index(expected[1])
    assert "Synthetic chat<br>v1</td>" in html
    cells = _pdf_cells(files["chronology.pdf"])
    assert all(any(cell.endswith(location) for cell in cells) for location in expected)
    assert cells.count("Meet at noon?") == 3


@pytest.mark.parametrize("kind", ["matrix", "relationship", "proof"])
def test_landscape_for_diagrams_and_matrices(kind):
    pdf = _render(BUILDERS[kind]("private"))[f"{kind}.pdf"]
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        assert all(p.width > p.height for p in doc.pages)
    chron = _render(chronology_data())["chronology.pdf"]
    with pdfplumber.open(io.BytesIO(chron)) as doc:
        assert all(p.width < p.height for p in doc.pages)
        assert len(doc.pages) >= 2
        # repeated table headings on the continuation page
        assert "What happened" in (doc.pages[1].extract_text() or "")


def test_export_zip_verifies_offline(tmp_path):
    data = relationship_data("shareable")
    files = _render(data)
    with zipfile.ZipFile(io.BytesIO(files["export.zip"])) as zf:
        names = zf.namelist()
        zf.extractall(tmp_path)
    assert set(names) == {"diagram-1.svg", "diagram-2.svg", "relationship.pdf", "relationship.html",
                          "snapshot.json", "manifest.json", "verify_pack.py"}
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert manifest["files"]["relationship.pdf"]["sha256"] == hashlib.sha256(files["relationship.pdf"]).hexdigest()
    ok = subprocess.run([sys.executable, str(tmp_path / "verify_pack.py")], capture_output=True, text=True)
    assert ok.returncode == 0, ok.stderr
    (tmp_path / "diagram-1.svg").write_text("tampered")
    bad = subprocess.run([sys.executable, str(tmp_path / "verify_pack.py")], capture_output=True, text=True)
    assert bad.returncode == 1


def test_formats_limit_loose_files_but_zip_keeps_all():
    out = export_render.render(relationship_data(), formats=["pdf", "zip"])
    assert [n for n, _, _ in out] == ["export.zip", "relationship.pdf"]
    with zipfile.ZipFile(io.BytesIO(out[0][2])) as zf:
        assert "diagram-1.svg" in zf.namelist() and "snapshot.json" in zf.namelist()


# ---------------------------------------------------------------- layout


def _boxes_overlap(a, b, pad=0.0):
    return not (a[0] + a[2] + pad <= b[0] or b[0] + b[2] + pad <= a[0]
                or a[1] + a[3] + pad <= b[1] or b[1] + b[3] + pad <= a[1])


@pytest.mark.parametrize("build,attr", [(relationship_data, "diagrams"), (proof_data, "steps")])
def test_layout_has_no_overlaps_and_edges_avoid_boxes(build, attr):
    data = build()
    if attr == "diagrams":
        layouts = [export_svg.relationship_layout(d) for d in data["relationship"]["diagrams"]]
    else:
        layouts = [export_svg.proof_step_layout(s) for s in data["proof"]["steps"]]
    for lay in layouts:
        boxes = [(n.x, n.y, n.w, n.h) for n in lay.nodes]
        labels = [e.label_box for e in lay.edges if e.label_box]
        for i, a in enumerate(boxes + labels):
            for b in (boxes + labels)[i + 1:]:
                assert not _boxes_overlap(a, b), (a, b)
        for n in lay.nodes:
            assert n.x >= 0 and n.y >= 0 and n.x + n.w <= lay.width and n.y + n.h <= lay.height
            assert len(n.lines) <= export_svg.MAX_LABEL_LINES
        # curves never pass through a box other than their own ends
        for e in lay.edges:
            ends = {e.segments[0][0], e.segments[-1][3]}
            for seg in e.segments:
                for k in range(1, 20):
                    x, y = export_svg.bezier_point(seg, k / 20)
                    for n in lay.nodes:
                        inside = n.x + 2 < x < n.x + n.w - 2 and n.y + 2 < y < n.y + n.h - 2
                        assert not inside or any(abs(px - x) < 1 for px, _ in ends), (e.id, n.id)


def test_layout_breaks_cycles_and_keeps_arrow_direction():
    lay = export_svg.layout(
        [{"id": "A", "label": "a"}, {"id": "B", "label": "b"}, {"id": "C", "label": "c"}],
        [{"id": "1", "from": "A", "to": "B"}, {"id": "2", "from": "B", "to": "C"},
         {"id": "3", "from": "C", "to": "A", "label_lines": ["R3"]}],
    )
    by_id = {n.id: n for n in lay.nodes}
    assert by_id["A"].x < by_id["B"].x < by_id["C"].x
    back = next(e for e in lay.edges if e.id == "3")
    assert back.arrow_dir == -1  # drawn right-to-left, arrow at A
    assert abs(back.arrow_tip[0] - (by_id["A"].x + by_id["A"].w)) < 0.01


# ---------------------------------------------------------------- printed size of diagram text (9 pt minimum)

_TOKEN = re.compile(rb"\((?:\\.|[^\\()])*\)|<[0-9A-Fa-f\s]*>|/[^\s/\[\]()<>]+|[-+]?(?:\d+\.?\d*|\.\d+)|[A-Za-z'\"*]+|\[|\]")


def _page_streams(pdf: bytes) -> list[bytes]:
    from pdfminer.pdftypes import resolve1

    out = []
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        for page in doc.pages:
            contents = resolve1(page.page_obj.attrs.get("Contents"))
            items = contents if isinstance(contents, list) else [contents]
            out.append(b"\n".join(resolve1(c).get_data() for c in items))
    return out


def _text_runs(stream: bytes) -> list[tuple[float, float]]:
    """(effective font size in pt, baseline y in pt) for every text-showing operator: the size set by Tf times
    the scale of the text matrix and of the current transformation matrix (cm), with q/Q restoring both."""
    ctm = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    size = 0.0
    stack: list[tuple[tuple, float]] = []
    tm = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    operands: list[bytes] = []
    runs = []

    def mul(m, n):
        a, b, c, d, e, f = m
        A, B, C, D, E, F = n
        return (a * A + b * C, a * B + b * D, c * A + d * C, c * B + d * D, e * A + f * C + E, e * B + f * D + F)

    for tok in _TOKEN.findall(stream):
        if tok[:1] in b"(<[]/" or re.fullmatch(rb"[-+]?[\d.]+", tok):
            operands.append(tok)
            continue
        op = tok.decode("latin-1")
        nums = [float(x) for x in operands if re.fullmatch(rb"[-+]?[\d.]+", x)]
        if op == "q":
            stack.append((ctm, size))
        elif op == "Q":
            ctm, size = stack.pop()
        elif op == "cm":
            ctm = mul(tuple(nums[-6:]), ctm)
        elif op == "BT":
            tm = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
        elif op == "Tf":
            size = nums[-1]
        elif op == "Td":
            tm = mul((1.0, 0.0, 0.0, 1.0, nums[-2], nums[-1]), tm)
        elif op == "Tm":
            tm = tuple(nums[-6:])
        elif op in ("Tj", "TJ", "'", '"'):
            m = mul(tm, ctm)
            scale = abs(m[0] * m[3] - m[1] * m[2]) ** 0.5
            runs.append((size * scale, m[5]))
        operands = []
    return runs


def _diagram_text_sizes(pdf: bytes, page_numbers: list[int]) -> list[float]:
    """Sizes of every text on those pages (1-based) except the stamp line on top and the footer."""
    streams = _page_streams(pdf)
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        heights = [float(p.height) for p in doc.pages]
    sizes = []
    for k in page_numbers:
        h = heights[k - 1]
        sizes += [size for size, y in _text_runs(streams[k - 1]) if 40 < y < h - 40]
    return sizes


def _diagram_pages(pdf: bytes, n: int) -> dict[int, tuple[int, int]]:
    """{page number: (part k, of m)} for the parts of diagram ``n``."""
    out = {}
    for k, text in enumerate(_pdf_pages(pdf), start=1):
        m = re.search(rf"Diagram {n}, part (\d+) of (\d+)", text)
        if m:
            out[k] = (int(m.group(1)), int(m.group(2)))
    return out


def test_deep_diagram_prints_in_parts_never_below_9pt():
    data = deep_relationship_data()
    pdf = _render(data)["relationship.pdf"]
    pages = _pdf_pages(pdf)
    for n, columns in ((1, 14), (2, 2)):
        parts = _diagram_pages(pdf, n)
        assert len(parts) >= 3, parts
        m = next(iter(parts.values()))[1]
        assert sorted(parts.values()) == [(k, m) for k in range(1, m + 1)]  # each part once, in order
        assert list(parts) == sorted(parts) and list(parts) == list(range(min(parts), min(parts) + m))
        sizes = _diagram_text_sizes(pdf, list(parts))
        assert sizes and min(sizes) >= 9.0, min(sizes)
        # pdfplumber agrees on the printed size of every character on those pages (stamp and footer aside)
        with pdfplumber.open(io.BytesIO(pdf)) as doc:
            for p in parts:
                page = doc.pages[p - 1]
                chars = [c for c in page.chars if 40 < c["top"] and c["bottom"] < page.height - 40]
                assert chars and min(c["size"] for c in chars) >= 9.0 - 1e-6
        for p in parts:
            assert f"of {columns}" in pages[p - 1]
    flat = re.sub(r"\s+", " ", "\n".join(pages))
    assert "section 1 of" in flat  # the 24-event column is printed top to bottom in sections
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        assert all(abs(p.width - 841.89) < 0.1 and abs(p.height - 595.28) < 0.1 for p in doc.pages)  # A4 landscape


def test_deep_diagram_pages_keep_stamp_page_numbers_and_clean_metadata():
    pdf = _render(deep_relationship_data("shareable"))["relationship.pdf"]
    pages = _pdf_pages(pdf)
    for k, text in enumerate(pages, start=1):
        assert STAMP_SHAREABLE in text and f"Page {k} of {len(pages)}" in text
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        assert set(doc.metadata) <= {"Creator", "Producer", "CreationDate"}
    for bad in (b"/Metadata", b"/Title", b"/Author", b"/Annots", b"/JavaScript", b"fpdf", b"PyFPDF"):
        assert bad not in pdf, bad


def _scene_parts(lay, max_w=273 / export_render.S_MAX, max_h=120 / export_render.S_MAX):
    scenes = export_svg.plan_parts(lay, max_w, max_h)
    assert scenes, "every item fits a page"
    part_of = {n.id: k for k, sc in enumerate(scenes, start=1) for n in sc.nodes}
    return scenes, part_of


@pytest.mark.parametrize("which", [0, 1])
def test_parts_cover_every_node_once_and_stubs_name_the_far_node_and_its_part(which):
    lay = export_svg.relationship_layout(deep_relationship_data()["relationship"]["diagrams"][which])
    scenes, part_of = _scene_parts(lay)
    assert sorted(part_of) == sorted(n.id for n in lay.nodes)
    assert sum(len(sc.nodes) for sc in scenes) == len(lay.nodes)
    stub_re = re.compile(r"(?:→|from) ((?:N\d+, )+)part (\d+)")
    for k, sc in enumerate(scenes, start=1):
        ids = {n.id for n in sc.nodes}
        a, b = sc.layers
        assert all(a <= n.layer <= b for n in sc.nodes)  # whole columns (or a section of one column)
        assert sc.width <= 273 / export_render.S_MAX + 1e-6 and sc.height <= 120 / export_render.S_MAX + 1e-6
        named: set[str] = set()
        for st in sc.stubs:
            head = " ".join(st.lines[:st.bold_lines])
            found = stub_re.findall(head)
            assert found, head
            for fars, part in found:
                for far in fars.rstrip(", ").split(", "):
                    assert far not in ids and part_of[far] == int(part), (k, far, part)
                    named.add(far)
            assert st.lines[0].startswith("→ ") == (st.arrow is not None)  # leaving links point at their stub
        # every link with exactly one end here ends in a stub naming the other end
        cross = {(e.dst if e.src in ids else e.src) for e in lay.edges if (e.src in ids) != (e.dst in ids)}
        assert cross == named
        # nothing drawn on a part overlaps: boxes, link labels and stubs
        boxes = [(n.x, n.y, n.w, n.h) for n in sc.nodes] + [b for b, _ in sc.labels] + [s.box for s in sc.stubs]
        for i, p in enumerate(boxes):
            for q in boxes[i + 1:]:
                assert not _boxes_overlap(p, q), (k, p, q)
        x0, y0, x1, y1 = sc.bbox
        for x, y, w, h in boxes:
            assert x0 <= x and x + w <= x1 and y0 <= y and y + h <= y1
        for st in sc.stubs:  # stubs sit beside the part's columns, outside them
            if st.side == 1:
                assert st.box[0] >= export_svg.column_x(b) + export_svg.NODE_W
            else:
                assert st.box[0] + st.box[2] <= export_svg.column_x(a)


def test_band_stub_text_in_the_pdf():
    data = deep_relationship_data()
    pdf = _render(data)["relationship.pdf"]
    pages = [re.sub(r"\s+", " ", t) for t in _pdf_pages(pdf)]
    parts = _diagram_pages(pdf, 1)
    by_part = {k: p for p, (k, _m) in parts.items()}
    lay = export_svg.relationship_layout(data["relationship"]["diagrams"][0])
    # The long edge N2 -> N11 leaves N2's part in a stub naming N11 and its part, and arrives on N11's part from
    # a stub naming N2 and its part; both stubs carry the register reference R24.
    home = {k: next(p for p, (kk, _m) in parts.items() if kk == k) for k in by_part}
    part_of_text = {}
    for p, (k, _m) in parts.items():
        for nid in re.findall(r"\b(N\d+) · ", pages[p - 1]):
            part_of_text[nid] = k
    assert {n.id for n in lay.nodes} == set(part_of_text)
    n2, n11 = part_of_text["N2"], part_of_text["N11"]
    assert n2 != n11
    assert re.search(rf"→ (N\d+, )*N11, part {n11}\b", pages[home[n2] - 1])
    assert re.search(rf"from (N\d+, )*N2, part {n2}\b", pages[home[n11] - 1])
    assert "R24" in pages[home[n2] - 1] and "R24" in pages[home[n11] - 1]


def test_deep_export_is_byte_identical():
    data = deep_relationship_data()
    first = export_render.render(data)
    second = export_render.render(copy.deepcopy(json.loads(json.dumps(data, sort_keys=True))))
    assert [(n, c) for n, _, c in first] == [(n, c) for n, _, c in second]
    files = dict((n, c) for n, _, c in first)
    assert hashlib.sha256(files["export.zip"]).hexdigest() == hashlib.sha256(
        dict((n, c) for n, _, c in export_render.render(data))["export.zip"]).hexdigest()


def test_full_diagram_kept_in_svg_and_html():
    data = deep_relationship_data()
    files = _render(data)
    svg = files["diagram-1.svg"].decode("utf-8")
    html_text = files["relationship.html"].decode("utf-8")
    lay = export_svg.relationship_layout(data["relationship"]["diagrams"][0])
    root = ET.fromstring(files["diagram-1.svg"])
    assert float(root.get("width")) >= lay.width  # full size, not scaled down
    for n in lay.nodes:
        assert f"{n.id} · " in svg and f"{n.id} · " in html_text
    assert "part 1 of" not in svg and "part 1 of" not in html_text


def test_wide_diagram_uses_one_a3_page_then_a4():
    data = chain_relationship_data(4)  # too wide for A4 at 9 pt, fits A3
    pdf = _render(data)["relationship.pdf"]
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        sizes = [(round(float(p.width)), round(float(p.height))) for p in doc.pages]
        texts = [p.extract_text() or "" for p in doc.pages]
    a3 = [k for k, wh in enumerate(sizes, start=1) if wh == (1191, 842)]
    assert len(a3) == 1 and "Chain TKN040" in texts[a3[0] - 1]
    assert all(wh == (842, 595) for k, wh in enumerate(sizes, start=1) if k not in a3)
    assert "Nodes in this diagram" in texts[a3[0]]  # the tables continue on A4
    assert not _diagram_pages(pdf, 1)
    assert min(_diagram_text_sizes(pdf, a3)) >= 9.0
    for k, text in enumerate(texts, start=1):
        assert STAMP_PRIVATE in text and f"Page {k} of {len(texts)}" in text


def test_small_diagram_stays_on_one_a4_page_at_9pt():
    pdf = _render(chain_relationship_data(3))["relationship.pdf"]
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        assert all(round(float(p.width)) == 842 for p in doc.pages)
        page = doc.pages[1]
        text = page.extract_text() or ""
    assert "Chain TKN040" in text and "Nodes in this diagram" in text and not _diagram_pages(pdf, 1)
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        page = doc.pages[1]
        table_top = min(w["top"] for w in page.extract_words() if w["text"] == "Nodes")
        height = float(page.height)
    # the diagram's text (above the node table, whose 8.2 pt cells are not diagram text)
    runs = [size for size, y in _text_runs(_page_streams(pdf)[1]) if height - table_top < y < height - 40]
    assert len(runs) > 6 and min(runs) >= 9.0


def test_formats_for_kind():
    assert export_render.formats_for("chronology") == ("pdf", "html", "json", "zip")
    assert export_render.formats_for("relationship") == ("pdf", "html", "svg", "json", "zip")
    assert export_render.formats_for("proof") == ("pdf", "html", "svg", "json", "zip")


def test_self_loop_label_is_placed_and_drawn():
    d = _base("relationship")
    nodes = [
        {"id": "N1", "kind": "event", "label": "Earlier event TKN040"},
        {"id": "N2", "kind": "event", "label": "Repeated notice TKN041"},
    ]
    edges = [
        {"id": "E1", "from": "N1", "to": "N2", "label": "followed by", "register": "R1"},
        {"id": "E2", "from": "N2", "to": "N2", "label": "repeats weekly", "register": "R2"},
        {"id": "E3", "from": "N2", "to": "N2", "label": "re-confirmed", "register": "R3"},
    ]
    d["relationship"] = {
        "diagrams": [{"n": 1, "title": "Self-loop diagram TKN042", "nodes": nodes, "edges": edges}],
        "register": [{"ref": e["register"], "relation": e["label"], "from": e["from"], "to": e["to"],
                      "explanation": "TKN060", "sources": []} for e in edges],
    }
    lay = export_svg.relationship_layout(d["relationship"]["diagrams"][0])
    loops = [e for e in lay.edges if e.src == e.dst]
    assert len(loops) == 2
    for lp in loops:
        assert lp.label_box is not None and lp.arrow_dir == 0
        x, y, w, h = lp.label_box
        assert x >= 0 and y >= 0 and x + w <= lay.width and y + h <= lay.height
    boxes = [(n.x, n.y, n.w, n.h) for n in lay.nodes] + [e.label_box for e in lay.edges if e.label_box]
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            assert not _boxes_overlap(a, b), (a, b)
    files = _render(d)
    svg_text = files["diagram-1.svg"].decode("utf-8")
    assert "repeats weekly" in svg_text and "re-confirmed" in svg_text and "R2" in svg_text and "R3" in svg_text
    pdf_text = "\n".join(_pdf_pages(files["relationship.pdf"]))
    assert "repeats weekly" in pdf_text and "re-confirmed" in pdf_text
    assert export_render.render(d) == export_render.render(copy.deepcopy(d))


def test_many_incoming_links_spread_arrowheads():
    d = _base("relationship")
    nodes = [{"id": "N0", "kind": "incident", "label": "Central incident TKN040"}] + [
        {"id": f"N{k}", "kind": "event", "label": f"Feeder event {k} TKN041"} for k in range(1, 13)
    ]
    edges = [
        {"id": f"E{k}", "from": f"N{k}", "to": "N0", "label": "part of", "register": f"R{k}"}
        for k in range(1, 13)
    ]
    d["relationship"] = {
        "diagrams": [{"n": 1, "title": "Fan-in diagram TKN042", "nodes": nodes, "edges": edges}],
        "register": [{"ref": e["register"], "relation": e["label"], "from": e["from"], "to": e["to"],
                      "explanation": "TKN060", "sources": []} for e in edges],
    }
    lay = export_svg.relationship_layout(d["relationship"]["diagrams"][0])
    target = next(n for n in lay.nodes if n.id == "N0")
    tips_y = sorted(e.arrow_tip[1] for e in lay.edges if e.dst == "N0")
    assert len(tips_y) == 12
    assert all(target.y + export_svg.PORT_PAD - 1e-6 <= y <= target.y + target.h - export_svg.PORT_PAD + 1e-6
               for y in tips_y)
    gaps = [b - a for a, b in zip(tips_y, tips_y[1:])]
    assert min(gaps) >= export_svg.ARROW, gaps
    files = _render(d)
    assert min(_diagram_text_sizes(files["relationship.pdf"], [2])) >= 9.0
    assert export_render.render(d) == export_render.render(copy.deepcopy(d))

