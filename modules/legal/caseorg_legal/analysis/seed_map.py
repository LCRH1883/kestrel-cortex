"""Synthetic relationship map: incidents, typed event relations with sources and one saved view."""

from __future__ import annotations

from caseorg_legal.arguments.models import EvidenceUse
from caseorg_core.cases.models import Proceeding

from .models import GraphLayoutPosition, GraphView, IncidentEvent
from .seed_common import _date, _incident, _map_event, _relation, _relation_source

# ---------------------------------------------------------------- relationship map
#
# Incidents (each owned by one proceeding):
#   INC-A = C1 INC-1  "Balcony membrane work stopped, May 2024"
#           stop-work event (core), approval-pending event (contributing),
#           materials-left-uncovered event (aftermath)
#   INC-B = C2 INC-1  "Northgate's notice about the renovation, May to July 2024"
#           Northgate's notice (core), Lee forwards the May 3 email (contributing),
#           consultant-referral report (context)
#   INC-C = C1 INC-2  "Water staining reported in the unit below, June 2024"
#           staining report (core), restoration visit (aftermath)
#
# Shared-source path (eligible with C1 + compare C2, union mode):
#   incident:INC-A <- approval-pending event (C1+C2) <- anchor EV-0042 p.5 -> forwarded-email event (C2) -> incident:INC-B
#   Both DESCRIBES edges are EventAccounts citing the same EV-0042 p.5 anchor, which is
#   permitted in C1, C2 and C3.
#
# RESTRICTED BRIDGE: the only link between INC-C and INC-B is the
#   EV-0901 p.1 region anchor (council minutes, permitted in C3 only), cited by two
#   EventAccounts: on the staining report (C1, INC-C) and on the consultant-referral
#   report (C2, INC-B), both with source_text BRIDGE_SOURCE_TEXT. Neither account is
#   visible in C1 or C2, so no INC-C -> INC-B path is eligible from C1 with compare C2.
#   INC-C and INC-B events deliberately have no party roles, claim links or relations to
#   other incidents' events, so no other route of four hops or fewer exists.
#
# Event relations (all "this case only" = C1), besides the two chronology relations:
#   CAUSES          stop -> materials uncovered; proponent Lee; supported by EV-0043 p.2
#   CONTRIBUTED_TO  approval pending -> stop; proponent Lee; disputed; EV-0042 p.5 supports,
#                   the C1 P2 evidence use (EV-0043 p.2) challenges
#   ALTERNATIVE_EXPLANATION  contractor asked to pause -> stop; proponent Northgate; disputed
#   PRECEDES        staining report -> restoration visit (timeline only)
#
# Saved view: "INC-A and INC-B" for the seeding user in C1, with two pinned positions.

INC_A = ("INC-1", "Balcony membrane work stopped, May 2024",
         "Events around the stop-work instruction on the balcony membrane. Grouped for review; "
         "what caused the stoppage is disputed.")
INC_B = ("INC-1", "Northgate's notice about the renovation, May to July 2024",
         "Events leading to and following Northgate's notice that renovation work had started. "
         "Grouped for review only.")
INC_C = ("INC-2", "Water staining reported in the unit below, June 2024",
         "Report of water staining below the balcony and the visit that followed. Grouped for review only.")
VIEW_NAME = "INC-A and INC-B"
BRIDGE_SOURCE_TEXT = "Council minutes, item 4 (EV-0901 p. 1)"

STOP_PREFIX = "Northgate's site manager told"
PENDING_PREFIX = "Northgate's email confirms the approval request is still pending"


def seed_relationship_map(user) -> list[str]:
    try:
        from caseorg_core.chronology.models import Event, EventAccount, EventRelation, Precision, RelationSource
        from caseorg_core.chronology.seed import EV0901_REGION, _account, ev0043_anchor
        from caseorg_core.citations.models import Anchor
        from caseorg_core.citations.seed import ev0042_anchor
    except ImportError:
        return ["analysis map: chronology missing; skipped"]

    procs = {p.code: p for p in Proceeding.objects.filter(code__in=["C1", "C2", "C3"], is_synthetic=True)}
    if not {"C1", "C2"} <= procs.keys():
        return ["analysis map: C1/C2 missing; skipped"]
    c1, c2 = procs["C1"], procs["C2"]
    from caseorg_core.cases.models import Party

    lee = Party.objects.filter(name="Jordan Lee").first()
    northgate = Party.objects.filter(name="Northgate Property Holdings Ltd.").first()
    ev42 = ev0042_anchor()
    ev43 = ev0043_anchor()
    ev901 = Anchor.objects.filter(
        version__evidence_item__label="EV-0901", kind=Anchor.Kind.REGION, description=EV0901_REGION
    ).first()
    stop = Event.objects.filter(is_synthetic=True, description__startswith=STOP_PREFIX).first()
    pending = Event.objects.filter(is_synthetic=True, description__startswith=PENDING_PREFIX).first()
    K, P = Event.Kind, Precision
    AR = EventAccount.Relation
    role = IncidentEvent.Role
    out = []

    # ---- INC-A (C1): reuses the chronology stop-work and approval-pending events.
    uncovered = _map_event(user, [c1], "Membrane materials were left uncovered on the balcony after work stopped.",
                          kind=K.CONTEXT, precision=P.DAY, start=_date(2024, 5, 9))
    pause = _map_event(user, [c1], "The contractor asked to pause the balcony membrane work.",
                      kind=K.CONTEXT, precision=P.MONTH, start=_date(2024, 6, 1))
    _account(pause, user, relation=AR.COMPETING, party=northgate, source_text="Northgate's letter to the contractor",
             wording="Work paused in June 2024 at the contractor's own request.", recorded_on=_date(2024, 9, 2))
    inc_a = _incident(user, c1, INC_A, [
        (stop, role.CORE, ""),
        (pending, role.CONTRIBUTING, "Approval was still undecided when the instruction was given."),
        (uncovered, role.AFTERMATH, ""),
    ])

    # ---- INC-B (C2).
    notice = _map_event(user, [c2], "Northgate sent Lee a notice alleging that renovation work had started "
                                   "without approval.", kind=K.CORE, precision=P.DAY, start=_date(2024, 6, 3))
    forwarded = _map_event(user, [c2], "Lee forwarded Northgate's May 3 email to the contractor and asked it to "
                                      "hold the membrane work.", kind=K.CONTEXT, precision=P.DAY,
                          start=_date(2024, 5, 6))
    if ev42:
        # Same EV-0042 p.5 anchor as the approval-pending event's account: the shared source.
        _account(forwarded, user, relation=AR.CORROBORATING, party=lee,
                 source_text="Forwarded email of May 3, 2024 (EV-0042 p. 5)",
                 wording="Forwarded text: 'The approval request is still pending.'", recorded_on=_date(2024, 5, 6),
                 anchor=ev42)
    referral = _map_event(user, [c2], "Northgate was told that the balcony membrane complaint had gone to "
                                     "Harbourview's envelope consultant.", kind=K.CONTEXT, precision=P.MONTH,
                         start=_date(2024, 7, 1))
    inc_b = _incident(user, c2, INC_B, [
        (notice, role.CORE, ""),
        (forwarded, role.CONTRIBUTING, ""),
        (referral, role.CONTEXT, ""),
    ])

    # ---- INC-C (C1). Isolated except for the restricted bridge.
    staining = _map_event(user, [c1], "The owner of the unit below reported water staining on the ceiling under "
                                     "the balcony.", kind=K.CORE, precision=P.DAY, start=_date(2024, 6, 12))
    restoration = _map_event(user, [c1], "A restoration contractor attended the unit below to dry the ceiling.",
                            kind=K.CONTEXT, precision=P.DAY, start=_date(2024, 6, 20))
    inc_c = _incident(user, c1, INC_C, [
        (staining, role.CORE, ""),
        (restoration, role.AFTERMATH, ""),
    ])
    if ev901:
        # THE RESTRICTED BRIDGE: EV-0901 is permitted in C3 only.
        for event in (staining, referral):
            _account(event, user, relation=AR.CORROBORATING, source_text=BRIDGE_SOURCE_TEXT,
                     wording="The council discussed the balcony membrane complaint and referred it to the "
                             "envelope consultant.", anchor=ev901)
    out.append(f"analysis map: incidents C1 {inc_a.local_id}, C2 {inc_b.local_id}, C1 {inc_c.local_id}")

    # ---- Event relations (relationship-map fields).
    RK, RD, RS = EventRelation.Kind, EventRelation.DisputeState, RelationSource.Direction
    causes = _relation(user, c1, stop, uncovered, RK.CAUSES,
                       "Lee says the materials were left exposed because the work was stopped.", proponent=lee)
    _relation_source(user, causes, RS.SUPPORTS, "Materials were signed for on site the day work stopped.",
                     anchor=ev43)
    contributed = _relation(user, c1, pending, stop, RK.CONTRIBUTED_TO,
                            "Lee says the instruction was given because approval had not been decided.",
                            proponent=lee, dispute_state=RD.DISPUTED)
    _relation_source(user, contributed, RS.SUPPORTS, "Northgate's own email: the request was still pending.",
                     anchor=ev42)
    p2_use = EvidenceUse.objects.filter(proceeding=c1, proposition__local_id="P2", anchor=ev43).first() if ev43 else None
    _relation_source(user, contributed, RS.CHALLENGES,
                     "Northgate relies on the supervisor's signature to say the contractor controlled the site.",
                     use=p2_use)
    _relation(user, c1, pause, stop, RK.ALTERNATIVE_EXPLANATION,
              "Northgate says the work paused at the contractor's request, not on any instruction.",
              proponent=northgate, dispute_state=RD.DISPUTED)
    _relation(user, c1, staining, restoration, RK.PRECEDES, "The visit followed the report (order in time only).")
    out.append("analysis map: causes, contributed-to (disputed), alternative explanation and precedes relations")

    # ---- Saved view for the seeding user.
    view, _ = GraphView.objects.get_or_create(owner=user, proceeding=c1, name=VIEW_NAME)
    view.config = {"roots": [f"incident:{inc_a.id}", f"incident:{inc_b.id}"], "compare": ["C2"],
                   "mode": "union", "depth": 2}
    view.save(update_fields=["config"])
    for node_id, x, y in ((f"incident:{inc_a.id}", -240.0, 0.0), (f"incident:{inc_b.id}", 240.0, 0.0)):
        GraphLayoutPosition.objects.get_or_create(view=view, node_id=node_id, defaults={"x": x, "y": y})
    out.append(f"analysis map: saved view '{VIEW_NAME}' (id {view.id}) with two pinned positions")
    return out
