"""Notes and drafts API. Every route is scoped to the proceeding in the URL.

A draft id from another proceeding answers 404, exactly like a missing one.
Source links are re-checked against documents.scope on every read, so a
revoked grant hides the linked label and quote immediately.

Derived restrictions (drafts.policy) are applied on every read:
- a draft whose sources are not all permitted here (and has no recorded
  DerivedUseApproval) is listed with a banner, its quoted passages are masked,
  hidden labels never appear, it is read-only, and its bytes are not served;
- downloads are checked for their destination (``export_private`` by default,
  ``export_shared`` on request) and refused when not permitted.

The routes live in modules of their own by topic; every name is still imported from here.
"""

from .api_approvals import ApprovalForm, approvals  # noqa: F401
from .api_block_links import (  # noqa: F401
    BlockLinkForm, _block_link_payload, backlinks, block_link_detail, block_links,
)
from .api_citations import CitationFixForm, CitationSourceForm, draft_citations, fix_citation  # noqa: F401
from .api_documents import (  # noqa: F401
    BlankForm, DocxSaveForm, FromSourceForm, SaveForm, _set_archived, draft_archive, draft_content,
    draft_detail, draft_restore, drafts, from_source,
)
from .api_export import export_pdf  # noqa: F401
from .api_revisions import (  # noqa: F401
    CleanCopyForm, CopyForm, _ext, _filename, revision_clean_copy, revision_convert, revision_copy,
    revision_detail, revision_download, revision_file, revision_pdf, revisions,
)
from .api_shared import (  # noqa: F401
    DOCX, DOWNLOAD_DESTINATIONS, KEY_RE, MARKDOWN, _blocked, _ctx, _derived_from, _document, _link_payloads,
    _links, _names, _proceeding, _read_upload, _revision, _revisions, _safe_title, document_payload, draft_url,
    revision_summary,
)
