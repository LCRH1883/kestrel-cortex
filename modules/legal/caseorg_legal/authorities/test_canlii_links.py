"""Offline CanLII reference parsing: table-driven, no network."""

import ast
from pathlib import Path

import pytest

from . import canlii_links
from .canlii_links import case_url, parse_reference, search_url

ONCA_URL = "https://www.canlii.org/en/on/onca/doc/2020/2020onca123/2020onca123.html"


@pytest.mark.parametrize("text, kind, expect, url, derived", [
    # Full CanLII URLs, kept verbatim (normalized to https).
    (ONCA_URL, "canlii_url",
     {"neutral_citation": "2020 ONCA 123", "canlii_db": "onca", "canlii_case_id": "2020onca123", "year": 2020,
      "language": "en", "court": "Court of Appeal for Ontario", "jurisdiction": "Ontario", "source": "canlii"},
     ONCA_URL, False),
    ("http://canlii.org/en/on/onca/doc/2020/2020onca123/2020onca123.html?searchUrlHash=x#par12", "canlii_url",
     {"neutral_citation": "2020 ONCA 123"},
     "https://canlii.org/en/on/onca/doc/2020/2020onca123/2020onca123.html?searchUrlHash=x#par12", False),
    ("www.canlii.org/en/on/onca/doc/2020/2020onca123/2020onca123.html", "canlii_url",
     {"canlii_case_id": "2020onca123"}, ONCA_URL, False),
    ("https://www.canlii.org/fr/ca/fct/doc/2019/2019fc45/2019fc45.pdf", "canlii_url",
     {"neutral_citation": "2019 FC 45", "canlii_db": "fct", "language": "fr", "court": "Federal Court"},
     "https://www.canlii.org/fr/ca/fct/doc/2019/2019fc45/2019fc45.pdf", False),
    ("https://www.canlii.org/en/on/onsc/doc/2010/2010canlii12345/2010canlii12345.html", "canlii_url",
     {"neutral_citation": "", "canlii_case_id": "2010canlii12345", "canlii_db": "onsc"},
     "https://www.canlii.org/en/on/onsc/doc/2010/2010canlii12345/2010canlii12345.html", False),
    ("https://www.canlii.org/en/xx/zzct/doc/2015/2015zzct7/2015zzct7.html", "canlii_url",
     {"neutral_citation": "", "canlii_db": "zzct", "court": ""},
     "https://www.canlii.org/en/xx/zzct/doc/2015/2015zzct7/2015zzct7.html", False),
    ("https://www.canlii.org/en/", "canlii_url", {"canlii_case_id": ""}, "https://www.canlii.org/en/", False),
    # Neutral citations.
    ("Smith v. Jones, 2008 SCC 8", "neutral_citation",
     {"style_of_cause": "Smith v. Jones", "neutral_citation": "2008 SCC 8", "canlii_db": "scc",
      "canlii_case_id": "2008scc8", "year": 2008, "court": "Supreme Court of Canada"},
     "https://www.canlii.org/en/ca/scc/doc/2008/2008scc8/2008scc8.html", True),
    ("R v Jordan, 2016 SCC 27", "neutral_citation", {"style_of_cause": "R v Jordan", "neutral_citation": "2016 SCC 27"},
     "https://www.canlii.org/en/ca/scc/doc/2016/2016scc27/2016scc27.html", True),
    ("2020 ONCA 123", "neutral_citation", {"style_of_cause": "", "canlii_case_id": "2020onca123"}, ONCA_URL, True),
    ("2021 ONSC 4567 (Div Ct)", "neutral_citation", {"neutral_citation": "2021 ONSC 4567"},
     "https://www.canlii.org/en/on/onsc/doc/2021/2021onsc4567/2021onsc4567.html", True),
    ("2019 FC 45", "neutral_citation", {"canlii_db": "fct", "canlii_case_id": "2019fc45"},
     "https://www.canlii.org/en/ca/fct/doc/2019/2019fc45/2019fc45.html", True),
    ("A v B, 2022 ZZQX 4", "neutral_citation", {"neutral_citation": "2022 ZZQX 4", "canlii_db": "", "court": ""},
     "", False),
    # CanLII citations.
    ("Doe v Roe, 2010 CanLII 12345 (ON SC)", "canlii_citation",
     {"style_of_cause": "Doe v Roe", "neutral_citation": "", "canlii_db": "onsc", "canlii_case_id": "2010canlii12345"},
     "https://www.canlii.org/en/on/onsc/doc/2010/2010canlii12345/2010canlii12345.html", True),
    ("2010 CanLII 12345", "canlii_citation", {"canlii_db": "", "canlii_case_id": "2010canlii12345"}, "", False),
    # Short links.
    ("https://canlii.ca/t/1fqk1", "canlii_short_link", {}, "", False),
    ("canlii.ca/t/1fqk1", "canlii_short_link", {}, "", False),
    # Not citations / not CanLII.
    ("[2008] 1 SCR 190", "unknown", {"neutral_citation": ""}, "", False),
    ("hello world", "unknown", {}, "", False),
    ("In 2019 the 3 parties met", "unknown", {"neutral_citation": ""}, "", False),
    ("", "unknown", {}, "", False),
    ("x" * 50000, "unknown", {}, "", False),
    ("https://example.com/en/on/onca/doc/2020/2020onca123/2020onca123.html", "unknown", {}, "", False),
    ("https://www.canlii.org.evil.example/en/on/onca/doc/2020/2020onca123/2020onca123.html", "unknown", {}, "", False),
    ("https://user@www.canlii.org/en/", "unknown", {}, "", False),
    ("javascript:alert('canlii.org')", "unknown", {}, "", False),
    ("javascript:alert(1)", "unknown", {}, "", False),
    ("data:text/html,<script>alert(1)</script>", "unknown", {}, "", False),
])
def test_parse_reference(text, kind, expect, url, derived):
    out = parse_reference(text)
    assert set(out) == {"kind", "message", "fields", "url_derived", "search_url"}
    assert out["kind"] == kind, out
    assert out["message"]
    assert set(out["fields"]) == {"style_of_cause", "neutral_citation", "court", "jurisdiction", "year", "url",
                                  "canlii_db", "canlii_case_id", "language", "source"}
    for k, v in expect.items():
        assert out["fields"][k] == v, (k, out)
    assert out["fields"]["url"] == url
    assert out["url_derived"] is derived
    for link in (out["fields"]["url"], out["search_url"]):
        assert link == "" or link.startswith(("https://www.canlii.org/", "https://canlii.org/"))
    assert len(out["fields"]["url"]) <= 500


@pytest.mark.parametrize("raw", [
    f"<{ONCA_URL}>.", f"({ONCA_URL}),", f"“{ONCA_URL}”", f"«{ONCA_URL}»", f"[{ONCA_URL}].",
])
def test_pasted_reference_can_be_wrapped_in_punctuation(raw):
    result = parse_reference(raw)
    assert result["kind"] == "canlii_url"
    assert result["fields"]["url"] == ONCA_URL
    assert result["fields"]["neutral_citation"] == "2020 ONCA 123"


@pytest.mark.parametrize("raw", [
    "2021 BCSC 87054 or 2021 BCSC 87055",
    "2004 CanLII 890001 (ON SC). 2004 CanLII 890002 (ON SC)",
    "2018 SCC 9843 and 2019 CanLII 987542 (ON CA)",
    f"{ONCA_URL}  2020 ONCA 124",
    f"{ONCA_URL} <{ONCA_URL.replace('123', '124')}>",
    ONCA_URL.replace("doc/2020", "doc/2021"),
    ONCA_URL.replace("123.html", "124.html"),
    ONCA_URL.replace("/on/onca/", "/on/onsc/"),
    ONCA_URL.replace("/on/", "/bc/"),
    "<https://www.canlii.org.example.invalid/en/>",
    "‘https://user@canlii.org/en/’",
])
def test_conflicting_or_untrusted_references_never_supply_a_case(raw):
    result = parse_reference(raw)
    assert result["kind"] == "unknown"
    assert not any(v for key, v in result["fields"].items() if key != "source")
    assert not result["url_derived"]


def test_paste_preserves_one_decision_and_its_name_without_a_stray_quote():
    assert parse_reference("“2018 SCC 86531”")["fields"]["style_of_cause"] == ""
    assert parse_reference("<https://canlii.ca/t/fictional>, retrieved yesterday")["kind"] == "canlii_short_link"
    for text in [f"Vale v. Stone, 2020 ONCA 123, <{ONCA_URL}>", f"{ONCA_URL} Vale v. Stone, 2020 ONCA 123"]:
        out = parse_reference(text)
        assert out["fields"]["style_of_cause"] == "Vale v. Stone"
        assert out["fields"]["neutral_citation"] == "2020 ONCA 123"
        assert out["fields"]["url"] == ONCA_URL and not out["url_derived"]
    assert parse_reference(f"{ONCA_URL} {ONCA_URL}#par40")["kind"] == "canlii_url"
    assert parse_reference("2018 SCC 86531 (CanLII), <https://canlii.ca/t/fictional>")["fields"][
        "neutral_citation"] == "2018 SCC 86531"


def test_search_and_case_links():
    assert case_url("en", "on", "onca", 2020, "2020onca123") == ONCA_URL
    assert search_url("2008 SCC 8") == "https://www.canlii.org/en/#search/text=2008%20SCC%208"
    assert search_url("Smith & Jones", "fr") == "https://www.canlii.org/fr/#search/text=Smith%20%26%20Jones"
    assert search_url("  ") == ""
    assert parse_reference("2008 SCC 8")["search_url"] == search_url("2008 SCC 8")
    assert parse_reference("https://canlii.ca/t/1fqk1")["search_url"] == ""


def test_court_table_covers_required_codes():
    for code in ("SCC FCA FC TCC ONCA ONSC ONSCDC ONCJ BCCA BCSC BCPC ABCA ABKB ABQB SKCA SKKB SKQB MBCA MBKB "
                 "MBQB QCCA QCCS QCCQ NSCA NSSC NBCA NBKB NLCA NLSC PECA PESC YKCA NWTCA NUCJ").split():
        assert code in canlii_links.COURTS
    assert canlii_links.COURTS["FC"].db == "fct"


def test_canlii_links_has_no_network_imports():
    tree = ast.parse(Path(canlii_links.__file__).read_text())
    modules = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            modules.add(node.module or "")
    banned = ("socket", "http", "urllib.request", "urllib3", "requests", "httpx", "aiohttp", "ftplib", "ssl",
              "smtplib", "asyncio", "subprocess")
    assert not [m for m in modules if m.split(".")[0] in banned or m in banned], modules
    assert modules <= {"__future__", "re", "typing", "urllib.parse"}, modules
