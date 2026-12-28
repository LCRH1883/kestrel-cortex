"""Domain services for the Case Document Register, Court Process Timeline, and Pleading Worksheet.

Security & provenance invariants:
- Every read involving an EvidenceItem or DocumentVersion goes through
  `caseorg_core.documents.scope` (visible_items / visible_versions / flags_for).
- Linking a DocumentVersion or source correspondence item checks visibility in
  the target proceeding and rejects cross-case links without an APPROVED grant.
- File upload timestamps are never promoted to court filing/service dates.
- Existing legacy PleadingVersion rows can be mirrored non-destructively into
  the register with `history_unknown=True` when no filing date was recorded.
"""

from __future__ import annotations

from .service_shared import (  # noqa: F401
    _detect_parent_correspondence, _int_or_none, _parse_date, _parse_time, _serialize_event, _serialize_version,
    _version_is_visible, _visible_version_for_item,
)
from .document_types import (  # noqa: F401
    _CLASS_LABEL_TO_NUM, _CLASS_NUM_TO_SLUG, _CLASS_SLUG_TO_NUM, _parse_doc_class, _serialize_document_type,
    create_document_type, ensure_catalogue, list_document_types,
)
from .paragraph_words import (  # noqa: F401
    _PARA_ITEM, _PARA_REF_RE, _STOP_WORDS, _content_tokens, _fmt_para_label, _format_para_locator,
    _normalize_para_label, _normalize_para_text, _para_refs, _split_overlap, _split_para_refs, _text_similarity,
    _tokens,
)
from .review_queue import (  # noqa: F401
    _CAN_RELINK, _left_behind, _serialize_review_item, list_review_queue, resolve_review_item,
    visible_review_queue,
)
from .register_reading import (  # noqa: F401
    _COPY_VERSION_ROLES, _NON_OPERATIVE_VERSION_STATUSES, court_timeline, get_family_detail, list_register,
    resolve_version_as_of,
)
from .register_writing import (  # noqa: F401
    add_family_version, amended_title, create_family, filed_by_for, record_procedural_event, replacing_family,
    write_recipients,
)
from .pleading_sync import PLEADING_DOC_TYPE_MAP, sync_existing_pleadings  # noqa: F401
from .version_paragraphs import (  # noqa: F401
    _next_claim_local_id, create_paragraph, link_paragraphs_to_claim, list_version_paragraphs,
    match_response_to_paragraphs,
)
from .version_compare import (  # noqa: F401
    _mappings_queryset, _order_mappings, _refuse_supplement, _serialize_compare_paragraph, _serialize_mapping,
    match_paragraphs, propose_paragraph_comparison, serialize_comparison,
)
from .comparison_confirm import (  # noqa: F401
    _REMOVED_DISPOSITIONS, _REVIEW_TRIGGER_KINDS, _allegation_review_copy, _selected_ids,
    confirm_paragraph_comparison, summarize_comparison_propagation,
)
from .match_suggestions import (  # noqa: F401
    _infer_stance, _leading_int, _one_target_per_type, _ref_hits, _resolve_para_ref, suggest_version_matches,
)
