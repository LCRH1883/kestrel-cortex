"""What a managed agent run was given by the case tools, so a later follow-up can check it is all still allowed.

Only ids are kept. The rows are written by the app as it answers each tool call; the agent's own output is not a
reliable record of what it read.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

from caseorg_core.ai.models import AgentRun, AgentRunRead, Snippet
from caseorg_core.ai.services import scope as ai_scope
from caseorg_core.citations.models import Anchor
from caseorg_core.citations.services import current_run
from caseorg_core.documents import scope as doc_scope
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction.models import SourceBlock
from caseorg_core.review import policy

# Every source in these answers is named in the answer itself. Any other tool is treated as resting on everything it
# was allowed to use, so a new tool is safe before anyone thinks about it.
NAMED_SOURCE_TOOLS = frozenset({
    "search_case", "open_passage", "get_claim_brief", "list_evidence_uses", "resolve_binder_location",
    "list_binder_sections", "propose_binder_order", "list_rows_to_order", "propose_list_order",
    "list_authority_pinpoints",
    "propose_claim", "propose_position", "propose_argument", "propose_evidence_use", "propose_comment", "propose_tag",
    "propose_draft", "propose_snippet", "propose_task", "propose_event", "propose_translation", "propose_authority",
    "search_case_law", "read_case_law", "lookup_citation", "get_treatment", "search_legislation",
    "read_legislation_section",
})
_ANCHOR_REF = re.compile(r"anchor:(\d{1,18})")


def _collect(value: Any, found: dict[str, set]) -> None:
    if isinstance(value, list):
        for child in value:
            _collect(child, found)
    elif isinstance(value, dict):
        label, number = value.get("label"), value.get("version")
        if isinstance(label, str) and label and type(number) is int:
            found["named"].add((label, number))
        for key in ("block_id", "anchor_id", "snippet_id"):
            if type(value.get(key)) is int:
                found[key].add(value[key])
        for child in value.values():
            _collect(child, found)
    elif isinstance(value, str) and (ref := _ANCHOR_REF.fullmatch(value)):
        found["anchor_id"].add(int(ref[1]))


def chat_states(proceeding, version_ids) -> dict[str, str]:
    """A digest per chat of the messages withheld from outside AI, to notice any change to them."""
    out = {}
    for version in DocumentVersion.objects.filter(pk__in=version_ids, kind=DocumentVersion.Kind.CHAT):
        run = current_run(version)
        held: set[int] = set()
        if run is not None:
            held = set(policy.blocked_blocks(version, run, policy.HOSTED_AI))
            held |= ai_scope.out_of_case_scope(
                proceeding, run.blocks.values_list("pk", flat=True), version_ids=[version.pk]
            )
        out[str(version.pk)] = hashlib.sha256(",".join(map(str, sorted(held))).encode()).hexdigest()
    return out


def record(run: AgentRun, tool: str, result: Any, *, user, destination: str) -> None:
    proceeding = run.proceeding
    found: dict[str, set] = {"named": set(), "block_id": set(), "anchor_id": set(), "snippet_id": set()}
    _collect(result, found)
    broad = tool not in NAMED_SOURCE_TOOLS
    if not broad and not any(found.values()):
        return

    versions: set[int] = set()
    complete = True
    if found["named"]:
        ids = {
            (label, number): pk
            for pk, label, number in doc_scope.all_visible_versions(proceeding)
            .filter(evidence_item__label__in={label for label, _ in found["named"]})
            .values_list("pk", "evidence_item__label", "number")
        }
        complete = found["named"] <= ids.keys()
        versions |= {ids[name] for name in found["named"] if name in ids}
    states: dict[str, str] = {}
    if broad:
        versions |= ai_scope.permitted_version_ids(user, proceeding, destination)
        states = chat_states(proceeding, versions)
        # These answers can be frequent and the list long: store only what earlier rows of this run lack.
        for known, known_states in run.reads.filter(broad=True).values_list("version_ids", "chat_states"):
            versions -= set(known)
            states = {pk: digest for pk, digest in states.items() if known_states.get(pk) != digest}
    AgentRunRead.objects.create(
        run=run, tool=tool[:80], version_ids=sorted(versions), block_ids=sorted(found["block_id"]),
        anchor_ids=sorted(found["anchor_id"]), snippet_ids=sorted(found["snippet_id"]),
        broad=broad, chat_states=states, complete=complete,
    )


def still_allowed(runs: list[AgentRun], user) -> tuple[bool, set[int]]:
    """Whether everything these runs of one case read may go to outside AI today, and which versions may not."""
    proceeding = runs[-1].proceeding
    versions: set[int] = set()
    blocks: set[int] = set()
    anchors: set[int] = set()
    snippets: set[int] = set()
    states: list[tuple[str, str]] = []
    for row in AgentRunRead.objects.filter(run__in=runs):
        if not row.complete:
            return False, set()
        versions.update(row.version_ids)
        blocks.update(row.block_ids)
        anchors.update(row.anchor_ids)
        snippets.update(row.snippet_ids)
        states.extend(row.chat_states.items())

    allowed = ai_scope.permitted_version_ids(user, proceeding, policy.HOSTED_AI)
    lost = versions - allowed
    if lost:
        return False, lost
    if states:
        now = chat_states(proceeding, {int(pk) for pk, _ in states})
        changed = {int(pk) for pk, digest in states if now.get(pk) != digest}
        if changed:
            return False, changed
    for version_id, block_ids in _blocks_by_chat(blocks).items():
        version = DocumentVersion.objects.get(pk=version_id)
        reading = current_run(version)
        held = policy.blocked_blocks(version, reading, policy.HOSTED_AI)
        held |= ai_scope.out_of_case_scope(proceeding, block_ids, version_ids=[version_id])
        # A message from an older reading of the chat cannot be matched to today's marks.
        current = set(reading.blocks.filter(pk__in=block_ids).values_list("pk", flat=True)) if reading else set()
        if block_ids & held or block_ids - current:
            return False, {version_id}
    rows = Anchor.objects.filter(pk__in=anchors).select_related("version__evidence_item")
    if len(rows) != len(anchors):
        return False, set()
    for anchor in rows:
        if not ai_scope.is_anchor_allowed(user, anchor, proceeding, policy.HOSTED_AI):
            return False, {anchor.version_id}
    excerpts = Snippet.objects.filter(pk__in=snippets)
    if len(excerpts) != len(snippets) or not all(
        ai_scope.is_snippet_allowed(user, s, proceeding, policy.HOSTED_AI) for s in excerpts
    ):
        return False, set()
    return True, set()


def _blocks_by_chat(block_ids: set[int]) -> dict[int, set[int]]:
    """Chats can have single messages withheld; for any other document the version check is enough."""
    out: dict[int, set[int]] = {}
    chats = SourceBlock.objects.filter(pk__in=block_ids, run__version__kind=DocumentVersion.Kind.CHAT)
    for pk, version_id in chats.values_list("pk", "run__version_id"):
        out.setdefault(version_id, set()).add(pk)
    return out
