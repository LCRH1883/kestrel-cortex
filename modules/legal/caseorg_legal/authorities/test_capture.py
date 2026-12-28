"""The "Send to Case Organizer" browser button: offline helpers (table-driven) and the two endpoints."""

import ast
from pathlib import Path

import pytest

from caseorg_legal.arguments.legal_fixtures import world  # noqa: F401 - pytest fixture
from caseorg_legal.arguments.models import Argument

from . import capture
from .capture import paragraph, quote, source_url, style_of_cause
from .models import Authority, AuthorityNote, AuthorityPinpoint, PinpointUse

ONCA_URL = "https://www.canlii.org/en/on/onca/doc/2020/2020onca9123/2020onca9123.html"


# ------------------------------------------------------------------ helpers


@pytest.mark.parametrize("title, expect", [
    ("Bhasin v. Hrynew, 2014 SCC 71 (CanLII), [2014] 3 SCR 494 | CanLII", "Bhasin v. Hrynew"),
    ("R. v. Jordan - 2016 SCC 27 - CanLII", "R. v. Jordan"),
    ("R. v. Jordan, 2016 SCC 27 (CanLII), [2016] 1 SCR 631, <https://canlii.ca/t/gsds3>", "R. v. Jordan"),
    ("Doe v. Roe, 2010 CanLII 12345 (ON SC) | CanLII", "Doe v. Roe"),
    ("Hryniak v. Mauldin, [2014] 1 SCR 87", "Hryniak v. Mauldin"),
    ("2020 ONCA 9123 (CanLII) Smith v. Jones", "Smith v. Jones"),
    ("Bhasin v. Hrynew - SCC Cases", "Bhasin v. Hrynew"),
    ("Supreme Court of Canada - Decisions - Bhasin v. Hrynew", "Bhasin v. Hrynew"),
    ("Smith c. Jones – Jugements de la Cour d'appel", "Smith c. Jones"),
    ("Reference re Securities Act - SCC Cases (Lexum)", "Reference re Securities Act"),
    ("Smith v. Jones", "Smith v. Jones"),
    ("  Smith\n v.\tJones  ", "Smith v. Jones"),
    ("CanLII", "CanLII"),
    ("Search | CanLII", ""),
    ("", ""),
    ("   ", ""),
    ("\x00\x01‮", ""),
    ("x" * 5000, "x" * 300),
])
def test_style_of_cause(title, expect):
    assert style_of_cause(title) == expect


@pytest.mark.parametrize("selection, expect", [
    ("[12] The duty of honest performance applies to every contract.", {"start": "12", "end": ""}),
    ("  [ 12 ]  The duty …", {"start": "12", "end": ""}),
    ("12. The duty of honest performance applies.", {"start": "12", "end": ""}),
    ("para 12 The duty", {"start": "12", "end": ""}),
    ("Para. 12: The duty", {"start": "12", "end": ""}),
    ("paragraph 7 — text", {"start": "7", "end": ""}),
    ("paras 12-14 text", {"start": "12", "end": "14"}),
    ("¶ 33 text", {"start": "33", "end": ""}),
    ("[12] First.\n\n[13] Second.\n[14] Third.", {"start": "12", "end": "14"}),
    ("[12] First … see [2014] 3 SCR 494 and [3] in a footnote.", {"start": "12", "end": ""}),
    ("[12] First.\n[11] out of order", {"start": "12", "end": ""}),
    ("The duty of honest performance applies. [12] Next", None),
    ("In 2014. the court said", None),
    ("12.5 per cent", None),
    ("[0] nothing", None),
    ("", None),
    ("x" * 5000, None),
])
def test_paragraph(selection, expect):
    assert paragraph(selection) == expect


def test_quote_normalising_and_limit():
    assert quote("[12]  The duty\n\n  of honest\tperformance.") == ("[12] The duty of honest performance.", False)
    assert quote("") == ("", False)
    assert quote("a\x00b") == ("ab", False)
    exact = "y" * 1000
    assert quote(exact) == (exact, False)
    text, cut = quote(("word " * 400).strip())
    assert cut is True and len(text) <= 1000 and text.endswith("…") and "  " not in text
    text, cut = quote("z" * 4000)
    assert cut is True and len(text) == 1000


@pytest.mark.parametrize("url, expect", [
    (ONCA_URL, ONCA_URL),
    ("http://www.scc-csc.ca/case-dossier/info/sum-som-eng.aspx?cas=1",
     "http://www.scc-csc.ca/case-dossier/info/sum-som-eng.aspx?cas=1"),
    ("  https://example.org/judgment  ", "https://example.org/judgment"),
    ("javascript:alert(1)", ""),
    ("JAVASCRIPT:alert(document.cookie)", ""),
    ("data:text/html,<script>alert(1)</script>", ""),
    ("file:///etc/passwd", ""),
    ("https://user:pw@example.org/", ""),
    ("https://example.org/a b", ""),
    ("https://", ""),
    ("www.canlii.org/en/", ""),
    ("https://example.org/" + "a" * 500, ""),
    ("", ""),
])
def test_source_url(url, expect):
    assert source_url(url) == expect


def test_read_capture_prefers_canlii_address_then_title():
    out = capture.read_capture(ONCA_URL, "Doe v. Roe, 2020 ONCA 9123 (CanLII) | CanLII", "[4] Text")
    assert out["reference"]["kind"] == "canlii_url"
    assert out["reference"]["fields"]["neutral_citation"] == "2020 ONCA 9123"
    assert out["style_of_cause"] == "Doe v. Roe" and out["source_url"] == ONCA_URL
    out = capture.read_capture("https://www.ontariocourts.ca/decisions/2020/2020ONCA9123.htm",
                               "Doe v. Roe, 2020 ONCA 9123", "")
    assert out["reference"]["kind"] == "neutral_citation"
    assert out["reference"]["fields"]["canlii_case_id"] == "2020onca9123"
    assert out["paragraph"] is None and out["quote"] == "" and out["quote_truncated"] is False


def test_capture_module_has_no_network_imports():
    tree = ast.parse(Path(capture.__file__).read_text())
    modules = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            modules.add(node.module or "")
    assert modules <= {"__future__", "re", "urllib.parse", ""}, modules


# ------------------------------------------------------------------ endpoints

PREVIEW = "/api/proceedings/C1/authorities/capture-preview"
CAPTURE = "/api/proceedings/C1/authorities/capture"
NEW = {"style_of_cause": "Doe v. Roe (synthetic)", "neutral_citation": "2020 ONCA 9123", "source": "canlii",
       "canlii_db": "onca", "canlii_case_id": "2020onca9123", "year": 2020, "url": ONCA_URL, "language": "en"}


def _counts():
    return (Authority.objects.count(), AuthorityPinpoint.objects.count(), AuthorityNote.objects.count(),
            PinpointUse.objects.count())


def test_preview_new_and_existing(world):
    client = world["client"]
    resp = client.post(PREVIEW, {"url": ONCA_URL, "title": "Doe v. Roe, 2020 ONCA 9123 (CanLII) | CanLII",
                                 "selection": "[14] Silence does not decide.\n[15] Pending means pending."},
                       format="json")
    assert resp.status_code == 200, resp.content
    out = resp.json()
    assert set(out) == {"reference", "style_of_cause", "source_url", "paragraph", "quote", "quote_truncated",
                        "existing"}
    assert out["style_of_cause"] == "Doe v. Roe" and out["source_url"] == ONCA_URL
    assert out["paragraph"] == {"start": "14", "end": "15"} and out["existing"] is None
    assert out["quote"] == "[14] Silence does not decide. [15] Pending means pending."

    juman = Authority.objects.get(neutral_citation="2008 SCC 8")
    out = client.post(PREVIEW, {"url": "https://www.canlii.org/en/ca/scc/doc/2008/2008scc8/2008scc8.html",
                                "title": "Juman v. Doucette, 2008 SCC 8 (CanLII) | CanLII", "selection": ""},
                      format="json").json()
    assert out["existing"]["id"] == juman.id and "canlii_url" in out["existing"]
    # Not a CanLII page: the citation is read from the title instead.
    out = client.post(PREVIEW, {"url": "https://decisions.scc-csc.ca/x", "title": "Juman v. Doucette - 2008 SCC 8",
                                "selection": ""}, format="json").json()
    assert out["existing"]["id"] == juman.id and out["reference"]["kind"] == "neutral_citation"


def test_preview_refuses_bad_input_and_hides_unsafe_url(world):
    client = world["client"]
    out = client.post(PREVIEW, {"url": "javascript:alert(1)", "title": "x", "selection": "y"}, format="json").json()
    assert out["source_url"] == "" and out["reference"]["kind"] == "unknown"
    out = client.post(PREVIEW, {}, format="json").json()
    assert out["paragraph"] is None and out["existing"] is None
    for body in ({"selection": "s" * 4001}, {"title": "t" * 301}, {"url": "u" * 2001}, {"title": "a\x00b"}):
        assert client.post(PREVIEW, body, format="json").status_code == 400
    assert client.post("/api/proceedings/NOPE/authorities/capture-preview", {}, format="json").status_code == 404


def test_capture_creates_everything_and_attaches(world):
    client = world["client"]
    arg = Argument.objects.filter(proceeding=world["C1"]).first()
    resp = client.post(CAPTURE, {
        "authority": NEW,
        "pinpoint": {"kind": "para", "start": "14", "end": "15", "proposition": "Pending means pending.",
                     "quote": "[14] Silence does not decide."},
        "case_note": "Use against the delay point",
        "attach": {"argument_id": arg.id, "role": "adverse"},
    }, format="json")
    assert resp.status_code == 201, resp.content
    out = resp.json()
    detail = out["authority"]
    assert detail["neutral_citation"] == "2020 ONCA 9123"
    assert detail["case_notes"][0]["body"] == "Use against the delay point"
    pin = detail["pinpoints"][0]
    assert pin["id"] == out["pinpoint_id"] and pin["label"] == "paras. 14–15"
    assert pin["uses"][0]["id"] == out["use_id"] and pin["uses"][0]["argument"]["id"] == arg.id
    assert pin["uses"][0]["role"] == "adverse"
    # The case note belongs to C1 only.
    assert AuthorityNote.objects.get().proceeding == world["C1"]


def test_capture_onto_existing_authority(world):
    client = world["client"]
    juman = Authority.objects.get(neutral_citation="2008 SCC 8")
    before = juman.pinpoints.count()
    resp = client.post(CAPTURE, {"authority_id": juman.id, "authority": {"style_of_cause": "ignored"},
                                 "pinpoint": {"start": "30", "proposition": "Undertaking is implied."},
                                 "attach": {"claim": "A12"}}, format="json")
    assert resp.status_code == 201, resp.content
    out = resp.json()
    assert out["authority"]["id"] == juman.id and out["use_id"] is not None
    assert juman.pinpoints.count() == before + 1
    assert Authority.objects.get(id=juman.id).style_of_cause != "ignored"
    # Without a pinpoint: just a case note, no pinpoint and no use.
    resp = client.post(CAPTURE, {"authority_id": juman.id, "case_note": "Read again"}, format="json")
    assert resp.status_code == 201 and resp.json()["pinpoint_id"] is None and resp.json()["use_id"] is None
    assert client.post(CAPTURE, {"authority_id": 999999}, format="json").status_code == 404


def test_capture_is_atomic(world):
    client = world["client"]
    c2_claim = world["C2"].claims.first()
    other = Argument.objects.create(proceeding=world["C2"], claim=c2_claim, side="ours", title="C2 argument",
                                    author=world["user"])
    before = _counts()
    resp = client.post(CAPTURE, {"authority": NEW, "pinpoint": {"start": "1", "proposition": "p"},
                                 "case_note": "n", "attach": {"argument_id": other.id}}, format="json")
    assert resp.status_code == 404
    assert client.post(CAPTURE, {"authority": NEW, "pinpoint": {"start": "1", "proposition": "p"},
                                 "case_note": "n", "attach": {"claim": "NOPE"}}, format="json").status_code == 404
    # A refusal raised while saving (argument about a different allegation) also rolls everything back.
    arg = Argument.objects.create(proceeding=world["C1"], claim=world["C1"].claims.exclude(local_id="A12").first(),
                                  side="ours", title="Other allegation", author=world["user"])
    assert client.post(CAPTURE, {"authority": NEW, "pinpoint": {"start": "1", "proposition": "p"},
                                 "case_note": "n", "attach": {"argument_id": arg.id, "claim": "A12"}},
                       format="json").status_code == 400
    # Pinning without a pinpoint is refused before anything is saved.
    assert client.post(CAPTURE, {"authority": NEW, "case_note": "n", "attach": {"claim": "A12"}},
                       format="json").status_code == 400
    assert _counts() == before


def test_capture_duplicate_is_409_and_validation(world):
    client = world["client"]
    juman = Authority.objects.get(neutral_citation="2008 SCC 8")
    before = _counts()
    resp = client.post(CAPTURE, {"authority": {"style_of_cause": "Juman again", "neutral_citation": "2008 scc 8"},
                                 "pinpoint": {"start": "1", "proposition": "p"}, "case_note": "n"}, format="json")
    assert resp.status_code == 409 and resp.json()["existing_id"] == juman.id and resp.json()["detail"]
    assert _counts() == before
    assert client.post(CAPTURE, {}, format="json").status_code == 400
    assert client.post(CAPTURE, {"authority": NEW, "pinpoint": {"start": "1"}}, format="json").status_code == 400
    assert client.post(CAPTURE, {"authority": NEW, "pinpoint": {"start": "1", "proposition": "p", "quote": "q" * 1001}},
                       format="json").status_code == 400
    assert _counts() == before


@pytest.mark.parametrize("url", [ONCA_URL, ONCA_URL.replace("9123.html", "9124.html")])
def test_capture_inconsistent_address_does_not_supply_a_different_case(url):
    out = capture.read_capture(url, "Example v. Other, 2020 ONCA 9124", "[4] Text")
    assert out["reference"]["kind"] == "unknown"
    assert not out["style_of_cause"] and not out["reference"]["fields"]["canlii_case_id"]
    assert out["quote"] == "[4] Text" and out["paragraph"] == {"start": "4", "end": ""}


@pytest.mark.parametrize("url", ["https://[oops", "https://example.invalid:bad/path"])
def test_malformed_authority_url(url):
    from . import services

    assert not source_url(url)
    with pytest.raises(services.AuthorityError):
        services.validate_authority_url(url)
