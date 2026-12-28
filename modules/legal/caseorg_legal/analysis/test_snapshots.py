"""Snapshots: audience-cleared, frozen analysis data.

Synthetic world built here (no seed data):

- C1 and C2. EV-0042 (pages 1–5) is permitted in both, cleared for sharing. Anchor ``a42`` = p. 5.
  C1 "Trial record": edition 1 prints EV-0042 pp. 1–5 on vol 2 tab 7 leaves 139–143 (p. 5 = leaf 143),
  edition 2 on leaves 153–157 (p. 5 = leaf 157). C2 "Application record" edition 1: vol 1 tab 12 leaves 84–88.
- EV-0043 is permitted in C1 and cleared for sharing but placed in no binder (p. 5 → paper missing).
- Not cleared for sharing (but visible in C1's own work): EV-0901 privilege claimed, EV-0902 no shareable grant,
  EV-0903 restricted use. EV-0904 is sealed in C1 (invisible everywhere).
- C1 allegation A12, incident INC-1 with E1 (stop-work, sourced by a42), E2 (crane hire, sourced by a42),
  EH (sourced only by EV-0901, description carries a marker), ES (sourced by EV-0043). E1 → E2 "causes" rests on
  EV-0902 (explanation carries a marker); E1 → E2 "precedes" rests on a42.
- Propositions: P1 (supported by a42; the use's explanation carries a marker), P2 (supported by EV-0903).
- Reasoning: I1 from P1 and a42 to the element; I2 rests on EV-0901 (left out when shared), I3 relies on I2.
"""

import hashlib
import json
from datetime import date
from io import BytesIO

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from caseorg_legal.arguments.models import Argument, EvidenceUse
from caseorg_legal.authorities.models import Authority, AuthorityPinpoint, PinpointUse
from caseorg_legal.binders import services as binder_services
from caseorg_legal.binders.models import Binder, CaseAlias
from caseorg_core.cases.models import ClaimIssue, Party, Proceeding, ProceedingParty
from caseorg_core.chats.services import imports as chat_imports, marks
from caseorg_core.chats.services.anchors import message_anchor
from caseorg_core.chats.tests.test_api import process
from caseorg_core.chronology.models import ClaimEvent, Event, EventAccount, EventLink, EventRelation, RelationSource
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.intake import ImportMeta
from caseorg_core.documents.models import Acquisition, Blob, DocumentVersion, EvidenceItem, UseGrant
from caseorg_core.review.models import PrivilegeAssessment, Restriction

from .models import (
    ElementProposition, FactualProposition, Incident, IncidentEvent, InferenceChallenge, InferencePremise,
    InferenceStep, KeyEventReview, LegalElement, PremiseGroup, ReasoningSource,
)
from .services import snapshots
from .services.common import AnalysisError

PASSWORD = "a-long-test-password"
M_PRIV_QUOTE = "ZQX-PRIVILEGED-QUOTE"
M_NOGRANT_QUOTE = "ZQX-NOGRANT-QUOTE"
M_RESTRICTED_QUOTE = "ZQX-RESTRICTED-QUOTE"
M_SEALED_QUOTE = "ZQX-SEALED-QUOTE"
M_HIDDEN_EVENT = "ZQX-HIDDEN-EVENT"
M_REL_NOTE = "ZQX-RELATION-ON-NOGRANT"
M_USE_NOTE = "ZQX-ANALYST-USE-NOTE"
M_MEMBER_NOTE = "ZQX-MEMBER-NOTE"
M_P2 = "ZQX-PROPOSITION-ON-RESTRICTED"
M_STEP = "ZQX-STEP-ON-PRIVILEGED"
M_STEP_DEP = "ZQX-STEP-RELYING"
M_CHALLENGE = "ZQX-CHALLENGE-ON-NOGRANT"
M_PROP_NOTE = "ZQX-PROPOSITION-NOTE"
MARKERS = [M_PRIV_QUOTE, M_NOGRANT_QUOTE, M_RESTRICTED_QUOTE, M_SEALED_QUOTE, M_HIDDEN_EVENT, M_REL_NOTE,
           M_USE_NOTE, M_MEMBER_NOTE, M_P2, M_STEP, M_STEP_DEP, M_CHALLENGE, M_PROP_NOTE]
ALWAYS_HIDDEN = [M_SEALED_QUOTE, M_PROP_NOTE]


def _source(user, label, grants, *, quote, pages=5, page=5):
    sha = hashlib.sha256(label.encode()).hexdigest()
    blob = Blob.objects.create(sha256=sha, size=10, media_type="application/pdf", relative_path=f"t/{sha}")
    item = EvidenceItem.objects.create(label=label, title=f"Synthetic {label}", is_synthetic=True, created_by=user)
    version = DocumentVersion.objects.create(evidence_item=item, number=1, blob=blob, original_name=f"{label}.pdf",
                                             kind="pdf", created_by=user)
    acq = Acquisition.objects.create(evidence_item=item, blob=blob, original_filename=f"{label}.pdf",
                                     request_id=f"req-{label}", created_by=user)
    for proc, audience in grants:
        UseGrant.objects.create(acquisition=acq, proceeding=proc, status=UseGrant.Status.APPROVED, audience=audience)
    anchor = Anchor.objects.create(version=version, kind="pages", page_start=page, page_end=page, quote=quote,
                                   created_by=user)
    return item, acq, version, anchor


def _event(user, desc, procs, day):
    e = Event.objects.create(description=desc, precision="day", date_start=date(2024, 3, day), created_by=user)
    for p in procs:
        EventLink.objects.create(event=e, proceeding=p)
    return e


def _edition(user, binder, leaf_start, version, *, volume, tab):
    edition = binder_services.new_edition(binder)
    binder_services.add_leaves(edition, volume=volume, tab=tab, leaf_start=leaf_start, leaf_end=leaf_start + 4,
                               version=version, page_start=1, printed_label="1")
    return binder_services.freeze(edition, user)


@pytest.fixture
def w(db):
    user = get_user_model().objects.create_user("exporter", password=PASSWORD)
    c1, c2 = [
        Proceeding.objects.create(code=code, court_file_number=f"S-{code}", court="Test", title=f"Test case {code}",
                                  is_synthetic=True)
        for code in ("C1", "C2")
    ]
    SH, PR = UseGrant.Audience.SHAREABLE, UseGrant.Audience.PRIVATE
    ev42, acq42, v42, a42 = _source(user, "EV-0042", [(c1, SH), (c2, SH)], quote="Stop all work on the east wall.")
    ev43, acq43, v43, a43 = _source(user, "EV-0043", [(c1, SH)], quote="Crane booking confirmation.")
    ev901, acq901, _v, a901 = _source(user, "EV-0901", [(c1, SH)], quote=f"Advice {M_PRIV_QUOTE}")
    PrivilegeAssessment.objects.create(item=ev901, state="asserted", reviewer=user, reviewed_at=timezone.now())
    ev902, acq902, _v, a902 = _source(user, "EV-0902", [(c1, PR)], quote=f"Internal {M_NOGRANT_QUOTE}")
    ev903, acq903, _v, a903 = _source(user, "EV-0903", [(c1, SH)], quote=f"Discovery {M_RESTRICTED_QUOTE}")
    Restriction.objects.create(item=ev903, category=Restriction.Category.DISCOVERY_USE, created_by=user,
                               audience=Restriction.Audience.SHARED, basis="Synthetic undertaking")
    ev904, acq904, _v, a904 = _source(user, "EV-0904", [(c1, SH)], quote=f"Sealed {M_SEALED_QUOTE}")
    seal = Restriction.objects.create(item=ev904, category=Restriction.Category.SEALED, created_by=user,
                                      basis="Synthetic order")
    seal.proceedings.add(c1)
    CaseAlias.objects.create(proceeding=c1, evidence_item=ev42, label="C1-D017")
    CaseAlias.objects.create(proceeding=c2, evidence_item=ev42, label="C2-R009")

    trial = Binder.objects.create(proceeding=c1, title="Trial record")
    ed1 = _edition(user, trial, 139, v42, volume=2, tab="7")
    ed2 = _edition(user, trial, 153, v42, volume=2, tab="7")
    app = Binder.objects.create(proceeding=c2, title="Application record")
    c2ed1 = _edition(user, app, 84, v42, volume=1, tab="12")
    draft = binder_services.new_edition(trial)

    lee = Party.objects.create(name="Pat Lee", kind="person")
    north = Party.objects.create(name="Northgate Construction Ltd", kind="organization", short_name="Northgate")
    pp = ProceedingParty.objects.create(proceeding=c1, party=lee, role="plaintiff", side="ours")
    pn = ProceedingParty.objects.create(proceeding=c1, party=north, role="defendant", side="opposing")
    a12 = ClaimIssue.objects.create(proceeding=c1, local_id="A12", title="Contractor told to stop work",
                                    advanced_by=pp)
    pp2 = ProceedingParty.objects.create(proceeding=c2, party=lee, role="plaintiff", side="ours")
    c2claim = ClaimIssue.objects.create(proceeding=c2, local_id="A1", title="Application claim", advanced_by=pp2)

    e1 = _event(user, "Stop-work instruction given on site", [c1, c2], 12)
    e2 = _event(user, "Crane hire cancelled", [c1], 14)
    eh = _event(user, f"Meeting {M_HIDDEN_EVENT}", [c1], 13)
    es = _event(user, "Crane booking confirmed", [c1], 10)
    e_sealed = _event(user, "Sealed-only event", [c1], 15)
    for e, anchor in ((e1, a42), (e2, a42), (eh, a901), (es, a43), (e_sealed, a904)):
        EventAccount.objects.create(event=e, anchor=anchor, precision="day", date_start=e.date_start,
                                    created_by=user)
    e1_c2 = EventAccount.objects.create(event=e1, anchor=a42, precision="day", date_start=e1.date_start,
                                        proceeding=c2, created_by=user)
    for e in (e1, e2, eh, es):
        ClaimEvent.objects.create(claim=a12, event=e)
    ClaimEvent.objects.create(claim=c2claim, event=e1)
    hidden_rel = EventRelation.objects.create(from_event=e1, to_event=e2, kind="causes", explanation=M_REL_NOTE,
                                              created_by=user)
    RelationSource.objects.create(relation=hidden_rel, anchor=a902, created_by=user)
    ok_rel = EventRelation.objects.create(from_event=e1, to_event=e2, kind="precedes",
                                          explanation="Recorded order of the two events", created_by=user)
    RelationSource.objects.create(relation=ok_rel, anchor=a42, created_by=user)
    inc = Incident.objects.create(proceeding=c1, local_id="INC-1", label="Site stoppage", created_by=user)
    for e in (e1, e2, eh):
        IncidentEvent.objects.create(incident=inc, event=e, note=M_MEMBER_NOTE)
    KeyEventReview.objects.create(proceeding=c1, event=e1, priority="high", explanation="Central to A12",
                                  reviewed_by=user, created_by=user)

    el = LegalElement.objects.create(claim=a12, label="An instruction to stop work was given", created_by=user)
    p1 = FactualProposition.objects.create(proceeding=c1, local_id="P1", text="The site manager ordered a stop.",
                                           notes=M_PROP_NOTE, created_by=user)
    p2 = FactualProposition.objects.create(proceeding=c1, local_id="P2", text=f"Stop was agreed {M_P2}",
                                           created_by=user)
    for p in (p1, p2):
        ElementProposition.objects.create(claim=a12, element=el, proposition=p, created_by=user)
    use1 = EvidenceUse.objects.create(proceeding=c1, proposition=p1, evidence_item=ev42, acquisition=acq42, anchor=a42,
                                      direction="supports", explanation=M_USE_NOTE, author=user)
    EvidenceUse.objects.create(proceeding=c1, proposition=p2, evidence_item=ev903, acquisition=acq903, anchor=a903,
                               direction="supports", explanation="", author=user)

    auth = Authority.objects.create(style_of_cause="Smith v. Jones", neutral_citation="2008 SCC 8", created_by=user)
    pin = AuthorityPinpoint.objects.create(authority=auth, start="14", end="16", proposition="Test", created_by=user)
    PinpointUse.objects.create(proceeding=c1, pinpoint=pin, claim=a12, element=el, role="supporting",
                               note="ZQX-PIN-NOTE", created_by=user)

    argument = Argument.objects.create(proceeding=c1, claim=a12, side="ours", title="Stop was ordered",
                                       open_questions="Who else heard the instruction?", author=user)
    i1 = InferenceStep.objects.create(proceeding=c1, local_id="I1", argument=argument, conclusion_element=el,
                                      reasoning="The order on p. 5 is the instruction.", created_by=user)
    g1 = PremiseGroup.objects.create(inference=i1, label="A", kind="joint")
    InferencePremise.objects.create(group=g1, proposition=p1)
    InferencePremise.objects.create(group=g1, evidence_use=use1, order=1)
    ch = InferenceChallenge.objects.create(proceeding=c1, target=i1, kind="credibility", reasoning=M_CHALLENGE,
                                           proponent=pn, created_by=user)
    ReasoningSource.objects.create(challenge=ch, anchor=a902, created_by=user)
    i2 = InferenceStep.objects.create(proceeding=c1, local_id="I2", argument=argument, conclusion_proposition=p1,
                                      reasoning=M_STEP, created_by=user)
    ReasoningSource.objects.create(inference=i2, anchor=a901, created_by=user)
    i3 = InferenceStep.objects.create(proceeding=c1, local_id="I3", argument=argument, conclusion_claim=a12,
                                      reasoning=M_STEP_DEP, created_by=user)
    g3 = PremiseGroup.objects.create(inference=i3, label="A", kind="joint")
    InferencePremise.objects.create(group=g3, inference=i2)
    return {
        "user": user, "c1": c1, "c2": c2, "ed1": ed1, "ed2": ed2, "c2ed1": c2ed1, "draft": draft, "a42": a42,
        "a43": a43, "a12": a12, "inc": inc, "e1": e1, "e2": e2, "eh": eh, "hidden_rel": hidden_rel,
        "ok_rel": ok_rel, "argument": argument, "ev901": ev901, "v42": v42, "e1_c2": e1_c2, "trial": trial,
        "c2claim": c2claim,
    }


def build(w, kind="chronology", audience="private", scope=None, proceeding=None, **extra):
    req = {"kind": kind, "audience": audience, "scope": scope or {"kind": "claim", "id": "A12"}, **extra}
    return snapshots.build(proceeding or w["c1"], w["user"], req)


def source(data, label, page=5):
    return next(s for s in data["sources"] if s["evidence_label"] == label and s["page_start"] == page)


def raw(data) -> str:
    return json.dumps(data, ensure_ascii=False)


# ------------------------------------------------------------------ frozen paper locations


def test_edition_1_resolves_leaf_143(w):
    data, _ = build(w, binder_edition_id=w["ed1"].id)
    s = source(data, "EV-0042")
    assert s["paper"] == [{"edition": "Trial record, edition 1", "volume": "2", "tab": "7", "leaf": "143"}]
    assert s["paper_missing"] is False
    assert s["case_labels"] == ["C1-D017"]
    assert data["binder_edition"]["label"] == "Trial record, edition 1"
    assert data["binder_edition"]["manifest_sha256"] == w["ed1"].manifest_sha256


def test_edition_2_says_157_and_unassigned_page_is_missing(w):
    data, _ = build(w, binder_edition_id=w["ed2"].id)
    assert source(data, "EV-0042")["paper"][0]["leaf"] == "157"
    s43 = source(data, "EV-0043")
    assert s43["paper"] == [] and s43["paper_missing"] is True


def test_no_edition_means_no_paper_column(w):
    data, _ = build(w)
    s = source(data, "EV-0042")
    assert s["paper"] == [] and s["paper_missing"] is False and data["binder_edition"] is None


def test_c2_resolves_its_own_leaf_88_only(w):
    data, _ = build(w, proceeding=w["c2"], scope={"kind": "claim", "id": "A1"}, binder_edition_id=w["c2ed1"].id)
    s = source(data, "EV-0042")
    assert s["paper"] == [{"edition": "Application record, edition 1", "volume": "1", "tab": "12", "leaf": "88"}]
    assert s["case_labels"] == ["C2-R009"]
    assert "C1-D017" not in raw(data) and "143" not in json.dumps(s)


def test_editions_of_other_cases_and_drafts_are_refused(w):
    with pytest.raises(AnalysisError) as exc:
        build(w, binder_edition_id=w["c2ed1"].id)
    assert exc.value.status == 404
    with pytest.raises(AnalysisError) as exc:
        build(w, binder_edition_id=w["draft"].id)
    assert exc.value.status == 400


# ------------------------------------------------------------------ audience clearance


@pytest.mark.parametrize("kind", ["chronology", "matrix"])
def test_chat_sources_freeze_distinct_locations_for_the_same_quote(w, kind):
    user, proceeding = w["user"], w["c1"]
    claim = ClaimIssue.objects.create(proceeding=proceeding, local_id="A13", title="Repeated confirmation")
    messages = ["Meet at noon?", "Yes.", "Checking again.", "Meet at noon?", "Yes."]
    chat = chat_imports.import_stream(
        user=user, stream=BytesIO("\n".join(
            f"2026-11-11, 09:0{i} - QA: {message}" for i, message in enumerate(messages)
        ).encode()), filename="WhatsApp Chat with QA.txt", proceeding=proceeding,
        request_id="repeated-confirmation", meta=ImportMeta(title="Synthetic chat"),
        chat=chat_imports.ChatSettings(timezone_confirmed=True, profile_key="whatsapp-android"),
    )
    acq, source = chat.result.acquisition, chat.source
    version = source.version
    UseGrant.objects.filter(acquisition=acq, proceeding=proceeding).update(audience=UseGrant.Audience.SHAREABLE)
    run = process(source)
    for index, start in enumerate((1, 4), 1):
        anchor, _ = message_anchor(source=source, run=run, from_seq=start, to_seq=start + 1, user=user)
        if kind == "chronology":
            event = _event(user, f"Confirmation {index}", [proceeding], index)
            ClaimEvent.objects.create(claim=claim, event=event)
            EventAccount.objects.create(event=event, anchor=anchor, precision="day", date_start=event.date_start,
                                        created_by=user)
        else:
            prop = FactualProposition.objects.create(proceeding=proceeding, local_id=f"P{index + 2}",
                                                     text=f"Confirmation {index}", created_by=user)
            ElementProposition.objects.create(claim=claim, proposition=prop, created_by=user)
            EvidenceUse.objects.create(proceeding=proceeding, proposition=prop, evidence_item=version.evidence_item,
                                       acquisition=acq, anchor=anchor, direction="supports", author=user)
    marks.set_mark(source=source, run=run, from_seq=4, to_seq=5, user=user)
    scope = {"kind": "claim", "id": claim.local_id}
    private, omitted = build(w, kind=kind, scope=scope)
    assert omitted == 0
    assert [(s["ref"], s["locator_label"], s["quote"]) for s in private["sources"]] == [
        ("S1", "messages 1–2", "Meet at noon?\nYes."),
        ("S2", "messages 4–5", "Meet at noon?\nYes."),
    ]
    if kind == "chronology":
        assert [r["sources"] for r in private["chronology"]["rows"]] == [["S1"], ["S2"]]
    else:
        section, = private["matrix"]["claims"][0]["elements"]
        assert [p["supporting"] for p in section["propositions"]] == [["S1"], ["S2"]]

    shared, omitted = build(w, kind=kind, scope=scope, audience="shareable")
    assert omitted == 1
    assert shared["sources"] == private["sources"][:1]
    assert "Confirmation 2" not in raw(shared) and "messages 4–5" not in raw(shared)


@pytest.mark.parametrize("kind,scope", [
    ("chronology", {"kind": "claim", "id": "A12"}),
    ("chronology", {"kind": "case"}),
    ("chronology", {"kind": "incident", "id": "INC-1"}),
    ("matrix", {"kind": "claim", "id": "A12"}),
    ("relationship", {"kind": "incident", "id": "INC-1"}),
    ("relationship", {"kind": "claim", "id": "A12"}),
    ("relationship", {"kind": "case"}),
    ("proof", {"kind": "claim", "id": "A12"}),
    ("proof", {"kind": "case"}),
])
def test_shareable_never_contains_restricted_or_private_text(w, kind, scope):
    data, omitted = build(w, kind=kind, audience="shareable", scope=scope, binder_edition_id=w["ed1"].id)
    text = raw(data)
    for marker in MARKERS:
        assert marker not in text, (kind, marker)
    for label in ("EV-0901", "EV-0902", "EV-0903", "EV-0904"):
        assert label not in text
    assert "ZQX-PIN-NOTE" not in text
    assert "omitted" not in text.lower() and "redacted" not in text.lower() and "withheld" not in text.lower()
    assert "omitted_count" not in data
    assert omitted > 0
    assert data["audience"] == "shareable" and "court" in data["notice"]


def test_shareable_chronology_rows_are_renumbered(w):
    data, omitted = build(w, audience="shareable", binder_edition_id=w["ed1"].id)
    rows = data["chronology"]["rows"]
    assert [r["n"] for r in rows] == list(range(1, len(rows) + 1))
    assert [r["description"] for r in rows] == [
        "Crane booking confirmed", "Stop-work instruction given on site", "Crane hire cancelled"]
    assert [s["ref"] for s in data["sources"]] == ["S1", "S2"]
    assert omitted == 1  # the event on the privileged source


def test_private_keeps_what_the_user_may_use(w):
    data, omitted = build(w, binder_edition_id=w["ed1"].id)
    text = raw(data)
    assert M_HIDDEN_EVENT in text and M_PRIV_QUOTE in text  # privilege never limits the user's own work
    assert M_SEALED_QUOTE not in text and "Sealed-only event" not in text  # sealed is out of case work entirely
    assert omitted == 0


def test_shareable_relationship_drops_relation_on_uncleared_source(w):
    data, omitted = build(w, kind="relationship", audience="shareable", scope={"kind": "incident", "id": "INC-1"})
    rel = data["relationship"]
    relations = [r["relation"] for r in rel["register"]]
    assert "Precedes" in relations or any("recede" in r for r in relations)
    assert not any(r["relation"].lower().startswith("caus") for r in rel["register"])
    assert all(r["explanation"] == "" for r in rel["register"] if r["relation"].startswith("Member"))
    for d in rel["diagrams"]:
        assert len(d["nodes"]) <= snapshots.DIAGRAM_MAX_NODES
        ids = [n["id"] for n in d["nodes"]]
        assert all(i.startswith("N") for i in ids)
    all_nodes = sorted({n["id"] for d in rel["diagrams"] for n in d["nodes"]}, key=lambda i: int(i[1:]))
    assert all_nodes == [f"N{i}" for i in range(1, len(all_nodes) + 1)]
    assert [r["ref"] for r in rel["register"]] == [f"R{i}" for i in range(1, len(rel["register"]) + 1)]
    assert omitted >= 2  # the hidden event and the relation on EV-0902


def test_private_relationship_keeps_member_notes_and_relation(w):
    data, _ = build(w, kind="relationship", scope={"kind": "incident", "id": "INC-1"})
    text = raw(data)
    assert M_MEMBER_NOTE in text and M_REL_NOTE in text


def test_shareable_matrix_drops_proposition_on_restricted_source_and_gaps(w):
    data, omitted = build(w, kind="matrix", audience="shareable", binder_edition_id=w["ed1"].id)
    el = data["matrix"]["claims"][0]["elements"][0]
    assert [p["local_id"] for p in el["propositions"]] == ["P1"]
    assert el["propositions"][0]["supporting"] == ["S1"]
    assert el["gaps"] == []
    assert data["authorities"] == [{"ref": "L1", "citation": "Smith v. Jones, 2008 SCC 8", "pinpoint": "paras. 14–16",
                                    "role": "supporting"}]
    assert el["authorities"] == ["L1"]
    assert omitted >= 1
    private, _ = build(w, kind="matrix")
    pel = private["matrix"]["claims"][0]["elements"][0]
    assert [p["local_id"] for p in pel["propositions"]] == ["P1", "P2"] and pel["gaps"]


def test_shareable_proof_leaves_out_dependent_reasoning_and_prompts(w):
    data, _ = build(w, kind="proof", audience="shareable", scope={"kind": "argument", "id": w["argument"].id})
    steps = data["proof"]["steps"]
    assert [s["local_id"] for s in steps] == ["I1"]
    assert steps[0]["challenges"] == [] and steps[0]["prompts"] == []
    private, _ = build(w, kind="proof", scope={"kind": "argument", "id": w["argument"].id})
    assert {s["local_id"] for s in private["proof"]["steps"]} == {"I1", "I2", "I3"}
    i1 = next(s for s in private["proof"]["steps"] if s["local_id"] == "I1")
    assert i1["challenges"] and i1["prompts"]


def test_private_only_kinds_refuse_shareable(w):
    for kind in ("key_events", "worksheet"):
        with pytest.raises(AnalysisError) as exc:
            build(w, kind=kind, audience="shareable", scope={"kind": "case"})
        assert exc.value.status == 400


def test_key_events_and_worksheet_private(w):
    data, _ = build(w, kind="key_events", scope={"kind": "claim", "id": "A12"})
    rows = data["key_events"]["rows"]
    e1 = next(r for r in rows if r["description"].startswith("Stop-work"))
    assert e1["priority"] == "High" or "igh" in e1["priority"]
    assert e1["explanation"] == "Central to A12"
    ws, _ = build(w, kind="worksheet", scope={"kind": "argument", "id": w["argument"].id})
    arg = ws["worksheet"]["arguments"][0]
    assert arg["title"] == "A12: Stop was ordered" and len(arg["steps"]) == 3
    assert "Who else heard the instruction?" in arg["gaps"]


# ------------------------------------------------------------------ scope, dates, determinism


def test_stale_and_foreign_ids_are_generic_404(w):
    cases = [
        ("chronology", {"kind": "claim", "id": "A99"}),
        ("chronology", {"kind": "incident", "id": "INC-9"}),
        ("proof", {"kind": "argument", "id": 999999}),
        ("relationship", {"kind": "view", "id": 999999}),
    ]
    for kind, scope in cases:
        with pytest.raises(AnalysisError) as exc:
            build(w, kind=kind, scope=scope)
        assert exc.value.status == 404 and str(exc.value) == snapshots.NOT_FOUND
    # C2's allegation is not C1's
    with pytest.raises(AnalysisError) as exc:
        build(w, scope={"kind": "claim", "id": "A1"})
    assert exc.value.status == 404


def test_scope_not_offered_for_kind_is_400(w):
    with pytest.raises(AnalysisError) as exc:
        build(w, kind="matrix", scope={"kind": "incident", "id": "INC-1"})
    assert exc.value.status == 400


def test_date_window_keeps_precision_and_filters(w):
    data, _ = build(w, date_from="2024-03-12", date_to="2024-03-13")
    rows = data["chronology"]["rows"]
    assert [r["date_label"] for r in rows] == [w["e1"].date_label, w["eh"].date_label]
    assert rows[0]["precision"] == "Day"
    assert any("2024-03-12" in f for f in data["filters"])
    with pytest.raises(AnalysisError):
        build(w, date_from="2024-03-14", date_to="2024-03-01")
    with pytest.raises(AnalysisError):
        build(w, date_from="12/03/2024")


def test_month_precision_is_never_turned_into_a_day(w):
    e = w["e2"]
    e.precision = "month"
    e.date_start = date(2024, 3, 1)
    e.save()
    data, _ = build(w)
    row = next(r for r in data["chronology"]["rows"] if r["description"] == "Crane hire cancelled")
    assert row["precision"] == "Month only" and "1" not in row["date_label"].split()[0]


def test_inputs_sha256_is_deterministic_and_tracks_revisions(w):
    a, _ = build(w, kind="relationship", scope={"kind": "incident", "id": "INC-1"}, binder_edition_id=w["ed1"].id)
    b, _ = build(w, kind="relationship", scope={"kind": "incident", "id": "INC-1"}, binder_edition_id=w["ed1"].id)
    assert a["revisions"]["inputs_sha256"] == b["revisions"]["inputs_sha256"]
    a2 = {k: v for k, v in a.items() if k != "frozen_at"}
    b2 = {k: v for k, v in b.items() if k != "frozen_at"}
    assert snapshots.canonical(a2) == snapshots.canonical(b2)
    kinds = {r["kind"] for r in a["revisions"]["records"]}
    assert {"event", "event_relation", "incident", "anchor"} <= kinds
    rel = w["ok_rel"]
    rel.revision += 1
    rel.save()
    c, _ = build(w, kind="relationship", scope={"kind": "incident", "id": "INC-1"}, binder_edition_id=w["ed1"].id)
    assert c["revisions"]["inputs_sha256"] != a["revisions"]["inputs_sha256"]


def test_snapshot_shape(w):
    data, _ = build(w, kind="chronology", binder_edition_id=w["ed1"].id)
    assert data["format"] == "case-organizer.analysis-snapshot/1"
    assert data["proceeding"] == {"code": "C1", "title": "Test case C1"}
    assert data["scope"] == "Allegation A12: Contractor told to stop work"
    assert data["legend"] and data["notice"] and isinstance(data["filters"], list)
    s = data["sources"][0]
    assert set(s) == {"ref", "evidence_label", "case_labels", "title", "version", "page_start", "page_end", "quote",
                      "paper", "paper_missing"}
    assert len(s["quote"]) <= snapshots.QUOTE_LIMIT


@pytest.mark.parametrize(("kind", "marker"), [
    ("chronology", "Stop-work instruction given on site"),
    ("relationship", "Stop-work instruction given on site"),
    ("matrix", "The site manager ordered a stop."),
    ("proof", M_STEP),
    ("worksheet", M_STEP),
])
def test_withdrawn_source_hides_derived_text(w, kind, marker):
    assert marker in raw(build(w, kind=kind)[0])
    UseGrant.objects.filter(proceeding=w["c1"], acquisition__evidence_item=w["a42"].version.evidence_item).update(
        status=UseGrant.Status.REVOKED,
    )
    for _ in range(2):
        assert marker not in raw(build(w, kind=kind)[0])


def test_worksheet_hides_unknown_date_prompt_on_withdrawn_account(w):
    event = w["e1"]
    event.precision = "unknown"
    event.date_start = None
    event.save()
    assert event.description in raw(build(w, kind="worksheet")[0])

    UseGrant.objects.filter(proceeding=w["c1"], acquisition__evidence_item=w["v42"].evidence_item).update(
        status=UseGrant.Status.REVOKED,
    )
    assert event.description not in raw(build(w, kind="worksheet")[0])


def _paragraph_source(w):
    from caseorg_core.cases.models import PleadingParagraph, PleadingVersion
    from caseorg_legal.register.models import DocumentFamilyVersion

    from .test_link_targets import _family

    pleading = PleadingVersion.objects.create(
        proceeding=w["c1"], author=w["a12"].advanced_by, doc_type="nocc", title="Synthetic pleading",
    )
    paragraph = PleadingParagraph.objects.create(version=pleading, label="7", order=1, text="Synthetic ¶ 7")
    family = _family(w["c1"], w["user"], pleading.title)
    DocumentFamilyVersion.objects.create(
        family=family, version_number=1, pleading_version=pleading, document_version=w["a43"].version,
        created_by=w["user"],
    )
    return paragraph


def test_shareable_matrix_omits_pleading_text_and_position_on_privileged_source(w):
    from .models import PropositionPosition

    paragraph = _paragraph_source(w)
    marker = "Synthetic proposition from paragraph seven"
    prop = FactualProposition.objects.create(
        proceeding=w["c1"], local_id="P3", paragraph=paragraph, text=marker, created_by=w["user"],
    )
    ElementProposition.objects.create(claim=w["a12"], proposition=prop, created_by=w["user"])
    other = FactualProposition.objects.create(
        proceeding=w["c1"], local_id="P4", text="Independent fact", created_by=w["user"],
    )
    ElementProposition.objects.create(claim=w["a12"], proposition=other, created_by=w["user"])
    PropositionPosition.objects.create(
        proposition=other, party=w["a12"].advanced_by, paragraph=paragraph, stance="admit", created_by=w["user"],
    )
    before, _ = build(w, kind="matrix", audience="shareable")
    assert marker in raw(before) and "Pat Lee" in raw(before)
    PrivilegeAssessment.objects.create(
        item=w["a43"].version.evidence_item, state="asserted", reviewer=w["user"], reviewed_at=timezone.now(),
    )
    shared, _ = build(w, kind="matrix", audience="shareable")
    assert marker not in raw(shared) and "Pat Lee" not in raw(shared)
    private, _ = build(w, kind="matrix")
    assert marker in raw(private) and "Pat Lee" in raw(private)
