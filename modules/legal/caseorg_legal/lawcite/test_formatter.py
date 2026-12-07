"""McGill-style formatting: table-driven, no database."""

import pytest

from caseorg_legal.lawcite import formatter as f

BHASIN = {"style": "Bhasin v. Hrynew", "neutral": "2014 SCC 71", "reporter": "[2014] 3 SCR 494"}
JUMAN = {"style": "Juman v. Doucette", "neutral": "2008 SCC 8", "reporter": "[2008] 1 S.C.R. 157"}
OLD = {"style": "Hunter v. Southam Inc.", "neutral": "", "reporter": "[1984] 2 S.C.R. 145"}
BARE = {"style": "Smith v. Jones", "neutral": "", "reporter": "", "court": "Ont. C.A.", "year": 1990}

CASES = [
    # (fields, options, text, markdown)
    (BHASIN, {}, "Bhasin v Hrynew, 2014 SCC 71", "*Bhasin v Hrynew*, 2014 SCC 71"),
    (BHASIN, {"pin_kind": "para", "pin_start": "93"},
     "Bhasin v Hrynew, 2014 SCC 71 at para 93", "*Bhasin v Hrynew*, 2014 SCC 71 at para 93"),
    (BHASIN, {"pin_kind": "para", "pin_start": "93", "pin_end": "94"},
     "Bhasin v Hrynew, 2014 SCC 71 at paras 93–94", "*Bhasin v Hrynew*, 2014 SCC 71 at paras 93–94"),
    (BHASIN, {"pin_kind": "para", "pin_start": "93-94"},
     "Bhasin v Hrynew, 2014 SCC 71 at paras 93–94", None),
    (BHASIN, {"pin_kind": "para", "pin_start": "93", "pin_end": "93"},
     "Bhasin v Hrynew, 2014 SCC 71 at para 93", None),
    # a page pinpoint needs the reporter's pages
    (BHASIN, {"pin_kind": "page", "pin_start": "494"},
     "Bhasin v Hrynew, 2014 SCC 71, [2014] 3 SCR 494 at 494",
     "*Bhasin v Hrynew*, 2014 SCC 71, \\[2014\\] 3 SCR 494 at 494"),
    (BHASIN, {"pin_kind": "para", "pin_start": "93", "establish_short": True},
     "Bhasin v Hrynew, 2014 SCC 71 at para 93 [Bhasin]",
     "*Bhasin v Hrynew*, 2014 SCC 71 at para 93 \\[*Bhasin*\\]"),
    (BHASIN, {"establish_short": True, "short_name": "Bhasin (SCC)"},
     "Bhasin v Hrynew, 2014 SCC 71 [Bhasin (SCC)]", None),
    (BHASIN, {"form": "short", "pin_kind": "para", "pin_start": "93"}, "Bhasin at para 93", "*Bhasin* at para 93"),
    (BHASIN, {"form": "short", "short_name": "*Hrynew*"}, "Hrynew", "*Hrynew*"),
    (BHASIN, {"form": "short", "pin_kind": "page", "pin_start": "494", "pin_end": "495"},
     "Bhasin at 494–495", None),
    # reporter only: periods dropped
    (JUMAN | {"neutral": ""}, {}, "Juman v Doucette, [2008] 1 SCR 157", "*Juman v Doucette*, \\[2008\\] 1 SCR 157"),
    (OLD, {"pin_kind": "page", "pin_start": "159"}, "Hunter v Southam Inc., [1984] 2 SCR 145 at 159", None),
    (OLD, {"form": "short"}, "Hunter", None),
    # neither citation: court and year
    (BARE, {}, "Smith v Jones (Ont CA 1990)", "*Smith v Jones* (Ont CA 1990)"),
    # Crown cases and "v." normalisation
    ({"style": "R. v. Jordan", "neutral": "2016 SCC 27"}, {"pin_kind": "para", "pin_start": "5"},
     "R v Jordan, 2016 SCC 27 at para 5", "*R v Jordan*, 2016 SCC 27 at para 5"),
    ({"style": "R. v. Jordan", "neutral": "2016 SCC 27"}, {"form": "short"}, "Jordan", None),
    ({"style": "Wastech Services Ltd. v. Greater Vancouver Sewerage and Drainage District", "neutral": "2021 SCC 7"},
     {"form": "short"}, "Wastech Services", None),
    ({"style": "Smith vs. Jones", "neutral": "2020 ONCA 1"}, {}, "Smith v Jones, 2020 ONCA 1", None),
    ({"style": "Smith  v  Jones", "neutral": "2020 ONCA 1"}, {}, "Smith v Jones, 2020 ONCA 1", None),
    # markdown specials in a name are escaped
    ({"style": "A_B v. C*D", "neutral": "2020 ONCA 2"}, {}, "A_B v C*D, 2020 ONCA 2", "*A\\_B v C\\*D*, 2020 ONCA 2"),
]


@pytest.mark.parametrize("fields,opts,text,markdown", CASES)
def test_case(fields, opts, text, markdown):
    out = f.format_case(**fields, **opts)
    assert out["text"] == text
    if markdown is not None:
        assert out["markdown"] == markdown
    assert "".join(s["text"] for s in out["segments"]) == text
    assert out["segments"][0]["italic"] is True


def test_segments_mark_only_the_names_italic():
    out = f.format_case(**BHASIN, pin_kind="para", pin_start="93", establish_short=True)
    assert out["segments"] == [
        {"text": "Bhasin v Hrynew", "italic": True},
        {"text": ", 2014 SCC 71 at para 93 [", "italic": False},
        {"text": "Bhasin", "italic": True},
        {"text": "]", "italic": False},
    ]


LEGISLATION = [
    # (title, citation, labels, options, text, markdown)
    ("Criminal Code", "R.S.C. 1985, c. C-46", ["718.1"], {}, "Criminal Code, RSC 1985, c C-46, s 718.1",
     "*Criminal Code*, RSC 1985, c C-46, s 718.1"),
    ("Criminal Code", "RSC 1985, c C-46", ["718.1(1)"], {}, "Criminal Code, RSC 1985, c C-46, s 718.1(1)", None),
    ("Criminal Code", "R.S.C. 1985, c. C-46", ["718", "718.2"], {"as_range": True},
     "Criminal Code, RSC 1985, c C-46, ss 718–718.2", None),
    ("Criminal Code", "R.S.C. 1985, c. C-46", ["718–718.2"], {}, "Criminal Code, RSC 1985, c C-46, ss 718–718.2", None),
    ("Criminal Code", "R.S.C. 1985, c. C-46", ["718", "718.2"], {}, "Criminal Code, RSC 1985, c C-46, ss 718, 718.2",
     None),
    ("Criminal Code", "R.S.C. 1985, c. C-46", ["s. 718.1"], {}, "Criminal Code, RSC 1985, c C-46, s 718.1", None),
    ("Criminal Code", "R.S.C. 1985, c. C-46", ["718.1"], {"form": "short"}, "Criminal Code, s 718.1",
     "*Criminal Code*, s 718.1"),
    ("Criminal Code", "R.S.C. 1985, c. C-46", [], {}, "Criminal Code, RSC 1985, c C-46", None),
    ("Criminal Code", "R.S.C. 1985, c. C-46", ["Schedule I"], {}, "Criminal Code, RSC 1985, c C-46, Schedule I", None),
    # provincial: whatever the instrument stores, periods stripped, decimals kept
    ("Limitations Act, 2002", "S.O. 2002, c. 24, Sched. B", ["4"], {}, "Limitations Act, 2002, SO 2002, c 24, Sched B, s 4",
     None),
    ("Residential Tenancies Act", "R.S.O. 1990, c. L.15", ["2"], {}, "Residential Tenancies Act, RSO 1990, c L15, s 2",
     None),
    ("Some Act", "SBC 2019, c 2.5", ["1"], {}, "Some Act, SBC 2019, c 2.5, s 1", None),
    # regulations; Ontario rules by rule
    ("Food and Drug Regulations", "C.R.C., c. 870", ["B.01.001"], {}, "Food and Drug Regulations, CRC, c 870, B.01.001",
     None),
    ("Rules of Civil Procedure", "R.R.O. 1990, Reg. 194", ["20.04"], {},
     "Rules of Civil Procedure, RRO 1990, Reg 194, r 20.04", "*Rules of Civil Procedure*, RRO 1990, Reg 194, r 20.04"),
    ("Rules of Civil Procedure", "R.R.O. 1990, Reg. 194", ["20.04", "20.06"], {"as_range": True},
     "Rules of Civil Procedure, RRO 1990, Reg 194, rr 20.04–20.06", None),
    ("Rules of Civil Procedure", "R.R.O. 1990, Reg. 194", ["20.04"], {"form": "short"},
     "Rules of Civil Procedure, r 20.04", None),
    ("Untitled", "", ["3"], {}, "Untitled, s 3", None),
]


@pytest.mark.parametrize("title,citation,labels,opts,text,markdown", LEGISLATION)
def test_legislation(title, citation, labels, opts, text, markdown):
    out = f.format_legislation(title=title, citation=citation, labels=labels, **opts)
    assert out["text"] == text
    if markdown is not None:
        assert out["markdown"] == markdown
    assert out["segments"][0] == {"text": title.rstrip("."), "italic": True}


@pytest.mark.parametrize("raw,clean", [
    ("R.S.C. 1985, c. C-46", "RSC 1985, c C-46"),
    ("[2008] 1 S.C.R. 157", "[2008] 1 SCR 157"),
    ("(1990), 74 O.R. (2d) 225", "(1990), 74 OR (2d) 225"),
    ("S.O. 2002, c. 30, Sched. A", "SO 2002, c 30, Sched A"),
    ("SOR/2018-123", "SOR/2018-123"),
    ("c. 2.5", "c 2.5"),
])
def test_strip_periods(raw, clean):
    assert f.strip_periods(raw) == clean


@pytest.mark.parametrize("kind,start,end,label", [
    ("para", "93", "", "para 93"),
    ("para", "93", "94", "paras 93–94"),
    ("page", "494", "", "p 494"),
    ("page", "494", "496", "pp 494–496"),
])
def test_pinpoint_label(kind, start, end, label):
    assert f.pinpoint_label(kind, start, end) == label


def test_stored_text_is_not_needed_to_change():
    style = "Bhasin v. Hrynew"
    f.format_case(style=style, neutral="2014 SCC 71")
    assert style == "Bhasin v. Hrynew"
    assert f.sort_key("bhasin v Hrynew") < f.sort_key("Juman v Doucette") < f.sort_key("R v Jordan")
