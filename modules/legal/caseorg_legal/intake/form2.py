"""A Word guide laid out as a Response to Civil Claim (Form 2) or Response to Counterclaim (Form 4).

Built from the answers recorded in the app: Division 1 lists the served pleading's fact paragraphs by answer,
Part 2 lists its relief by answer. Everything the user still has to write is bracketed; the checklist at the
end lists what is unanswered. As with Form 1, the prescribed wording of the form is not reproduced.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH

from caseorg_core.cases.models import PartyAddress, ProceedingParty
from caseorg_core.cases.roles import standing
from caseorg_core.drafts import wordfile
from caseorg_legal.register.models import ResponseMatch
from caseorg_legal.relief.models import ReliefResponse

from .content import DEFENDANT_ROLES, PLAINTIFF_ROLES, Gap, Party, _parties
from .form1 import _centred, _guide, _placeholder, _style_names
from caseorg_legal.register.models import DocumentFamily

from .response import answers_for

FACT_HEADINGS = (
    (ResponseMatch.Stance.ADMITS, "admitted"),
    (ResponseMatch.Stance.DENIES, "denied"),
    (ResponseMatch.Stance.NO_KNOWLEDGE, "outside the knowledge of the responding parties"),
)
RELIEF_HEADINGS = (
    (ReliefResponse.Stance.CONSENTS, "consent to"),
    (ReliefResponse.Stance.OPPOSES, "oppose"),
    (ReliefResponse.Stance.NO_POSITION, "take no position on"),
)


@dataclass
class Form2Content:
    court: str
    registry: str
    file_number: str
    answers_label: str
    plaintiffs: list[Party]
    defendants: list[Party]
    responding: list[str]
    facts: dict[str, list[str]]
    relief: dict[str, tuple[list[str], list[str]]]  # stance -> (Part 2 paragraph labels, other items)
    service_addresses: list[str]
    gaps: list[str] = field(default_factory=list)


def label_list(labels: list[str]) -> str:
    """['1', '2', '3', '5', '7(a)'] -> '1–3, 5 and 7(a)'."""
    out: list[str] = []
    run: list[int] = []

    def flush():
        if run:
            out.append(f"{run[0]}–{run[-1]}" if len(run) > 2 else ", ".join(map(str, run)))
            run.clear()

    for label in labels:
        if label.isdigit() and run and int(label) == run[-1] + 1:
            run.append(int(label))
        elif label.isdigit():
            flush()
            run.append(int(label))
        else:
            flush()
            out.append(label)
    flush()
    parts = ", ".join(out).split(", ")
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"


def _service(parties: list[ProceedingParty], proceeding, gaps: list[str]) -> list[str]:
    out = []
    for pp in parties:
        addr = (
            PartyAddress.objects.filter(party=pp.party, kind=PartyAddress.Kind.SERVICE, proceeding=proceeding).first()
            or PartyAddress.objects.filter(party=pp.party, kind=PartyAddress.Kind.SERVICE, proceeding__isnull=True).first()
        )
        if addr is None:
            gaps.append(Gap(f"No address for service for {pp.party.name} (People → Parties & groups → Addresses).", f"case/parties?party={pp.id}"))
            continue
        line = ", ".join(x for x in (addr.line1, addr.line2, addr.city, addr.region, addr.postal_code, addr.country) if x)
        out.append(f"{pp.party.name}: {line}")
    return out


def gather_response(proceeding, family: DocumentFamily, parties: list[ProceedingParty]) -> Form2Content:
    answers = answers_for(proceeding.id, family, parties)
    named = standing(parties)  # the answers stay with the party they were recorded for
    gaps: list[str] = []
    facts: dict[str, list[str]] = {s: [] for s, _ in FACT_HEADINGS}
    unanswered, mixed = [], []
    for p in answers["paragraphs"]:
        if p["kind"] != "facts":
            continue
        if p["stance"] == "mixed":
            mixed.append(p["label"])
        elif p["stance"] in facts:
            facts[p["stance"]].append(p["label"])
        else:
            unanswered.append(p["label"])
    if not answers["paragraphs"]:
        gaps.append(Gap("The served pleading's paragraphs aren't recorded: open it in Case documents and find its paragraphs.", f"documents/{family.id}"))
    if unanswered:
        gaps.append(Gap(f"Part 1 paragraphs not answered yet: {label_list(unanswered)}.", "answers"))
    if mixed:
        gaps.append(Gap(f"The responding parties answer differently to paragraphs {label_list(mixed)}: answer them the same way or file separate responses.", "answers"))

    relief: dict[str, tuple[list[str], list[str]]] = {s: ([], []) for s, _ in RELIEF_HEADINGS}
    relief_open = []
    for r in answers["relief"]:
        if r["stance"] in relief:
            labels, others = relief[r["stance"]]
            if r["paragraph"]:
                labels.append(r["paragraph"])
            else:
                others.append(f"“{r['wording'][:120]}”")
        else:
            relief_open.append(r["local_id"])
    if not answers["relief"]:
        gaps.append(Gap("No relief recorded from the served pleading: take it from its Part 2 in the answers.", "answers"))
    if relief_open:
        gaps.append(Gap(f"Relief not answered yet: {', '.join(relief_open)}.", "answers"))

    return Form2Content(
        court=proceeding.court or "Supreme Court of British Columbia",
        registry=proceeding.registry,
        file_number=proceeding.court_file_number,
        answers_label=family.display_label,
        plaintiffs=_parties(proceeding, PLAINTIFF_ROLES),
        defendants=_parties(proceeding, DEFENDANT_ROLES),
        responding=[p.party.name for p in named],
        facts=facts,
        relief=relief,
        service_addresses=_service(named, proceeding, gaps),
        gaps=gaps,
    )


def build(title: str, c: Form2Content) -> wordfile.DocxBuilt:
    document = docx.Document()
    props = document.core_properties
    props.title = title[:250]
    props.author = ""
    props.last_modified_by = ""
    props.comments = "Private working draft (Case Organizer)"

    right = document.add_paragraph()
    right.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    right.add_run(f"No. {c.file_number or '__________'}\n{c.registry or '__________'} Registry")
    _centred(document, f"In the {c.court}", bold=True)
    _centred(document, "Between")
    for name in _style_names(c.plaintiffs, "plaintiff"):
        _centred(document, name)
    _centred(document, "Plaintiff" if len(c.plaintiffs) <= 1 else "Plaintiffs")
    _centred(document, "and")
    for name in _style_names(c.defendants, "defendant"):
        _centred(document, name)
    _centred(document, "Defendant" if len(c.defendants) <= 1 else "Defendants")
    document.add_heading(title, level=1)
    who = ", ".join(c.responding) or "[responding parties]"
    document.add_paragraph(f"Filed by: {who}")
    _guide(document, f"answers {c.answers_label or 'the notice of civil claim'}; built from the answers recorded in the case.")

    document.add_heading("Part 1: Response to the facts", level=2)
    document.add_heading("Division 1 – Response to facts", level=3)
    n = 1
    for stance, words in FACT_HEADINGS:
        labels = c.facts.get(stance, [])
        if labels:
            word = "paragraph" if len(labels) == 1 else "paragraphs"
            document.add_paragraph(f"{n}. The facts in {word} {label_list(labels)} of Part 1 are {words}.")
            n += 1
    if n == 1:
        _placeholder(document, "Answer the fact paragraphs in the app (Overview → Answer the claim), then rebuild.")
    document.add_heading("Division 2 – The responding parties' version of the facts", level=3)
    _placeholder(document, "Where facts are denied or outside knowledge, the responding parties' version, one fact per paragraph.")
    document.add_heading("Division 3 – Additional facts", level=3)
    _placeholder(document, "Other material facts the responding parties rely on.")

    document.add_heading("Part 2: Response to relief sought", level=2)
    n = 1
    for stance, words in RELIEF_HEADINGS:
        labels, others = c.relief.get(stance, ([], []))
        refs = []
        if labels:
            refs.append(f"{'paragraph' if len(labels) == 1 else 'paragraphs'} {label_list(labels)} of Part 2")
        refs += others
        if refs:
            document.add_paragraph(f"{n}. The responding parties {words} the relief sought in {'; '.join(refs)}.")
            n += 1
    if n == 1:
        _placeholder(document, "Answer each item of relief in the app, then rebuild.")

    document.add_heading("Part 3: Legal basis", level=2)
    _placeholder(document, "The legal basis for the response, and any defences.")
    _guide(document, "defences and a counterclaim are recorded as our own claims in the app.")

    document.add_paragraph("")
    if c.service_addresses:
        for a in c.service_addresses:
            document.add_paragraph(f"Address for service: {a}")
    else:
        document.add_paragraph("Address for service: [address]")
    document.add_paragraph("Fax number address for service (if any): [ ]")
    document.add_paragraph("E-mail address for service (if any): [ ]")
    document.add_paragraph("Date: [ ]")
    document.add_paragraph("Signature of [ ] party [ ] lawyer for the responding parties: ____________________")
    _placeholder(document, "Add the remaining parts of the form as prescribed.")

    document.add_heading("Checklist before filing (remove this section)", level=2)
    if c.gaps:
        for g in c.gaps:
            document.add_paragraph(g, style="List Bullet")
    else:
        document.add_paragraph("Every paragraph and relief item is answered. Write the bracketed parts and remove the guide notes.")

    buf = io.BytesIO()
    document.save(buf)
    data = buf.getvalue()
    return wordfile.DocxBuilt(data=data, text=wordfile.extract_text(data))
