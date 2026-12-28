"""Synthetic binder data: the EV-0042 worked example, exactly.

EV-0042 (a five-page email PDF) is used in three proceedings:
- C1, alias C1-D017. Binder "Trial record": edition 1 puts PDF pages 1–5 on
  volume 2, tab 7, leaves 139–143 (page 5 = leaf 143); edition 2 on leaves
  153–157 (page 5 = leaf 157). Both editions are frozen.
- C2, alias C2-R009. Binder edition 1, volume 1, tab 12, leaves 84–88 (page 5 = leaf 88).
- C3, alias C3-D026. No paper placement.

Each tab prints its own page numbers 1..n, so printed labels repeat across
tabs and editions and exercise ambiguity. Only synthetic items are touched.
"""

from django.db import transaction
from django.db.models import Q

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope
from caseorg_core.documents.models import EvidenceItem

from . import services
from .models import Binder, BinderEdition, BinderLeaf, CaseAlias, ChatExhibit, CourtExhibit

ALIASES = [
    ("C1", "EV-0042", "C1-D017", "D", "Plaintiff's list of documents"),
    ("C1", "EV-0043", "C1-D018", "D", "Plaintiff's list of documents"),
    ("C2", "EV-0042", "C2-R009", "R", "Defendant's list of documents"),
    ("C3", "EV-0042", "C3-D026", "D", "Plaintiff's list of documents"),
]

S, COVER, INSERT = BinderLeaf.Kind.SOURCE, BinderLeaf.Kind.COVER, BinderLeaf.Kind.INSERT


def _layout(ev42, ev43, *, tab6_cover, tab7_cover, insert=None):
    """Leaf rows for C1 volume 2. tab 6: EV-0043 pp. 1–2; tab 7: EV-0042 pp. 1–5."""
    rows = [
        dict(volume=2, tab="6", leaf_start=tab6_cover, kind=COVER, note="Tab 6 divider"),
        dict(volume=2, tab="6", leaf_start=tab6_cover + 1, leaf_end=tab6_cover + 2, version=ev43, page_start=1,
             printed_label="1"),
    ]
    if insert:
        rows.append(dict(volume=2, tab="6", leaf_start=insert, kind=INSERT,
                         note="Inserted: counsel's note on missing receipt copy"))
    rows += [
        dict(volume=2, tab="7", leaf_start=tab7_cover, kind=COVER, note="Tab 7 divider"),
        dict(volume=2, tab="7", leaf_start=tab7_cover + 1, leaf_end=tab7_cover + 5, version=ev42, page_start=1,
             printed_label="1"),
    ]
    return rows


@transaction.atomic
def seed(user) -> list[str]:
    try:
        c1, c2, c3 = (Proceeding.objects.get(code=c) for c in ("C1", "C2", "C3"))
        ev42_c1 = EvidenceItem.objects.get(proceeding=c1, label="EV-0042", is_synthetic=True)
        ev42_c2 = EvidenceItem.objects.get(proceeding=c2, label="EV-0042", is_synthetic=True)
        ev42_c3 = EvidenceItem.objects.get(proceeding=c3, label="EV-0042", is_synthetic=True)
        ev43 = EvidenceItem.objects.get(proceeding=c1, label="EV-0043", is_synthetic=True)
    except (Proceeding.DoesNotExist, EvidenceItem.DoesNotExist):
        return ["binders: synthetic EV-0042/EV-0043 not found; skipped"]
    out = []
    procs = {"C1": c1, "C2": c2, "C3": c3}
    items = {
        ("C1", "EV-0042"): ev42_c1,
        ("C2", "EV-0042"): ev42_c2,
        ("C3", "EV-0042"): ev42_c3,
        ("C1", "EV-0043"): ev43,
    }

    for code, label, alias, namespace, issuer in ALIASES:
        proceeding, item = procs[code], items[(code, label)]
        if not scope.visible_items(proceeding).filter(pk=item.pk).exists():
            continue
        CaseAlias.objects.get_or_create(
            proceeding=proceeding, label=alias,
            defaults={"evidence_item": item, "namespace": namespace, "issuer": issuer},
        )
    out.append("binders: aliases C1-D017, C2-R009, C3-D026 for EV-0042 (and C1-D018 for EV-0043)")

    def version(proceeding, item):
        return scope.visible_versions(proceeding, item).order_by("number").first()

    # ---- C1 "Trial record", two frozen editions
    if not Binder.objects.filter(proceeding=c1, title="Trial record").exists():
        binder = Binder.objects.create(
            proceeding=c1, title="Trial record", purpose="Documents for the trial of the claim (synthetic)",
            hearing="Trial, synthetic hearing date", created_by=user,
        )
        v42, v43 = version(c1, ev42_c1), version(c1, ev43)
        for number, layout in (
            (1, _layout(v42, v43, tab6_cover=135, tab7_cover=138)),
            (2, _layout(v42, v43, tab6_cover=148, tab7_cover=152, insert=151)),
        ):
            edition = BinderEdition.objects.create(binder=binder, number=number,
                                                   print_settings={"paper": "letter", "duplex": False})
            _fill(edition, layout, c1, page5_on_leaf=143 if number == 1 else 157)
            services.freeze(edition, user)
        out.append("binders: C1 Trial record ed. 1 (EV-0042 p.5 = vol 2 tab 7 leaf 143) and ed. 2 (leaf 157), frozen")

    # ---- C2 single frozen edition
    if not Binder.objects.filter(proceeding=c2, title="Application record").exists():
        binder = Binder.objects.create(
            proceeding=c2, title="Application record", purpose="Summary trial application (synthetic)",
            hearing="Summary trial application, synthetic date", created_by=user,
        )
        edition = BinderEdition.objects.create(binder=binder, number=1)
        v42 = version(c2, ev42_c2)
        _fill(edition, [
            dict(volume=1, tab="12", leaf_start=83, kind=COVER, note="Tab 12 divider"),
            dict(volume=1, tab="12", leaf_start=84, leaf_end=88, version=v42, page_start=1, printed_label="1"),
        ], c2, page5_on_leaf=88)
        services.freeze(edition, user)
        out.append("binders: C2 Application record ed. 1 (EV-0042 p.5 = vol 1 tab 12 leaf 88), frozen")

    # ---- C1 court exhibit (kept separate from working labels)
    CourtExhibit.objects.get_or_create(
        proceeding=c1, hearing="Trial, synthetic hearing date", designation="Exhibit 12",
        defaults={"evidence_item": ev42_c1, "version": version(c1, ev42_c1), "status": CourtExhibit.Status.MARKED},
    )
    out.append("binders: C3 has no paper placement for EV-0042")
    return out


def _fill(edition, layout, proceeding, page5_on_leaf):
    for row in layout:
        services.add_leaves(edition, proceeding=proceeding, **row)
    leaf = edition.leaves.get(leaf=page5_on_leaf)
    # The cited passage sits on PDF page 5.
    services.add_placement(edition, leaf, version=leaf.version, page_start=5, proceeding=proceeding)


@transaction.atomic
def remove_synthetic() -> int:
    """Delete binders of synthetic proceedings, and aliases/exhibits of synthetic proceedings or items.

    A binder in a real proceeding is never deleted here; if it maps a synthetic
    item, deleting that item is refused by the database (PROTECT) instead.
    """
    synthetic_items = EvidenceItem.objects.filter(is_synthetic=True)
    binders = list(Binder.objects.filter(proceeding__is_synthetic=True))
    count = services.purge_binders(binders) if binders else 0
    aliases = CaseAlias.objects.filter(proceeding__is_synthetic=True) | CaseAlias.objects.filter(
        evidence_item__in=synthetic_items
    )
    count += aliases.count()
    aliases.delete()
    exhibits = CourtExhibit.objects.filter(proceeding__is_synthetic=True) | CourtExhibit.objects.filter(
        evidence_item__in=synthetic_items
    )
    count += exhibits.count()
    exhibits.delete()
    # Exhibit copies of chats: the record goes with its demo case or its synthetic PDF or source chat.
    copies = ChatExhibit.objects.filter(
        Q(proceeding__is_synthetic=True) | Q(evidence_item__in=synthetic_items)
        | Q(source_rows__source_version__evidence_item__in=synthetic_items))
    copies = ChatExhibit.objects.filter(id__in=copies.values("id"))
    count += copies.count()
    copies.delete()
    return count
