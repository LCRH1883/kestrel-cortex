"""Read the existing scoped meaning index for the facts local AI may read."""

from caseorg_core.ai.services import scope as ai_scope
from caseorg_core.ai.services.local_embeddings import LocalEmbeddingError
from caseorg_core.ai.services.proposals import ProposalError, check_anchor_permitted
from caseorg_core.citations.services import current_run, verify_anchor
from caseorg_core.extraction.models import SourceBlock
from caseorg_core.review import policy
from caseorg_core.search import semantic
from caseorg_legal.arguments.models import EvidenceUse
from caseorg_legal.register.models import ParagraphAnchor

LIMIT = 50


def _squash(text):
    return " ".join(text.split())


def _cited(user, proceeding, anchor_id):
    """The words the paragraph's own citation holds, while they are still in the file."""
    try:
        anchor = check_anchor_permitted(user, proceeding, anchor_id, destination=policy.LOCAL_AI)
    except ProposalError:
        return ""
    return anchor.quote if verify_anchor(anchor)["status"] == "resolved" else ""


def _printed(user, proceeding, source):
    """The words on the paragraph's pages. Paragraphs found by reading a pleading have pages but no citation."""
    if source.get("kind") != "register":
        return ""
    paragraph = ParagraphAnchor.objects.select_related("family_version__document_version__evidence_item").filter(
        pk=source["id"]).first()
    version = paragraph and paragraph.family_version.document_version
    if not version or not ai_scope.decide_version(user, version, proceeding, destination=policy.LOCAL_AI).allowed:
        return ""
    run = current_run(version)
    if run is None:
        return ""
    blocks = run.blocks.filter(page__isnull=False).exclude(pk__in=policy.blocked_blocks(version, run, policy.LOCAL_AI))
    if paragraph.page:
        blocks = blocks.filter(page__gte=paragraph.page, page__lte=max(paragraph.page, paragraph.page_end or 0))
    return "\n".join(blocks.order_by("page", "order").values_list("text", flat=True))


def _withheld(user, proceeding, source):
    """Is this paragraph in a file, or beside text, that is kept from local AI? "Cannot tell" counts as yes."""
    if source.get("anchor_id"):
        try:
            check_anchor_permitted(user, proceeding, source["anchor_id"], destination=policy.LOCAL_AI)
        except ProposalError:
            return True
        return False
    if source.get("kind") != "register":
        return True
    paragraph = ParagraphAnchor.objects.select_related("family_version__document_version__evidence_item").filter(
        pk=source["id"]).first()
    if paragraph is None:
        return True
    version = paragraph.family_version.document_version
    if version is None:
        return False
    if not ai_scope.decide_version(user, version, proceeding, destination=policy.LOCAL_AI).allowed:
        return True
    run = current_run(version)
    return run is not None and bool(policy.blocked_blocks(version, run, policy.LOCAL_AI))


def permitted_target(user, proceeding, proposition):
    """The fact, when local AI may read it.

    It may when its words stand in a file local AI may read: the fact's own paragraph, a paragraph of its allegation, or
    a passage already cited for it. Line breaks may differ. A fact in the person's own words may be read too, unless
    something it can come from is kept from local AI: then the wording could give away what the file says.
    """
    text = proposition["text"].strip()
    if not 1 <= len(text) <= 1000:
        return None
    words = _squash(text)
    own = [proposition["paragraph"]] if proposition.get("paragraph") else []
    pleaded = [row for row in proposition.get("pleaded_in", ()) if words in _squash(row["text"])]
    for source in [*own, *pleaded]:
        printed = (_cited(user, proceeding, source["anchor_id"]) if source.get("anchor_id")
                   else _printed(user, proceeding, source))
        if words in _squash(printed):
            return text
    if proposition.get("id"):
        cited = EvidenceUse.objects.filter(proceeding=proceeding, proposition_id=proposition["id"], anchor__isnull=False)
        for anchor_id, quote in cited.order_by("id").values_list("anchor_id", "anchor__quote"):
            if words in _squash(quote) and words in _squash(_cited(user, proceeding, anchor_id)):
                return text
        if any(_withheld(user, proceeding, {"anchor_id": pk}) for pk in cited.values_list("anchor_id", flat=True).distinct()):
            return None
    if any(_withheld(user, proceeding, source) for source in [*own, *proposition.get("pleaded_in", ())]):
        return None
    return text


def candidates(user, proceeding, proposition, current, excluded, reading_run_id, excluded_block_types=()):
    if not current:
        return []
    try:
        semantic.configured_model()
    except LocalEmbeddingError:
        return []
    text = permitted_target(user, proceeding, proposition)
    if not text:
        return []
    blocks = SourceBlock.objects.filter(run_id__in=current.values()).exclude(
        run__version__evidence_item__label__in=excluded,
    ).exclude(block_type__in=excluded_block_types)
    if reading_run_id is not None:
        blocks = blocks.filter(run_id=reading_run_id)
    # The search service independently enforces LOCAL_AI scope in both query and ranking.
    block_ids = set(blocks.values_list("pk", flat=True))
    if not block_ids:
        return []
    try:
        vector = semantic.query_vector(user, proceeding, text, block_ids)
        if vector is None:
            return []
        hits, _ = semantic.ranked(user, proceeding, vector, block_ids=block_ids, limit=LIMIT)
    except LocalEmbeddingError:
        return []
    if not permitted_target(user, proceeding, proposition):
        return []
    return [window for window, _ in hits]
