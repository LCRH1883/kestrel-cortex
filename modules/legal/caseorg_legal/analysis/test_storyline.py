"""Storyline mode. World: ``test_patterns.w``."""

import pytest

from caseorg_core.cases.models import Party

from .services import storyline
from .test_patterns import BANNED, GENERIC, w  # noqa: F401  (fixture)


def story(client, query, status=200, code="PT1"):
    resp = client.get(f"/api/proceedings/{code}/analysis/storyline?{query}")
    assert resp.status_code == status, resp.content
    return resp.json()


def tl(client, query="", code="PT1"):
    resp = client.get(f"/api/proceedings/{code}/analysis/timeline?{query}")
    assert resp.status_code == 200, resp.content
    out = resp.json()
    return {i["id"]: i for i in out["items"] + out["context"]["undated"]}


def ids(rows):
    return [r["id"] for r in rows]


def ev(w, *keys):
    return [f"event:{w[k].id}" for k in keys]


def test_pattern_focus_lanes_items_and_hidden_member(w):
    out = story(w["client"], "focus=pattern:PAT-1")
    assert out["focus"] == {"kind": "pattern", "id": "PAT-1", "label": "PAT-1 · Repeated stop instructions"}
    assert out["cases"] == ["PT1"] and out["mode"] == "union" and out["truncated"] is False
    assert [(lane["id"], lane["order"]) for lane in out["lanes"]] == [
        ("candidate", 1), ("reviewed", 2), ("counterexample", 3), ("context", 4)]
    assert ids(out["items"]) == ev(w, "e1", "e2", "e3", "e6")
    lanes = {i["id"]: (i["lane"], i["role"]) for i in out["items"]}
    assert lanes[f"event:{w['e6'].id}"] == ("context", "Context (core event of INC-2)")
    assert lanes[f"event:{w['e2'].id}"] == ("reviewed", "Reviewed instance")
    assert ids(out["undated"]) == ev(w, "e4") and out["undated"][0]["start"] is None
    text = str(out)
    assert f"event:{w['eh'].id}" not in text and "PT2-only" not in text
    assert [c["date_label"] for c in out["changes"]] == ["May 8, 2024", "May 20, 2024", "June 2024",
                                                         "July 1, 2024", "Date unknown"]
    assert out["changes"][0]["text"] == "First candidate instance recorded: Oral instruction to stop the work"
    assert "PT2-only" not in str(out["changes"])


def test_item_ids_and_placement_match_the_timeline(w):
    timeline = tl(w["client"])
    for focus in ("pattern:PAT-1", f"party:{w['lee'].id}", "incident:INC-1"):
        out = story(w["client"], f"focus={focus}")
        for item in out["items"] + out["undated"]:
            same = timeline[item["id"]]
            for key in ("event_id", "start", "end", "display", "date_label", "precision", "uncertain"):
                assert item[key] == same[key], (focus, item["id"], key)


def test_uncertain_and_undated_handling(w):
    out = story(w["client"], f"focus=party:{w['lee'].id}")
    items = {i["id"]: i for i in out["items"]}
    between = items[f"event:{w['e5'].id}"]
    assert (between["start"], between["end"], between["display"], between["uncertain"]) == \
        ("2024-05-01", "2024-05-06", "range", True)
    month = items[f"event:{w['e3'].id}"]
    assert (month["start"], month["end"], month["uncertain"], month["date_label"]) == \
        ("2024-06-01", "2024-07-01", True, "June 2024")
    assert items[f"event:{w['e1'].id}"]["uncertain"] is False
    # Undated: only in "undated", never on the axis.
    assert f"event:{w['e4'].id}" not in items and ids(out["undated"]) == ev(w, "e4")
    assert out["changes"][-1]["date_label"] == "Date unknown"


def test_party_focus_lanes_roles_links_and_changes(w):
    out = story(w["client"], f"focus=party:{w['lee'].id}")
    assert out["focus"] == {"kind": "party", "id": w["lee"].id, "label": "Pat Lee"}
    assert [(lane["id"], lane["label"]) for lane in out["lanes"]] == [("incident:INC-1", "INC-1 · Stoppage"),
                                                                      ("none", "Not in an incident")]
    assert ids(out["items"]) == ev(w, "e5", "e1", "e2", "e3")
    roles = {i["id"]: (i["lane"], i["role"]) for i in out["items"]}
    assert roles[f"event:{w['e1'].id}"] == ("incident:INC-1", "Pat Lee: recipient")
    assert roles[f"event:{w['e2'].id}"] == ("none", "Pat Lee: witness")
    # Eligible relations only: contributed-to (disputed); not the EV-PX-backed one, not the rejected one.
    assert out["links"] == [{"id": f"rel:{w['contributed'].id}", "from": f"event:{w['e5'].id}",
                             "to": f"event:{w['e1'].id}", "kind": "contributed_to",
                             "label": "Contributed to (proposed, disputed)", "cases": ["PT1"]}]
    texts = [c["text"] for c in out["changes"]]
    assert "Pat Lee first appears in INC-1 · Stoppage (contributing condition event)" in texts
    assert "Pat Lee first appears with Harbour Co (INC-1)" in texts
    assert "Pat Lee's recorded role changes from author to recipient" in texts
    assert "Gale" not in str(out)


def test_incident_focus_lanes_by_participant(w):
    out = story(w["client"], "focus=incident:INC-1")
    assert out["focus"]["label"] == "INC-1 · Stoppage"
    assert [lane["label"] for lane in out["lanes"]] == ["Pat Lee", "Harbour Co"]
    lanes = {i["id"]: i["lane"] for i in out["items"]}
    assert lanes == {f"event:{w['e5'].id}": f"party:{w['lee'].id}", f"event:{w['e1'].id}": f"party:{w['harbour'].id}"}
    texts = [c["text"] for c in out["changes"]]
    assert texts[0] == "Pat Lee first appears in INC-1 (author)"
    assert "Harbour Co first appears in INC-1 (actor)" in texts
    assert "Pat Lee's recorded role in INC-1 changes from author to recipient" in texts


def test_strict_versus_union_with_compare(w):
    lee = w["lee"].id
    union = story(w["client"], f"focus=party:{lee}&compare=PT2")
    assert union["cases"] == ["PT1", "PT2"] and union["mode"] == "union"
    assert f"event:{w['eh'].id}" in ids(union["items"])
    assert {i["id"]: i["lane"] for i in union["items"]}[f"event:{w['eh'].id}"] == "none"  # PT2 incidents never lane
    assert f"rel:{w['to_hidden'].id}" in ids(union["links"])
    assert f"rel:{w['hidden_rel'].id}" not in ids(union["links"])
    strict = story(w["client"], f"focus=party:{lee}&compare=PT2&mode=strict")
    assert strict["mode"] == "strict" and f"event:{w['eh'].id}" not in ids(strict["items"])
    assert f"rel:{w['to_hidden'].id}" not in ids(strict["links"])
    assert "Gale" not in str(strict) and "Gale" in str(union)
    # The pattern's hidden member stays hidden even with the case that can see it compared.
    pat = story(w["client"], "focus=pattern:PAT-1&compare=PT2")
    assert f"event:{w['eh'].id}" not in ids(pat["items"])


def test_window_and_truncation_never_count_hidden_rows(w, monkeypatch):
    lee = w["lee"].id
    win = story(w["client"], f"focus=party:{lee}&from=2024-05-06&to=2024-05-31")
    assert ids(win["items"]) == ev(w, "e1", "e2") and ids(win["undated"]) == ev(w, "e4")
    monkeypatch.setattr(storyline, "MAX_ITEMS", 4)  # four visible dated items; EH exists but is hidden in PT1
    assert story(w["client"], f"focus=party:{lee}")["truncated"] is False
    monkeypatch.setattr(storyline, "MAX_ITEMS", 3)
    cut = story(w["client"], f"focus=party:{lee}")
    assert cut["truncated"] is True and len(cut["items"]) == 3


def test_unknown_focus_and_scope_answer_404_or_400(w):
    c = w["client"]
    assert story(c, "focus=pattern:PAT-9", status=404) == GENERIC
    assert story(c, "focus=incident:INC-9", status=404) == GENERIC  # PT2's incident
    assert story(c, "focus=party:999999", status=404) == GENERIC
    assert story(c, "focus=party:abc", status=404) == GENERIC
    assert story(c, f"focus=party:{w['gale'].id}", status=404) == GENERIC  # only on a PT2-only event
    assert story(c, f"focus=party:{w['gale'].id}&compare=PT2")["items"]
    assert story(c, "focus=pattern:PAT-1&compare=NOPE", status=404) == GENERIC
    assert story(c, "focus=pattern:PAT-1", code="NOPE", status=404) == GENERIC
    assert story(c, "focus=thing:1", status=400)["code"] == "invalid"
    assert story(c, "", status=400)["code"] == "invalid"
    assert story(c, "focus=pattern:PAT-1&from=2024-06-01&to=2024-05-01", status=400)["code"] == "invalid"


@pytest.mark.parametrize("focus", ["pattern:PAT-1", "incident:INC-1", "party"])
def test_generated_text_is_neutral(w, focus):
    if focus == "party":
        focus = f"party:{w['lee'].id}"
    out = story(w["client"], f"focus={focus}&compare=PT2")
    generated = [out["notice"], *(c["text"] for c in out["changes"]), *(i["role"] for i in out["items"]),
                 *(link["label"] for link in out["links"]), *(lane["label"] for lane in out["lanes"])]
    for text in generated:
        assert not any(word in text.lower() for word in BANNED), text


def test_party_model_is_the_timeline_party(w):
    # The storyline's party focus takes the same Party id as the timeline's party lens.
    assert isinstance(w["lee"], Party)
    timeline = tl(w["client"], f"lens=party&party={w['lee'].id}")
    out = story(w["client"], f"focus=party:{w['lee'].id}")
    assert set(ids(out["items"]) + ids(out["undated"])) <= set(timeline)
