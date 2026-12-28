"""Current, source-linked matching targets for one proceeding and pleading branch."""

import hashlib
import json
from collections import defaultdict

from django.db.models import F, Prefetch, Q

from caseorg_core.cases.api import ParagraphRefSerializer, ProceedingPartySerializer
from caseorg_core.cases.models import ClaimIssue, ClaimParty, PartyIdentifier, PleadingVersion, ProceedingParty
from caseorg_core.cases.parties import covered_by_links
from caseorg_core.cases.roles import kept_roles
from caseorg_core.documents import scope
from caseorg_core.sync.identity import uuid_for
from caseorg_legal.register.models import (
    DocumentFamily,
    ParagraphAnchor,
    ParagraphFactLink,
    ResponseMatch,
)
from caseorg_legal.register.claim_paragraphs import claim_paragraph_links
from caseorg_legal.register.operative import standing_in
from caseorg_legal.register.visibility import (
    current_pleading_versions,
    permitted_pleading_paragraphs,
    visible_legacy_pleadings,
)

from ..models import ElementProposition, PropositionPosition, ReviewStatus
from .link_target_answers import answering_paragraphs, same_branch
from .link_target_features import matching_target

_LEGACY_TYPES = {
    DocumentFamily.Branch.MAIN: (PleadingVersion.DocType.NOTICE_OF_CIVIL_CLAIM,
                                 PleadingVersion.DocType.RESPONSE_TO_CIVIL_CLAIM, PleadingVersion.DocType.REPLY),
    DocumentFamily.Branch.COUNTERCLAIM: (PleadingVersion.DocType.COUNTERCLAIM,
                                         PleadingVersion.DocType.RESPONSE_TO_COUNTERCLAIM),
    DocumentFamily.Branch.PETITION: (PleadingVersion.DocType.PETITION, PleadingVersion.DocType.RESPONSE_TO_PETITION),
}
_LEGACY_BRANCH = {doc_type: branch for branch, types in _LEGACY_TYPES.items() for doc_type in types}


def _identity(obj):
    return uuid_for(obj) if obj is not None else None


class _Pleadings:
    def __init__(self, proceeding, branch, *, standing=None):
        self.proceeding = proceeding
        self.branch = branch
        self.standing = standing_in(proceeding) if standing is None else standing
        self.versions = current_pleading_versions(proceeding, standing=self.standing)
        self.every_branch = self.versions
        if branch is not None:
            self.versions = self.versions.filter(family__branch=branch)
        self.paragraphs = permitted_pleading_paragraphs(proceeding, self.versions).filter(
            kind=ParagraphAnchor.Kind.PARAGRAPH,
        )
        self.related = self.paragraphs.select_related(
            "family_version__family__doc_type", "family_version__document_version__evidence_item", "anchor",
        )

    def legacy(self, paragraph_ids):
        paragraphs = visible_legacy_pleadings(
            self.proceeding, paragraph_ids, versions=self.versions, paragraphs=self.paragraphs,
        ).filter(version__status=PleadingVersion.Status.FILED, version__superseded_by__isnull=True)
        if self.branch is not None:
            paragraphs = paragraphs.filter(version__doc_type__in=_LEGACY_TYPES.get(self.branch, ()))
        return paragraphs.select_related("version")

    def sources(self, ids):
        sources = {
            paragraph.id: {**ParagraphRefSerializer(paragraph).data, "kind": "legacy", "identity": _identity(paragraph)}
            for paragraph in self.legacy(ids)
        }
        for paragraph in self.related.filter(pleading_paragraph_id__in=sources).order_by("id"):
            if sources[paragraph.pleading_paragraph_id]["kind"] == "legacy":
                sources[paragraph.pleading_paragraph_id] = _register_source(paragraph)
        return sources

    def fact_sources(self, proposition_ids):
        """{fact id: current paragraphs it was carried to when its pleading was amended}, in document order."""
        links = defaultdict(list)
        for link in ParagraphFactLink.objects.filter(
            proposition_id__in=proposition_ids, paragraph__in=self.paragraphs,
        ).order_by("paragraph__family_version_id", "paragraph__order", "id"):
            links[link.proposition_id].append(link.paragraph_id)
        rows = {row.id: row for row in self.related.filter(id__in={pk for ids in links.values() for pk in ids})}
        return {fact: [_register_source(rows[pk]) for pk in ids] for fact, ids in links.items()}

    def fact_branches(self, proposition_id):
        return set(self.paragraphs.filter(fact_links__proposition_id=proposition_id).order_by().values_list(
            "family_version__family__branch", flat=True,
        ).distinct())

    def legacy_branches(self, ids):
        return {
            _LEGACY_BRANCH[doc_type]
            for doc_type in self.legacy(ids).order_by().values_list("version__doc_type", flat=True).distinct()
            if doc_type in _LEGACY_BRANCH
        }


def _claim_branches(claim, legacy_links, pleadings):
    branches = set(claim_paragraph_links(claim, paragraphs=pleadings.paragraphs).order_by().values_list(
        "paragraph__family_version__family__branch", flat=True,
    ).distinct())
    branches.update(pleadings.legacy_branches(link.paragraph_id for link in legacy_links))
    return branches


def claim_branches(claim, legacy_links=None):
    """Find the branches with permitted operative sources directly linked to the claim."""
    if legacy_links is None:
        legacy_links = _claim_inputs(claim)[0]
    return _claim_branches(claim, legacy_links, _Pleadings(claim.proceeding, None))


def _target_branch(claim, legacy_links, selected_proposition, requested, pleadings):
    """Use operative source links, with a located proposition resolving mixed claims."""
    branches = _claim_branches(claim, legacy_links, pleadings)
    if selected_proposition and selected_proposition.paragraph_id:
        branches_for_proposition = pleadings.legacy_branches(
            [selected_proposition.paragraph_id]
        ) or pleadings.fact_branches(selected_proposition.id)
    else:
        branches_for_proposition = set()
    eligible = branches or branches_for_proposition
    if branches and branches_for_proposition:
        eligible = branches & branches_for_proposition
        if not eligible:
            return None, False
    if requested is not None:
        branch = None
        if requested in DocumentFamily.Branch.values and (not eligible or requested in eligible):
            branch = requested
    elif len(eligible) == 1:
        branch = next(iter(eligible))
    else:
        branch = None if eligible else DocumentFamily.Branch.MAIN
    return branch, len(branches) > 1


def _register_source(paragraph, *, in_force=True):
    version = paragraph.family_version
    document = version.document_version
    family = version.family
    return {
        "kind": "register",
        "id": paragraph.id,
        "identity": _identity(paragraph),
        "family_id": family.id,
        "family_title": family.display_label,
        "branch": family.branch,
        "version_id": version.id,
        "version_number": version.version_number,
        "version_title": version.title or family.display_label,
        "version_status": version.status,
        "is_current": in_force or version.is_current,
        "doc_type": family.doc_type.name,
        "filed_on": version.meaningful_date.isoformat() if version.meaningful_date else None,
        "part": paragraph.part,
        "label": paragraph.label,
        "legacy_paragraph_id": paragraph.pleading_paragraph_id,
        "source_label": paragraph.source_label,
        "order": paragraph.order,
        "text": paragraph.text,
        "corrected_text": paragraph.corrected_text or None,
        "page": paragraph.page,
        "page_end": paragraph.page_end,
        "anchor_id": paragraph.anchor_id,
        "anchor_identity": _identity(paragraph.anchor),
        "evidence_label": document.evidence_item.label if document else None,
        "evidence_version": document.number if document else None,
    }


def _party(party):
    return {**ProceedingPartySerializer(party).data, "identity": _identity(party)}


def name_the_kept(parties):
    """Party rows read for a merged person's own role show the person kept (``cases.roles``), ids included."""
    kept = kept_roles(ProceedingParty.objects.filter(pk__in={party["id"] for party in parties}))
    for party in parties:
        if role := kept.get(party["id"]):
            party.update(_party(role) if "identity" in party else ProceedingPartySerializer(role).data)


def _position(position, sources):
    return {
        "id": position.id,
        "party": _party(position.party),
        "stance": position.stance,
        "stance_label": position.get_stance_display(),
        "summary": position.summary,
        "paragraph": sources.get(position.paragraph_id),
    }


def _register_positions(claim, sources, pleadings, *, include_earlier=False):
    matches = ResponseMatch.objects.filter(
        source_paragraph__in=pleadings.paragraphs,
        responding_party__proceeding_id=claim.proceeding_id,
    ).filter(
        Q(target_claim=claim) | Q(target_claim__isnull=True, source_paragraph_id__in=sources),
        Q(responding_paragraph__isnull=True) | Q(
            responding_paragraph__in=permitted_pleading_paragraphs(pleadings.proceeding),
            responding_paragraph__kind=ParagraphAnchor.Kind.PARAGRAPH,
        ) & same_branch(),
    ).select_related(
        "responding_party__party",
        "source_paragraph__family_version__family__doc_type",
        "source_paragraph__family_version__document_version__evidence_item", "source_paragraph__anchor",
        "responding_paragraph__family_version__family__doc_type",
        "responding_paragraph__family_version__document_version__evidence_item", "responding_paragraph__anchor",
    )
    matches = list(matches)
    answering = answering_paragraphs(matches, pleadings, include_earlier)
    for match in matches:
        if match.responding_paragraph_id and match.id not in answering:
            continue
        paragraph, amended = answering.get(match.id, (None, None))
        yield {
            "id": match.id,
            "party": _party(match.responding_party),
            "stance": match.stance,
            "stance_label": match.get_stance_display(),
            "summary": match.summary,
            "qualification_text": match.qualification_text,
            "basis_kind": match.basis_kind,
            "rule_reference": match.rule_reference,
            "paragraph": _register_source(paragraph, in_force=amended is None) if paragraph is not None else None,
            "answers": _register_source(match.source_paragraph),
            **({"amended_since": amended} if amended else {}),
        }


def _claim_context(claim, pleadings, sources, legacy_links, positions, *, multiple_branches=False,
                   include_earlier=False):
    register_links = claim_paragraph_links(claim, paragraphs=pleadings.paragraphs).select_related("paragraph__anchor")
    paragraphs = []
    legacy_skips = set()
    for link in register_links:
        paragraphs.append({**_register_source(link.paragraph), "role": link.role})
        legacy_skips.add(link.paragraph.pleading_paragraph_id)
    paragraphs.extend(sources[link.paragraph_id] for link in legacy_links
                      if link.paragraph_id in sources and link.paragraph_id not in legacy_skips)
    register_ids = {row["id"] for row in paragraphs if row["kind"] == "register"}
    claim_positions = [_position(position, sources) for position in positions
                       if position.paragraph_id in sources or (position.paragraph_id is None and not multiple_branches)]
    claim_positions.extend(_register_positions(claim, register_ids, pleadings, include_earlier=include_earlier))
    return paragraphs, claim_positions


def _claim_inputs(claim):
    return list(claim.paragraph_links.all()), list(
        claim.positions.filter(party__proceeding_id=claim.proceeding_id).select_related("party__party")
    )


def read_claim_pleadings(claim, *, branch=DocumentFamily.Branch.MAIN):
    """The operative pleadings and positions shown for a claim in the issue matrix."""
    pleadings = _Pleadings(claim.proceeding, branch)
    legacy_links, positions = _claim_inputs(claim)
    sources = pleadings.sources(row.paragraph_id for row in [*legacy_links, *positions])
    paragraphs, current_positions = _claim_context(claim, pleadings, sources, legacy_links, positions,
                                                   include_earlier=True)
    legacy = ParagraphRefSerializer(pleadings.legacy(link.paragraph_id for link in legacy_links), many=True).data
    return legacy, [row for row in paragraphs if row["kind"] == "register"], current_positions


def _portable(value):
    """Strip replica-local primary keys and sort collections for a stable digest."""
    if isinstance(value, dict):
        return {key: _portable(item) for key, item in value.items() if key == "local_id" or (key != "id" and not key.endswith("_id"))}
    if isinstance(value, list):
        return sorted((_portable(item) for item in value), key=lambda item: json.dumps(item, sort_keys=True, default=str))
    return value


def read_claim_targets(proceeding, *, claim_local_id, proposition_local_id=None, branch=None, for_matching=False):
    """Read an operative target for a single branch within the current case scope."""
    claim = ClaimIssue.objects.filter(proceeding=proceeding, local_id=claim_local_id).exclude(
        status=ClaimIssue.Status.WITHDRAWN
    ).first()
    if claim is None:
        return None

    legacy_links, positions = _claim_inputs(claim)
    links = ElementProposition.objects.filter(claim=claim, proposition__proceeding=proceeding).exclude(
        Q(proposition__review_status=ReviewStatus.REJECTED) | Q(review_status=ReviewStatus.REJECTED)
    ).filter(Q(element__isnull=True) | Q(element__claim=claim))
    if proposition_local_id is not None:
        links = links.filter(proposition__local_id=proposition_local_id)
    memberships = defaultdict(list)
    propositions = {}
    positions_by_proposition = {}
    for link in links.select_related("proposition__advanced_by__party", "element").prefetch_related(
        Prefetch("proposition__positions", queryset=PropositionPosition.objects.select_related(
            "party__party", "anchor__version__evidence_item",
        ))
    ).order_by("id"):
        prop = link.proposition
        propositions[prop.id] = prop
        positions_by_proposition[prop.id] = [
            position for position in prop.positions.all() if position.party.proceeding_id == proceeding.id
        ]
        memberships[prop.id].append({
            "role": link.role, "element_id": link.element_id, "element_identity": _identity(link.element),
            "element_label": link.element.label if link.element_id else None,
            "review_status": link.review_status,
        })

    selected = next(iter(propositions.values()), None) if proposition_local_id is not None else None
    every = _Pleadings(proceeding, None)
    branch, multiple_branches = _target_branch(claim, legacy_links, selected, branch, every)
    if branch is None:
        return None
    pleadings = _Pleadings(proceeding, branch, standing=every.standing)
    source_ids = {row.paragraph_id for row in [*legacy_links, *positions, *propositions.values()]}
    source_ids.update(row.paragraph_id for rows in positions_by_proposition.values() for row in rows)
    sources = pleadings.sources(source_ids - {None})
    moved = [prop.id for prop in propositions.values() if prop.paragraph_id and prop.paragraph_id not in sources]
    carried = pleadings.fact_sources(moved) if moved else {}
    # Resolve only cited versions, once per target read. The publication recheck calls this again.
    cited = {p.anchor.version_id for rows in positions_by_proposition.values() for p in rows if p.anchor_id}
    visible_versions = set(
        scope.all_visible_versions(proceeding).filter(pk__in=cited).values_list("pk", flat=True)
    ) if cited else set()
    prop_rows = []
    for prop in propositions.values():
        source = sources.get(prop.paragraph_id) or next(iter(carried.get(prop.id, ())), None)
        if source is None and (prop.paragraph_id or multiple_branches):
            continue
        prop_positions = []
        for position in positions_by_proposition[prop.id]:
            if position.paragraph_id and position.paragraph_id not in sources:
                continue
            if position.anchor_id and position.anchor.version_id not in visible_versions:
                continue
            row = _position(position, sources)
            if position.anchor_id:
                row["source"] = {
                    "anchor_id": position.anchor_id, "identity": _identity(position.anchor),
                    "evidence_label": position.anchor.version.evidence_item.label,
                    "evidence_version": position.anchor.version.number, "page_start": position.anchor.page_start,
                }
            prop_positions.append(row)
        prop_rows.append({
            "id": prop.id, "local_id": prop.local_id, "text": prop.text, "original_text": prop.original_text,
            "review_status": prop.review_status, "dispute_state": prop.dispute_state, "revision": prop.revision,
            "advanced_by": _party(prop.advanced_by)
            if prop.advanced_by_id and prop.advanced_by.proceeding_id == proceeding.id else None,
            "paragraph": source, "positions": prop_positions,
            "memberships": memberships[prop.id],
        })
        if len(carried.get(prop.id, ())) > 1:  # Only then, so other facts keep the digest they were reviewed under.
            prop_rows[-1]["paragraphs"] = carried[prop.id]
    if proposition_local_id is not None and not prop_rows:
        return None

    paragraphs, claim_positions = _claim_context(
        claim, pleadings, sources, legacy_links, positions, multiple_branches=multiple_branches,
    )
    parties = []
    for relation in ClaimParty.Relation.values:
        for covered in covered_by_links(claim.party_links.filter(relation=relation), as_recorded=True):
            party = covered.party
            if party.proceeding_id != proceeding.id or party.status not in (party.Status.NAMED, party.Status.ADDED_BY_AMENDMENT):
                continue
            parties.append({**_party(party), "relation": relation})
    # Preserve the recorded roles until the digest has been computed.
    replacements = kept_roles(ProceedingParty.objects.filter(pk__in={p["id"] for p in parties}))
    alias_ids = {party["party_id"] for party in parties} | {r.party_id for r in replacements.values()}
    aliases = defaultdict(list)
    for identifier in PartyIdentifier.objects.filter(
        party_id__in=alias_ids, verified=True, is_contact=False,
    ).order_by("kind", "value"):
        aliases[identifier.party_id].append({"kind": identifier.kind, "value": identifier.value})
    for party in parties:
        party["identifiers"] = aliases[party["party_id"]]
    target = {
        "id": claim.id, "local_id": claim.local_id, "proceeding": proceeding.code, "branch": branch,
        "title": claim.title, "status": claim.status, "parties": parties, "paragraphs": paragraphs,
        "positions": claim_positions, "propositions": prop_rows,
    }
    canonical = json.dumps(_portable(target), sort_keys=True, default=str, ensure_ascii=False)
    digest = hashlib.sha256(canonical.encode()).hexdigest()
    # After the digest: it stands for the roles as recorded, so showing the kept person does not put suggestions out of
    # date. A merge that moves a verified name or number of a party to the claim still does: identifiers are part of it.
    if replacements:
        visible = {}
        for party in parties:
            if role := replacements.get(party["id"]):
                if role.status not in (role.Status.NAMED, role.Status.ADDED_BY_AMENDMENT):
                    continue
                party = {**_party(role), "relation": party["relation"], "identifiers": aliases[role.party_id]}
            visible[party["relation"], party["id"]] = party
        target["parties"] = list(visible.values())
    stated = [*claim_positions, *(position for prop in prop_rows for position in prop["positions"])]
    name_the_kept([row["party"] for row in stated] + [prop["advanced_by"] for prop in prop_rows if prop["advanced_by"]])
    if for_matching:
        # Parsed search aids are ephemeral, not part of a review's portable identity.
        for row in prop_rows:
            row["matching"] = matching_target(row["text"])
            row["pleaded_in"] = [source for source in paragraphs if source["kind"] == "register"]
    return {**target, "digest": digest}
