from django.urls import path

from . import api, api_files, correspondence_api, paragraph_api

urlpatterns = [
    path("document-types", api.document_types),
    path("proceedings/<slug:code>/documents", api.register_list),
    path("proceedings/<slug:code>/documents/sync-pleadings", api.register_sync_pleadings),
    path("proceedings/<slug:code>/documents/link-claim", api.link_paragraphs_claim),
    path("proceedings/<slug:code>/documents/match-response", api.match_response_view),
    path("proceedings/<slug:code>/documents/<int:family_id>", api.register_detail),
    path("proceedings/<slug:code>/documents/<int:family_id>/versions", api.register_add_version),
    path("proceedings/<slug:code>/documents/<int:family_id>/events", api.register_add_event),
    path("proceedings/<slug:code>/documents/<int:family_id>/versions/<int:version_id>", api.register_version_detail),
    path("proceedings/<slug:code>/documents/<int:family_id>/events/<int:event_id>", api.register_event_detail),
    path("proceedings/<slug:code>/documents/<int:family_id>/names", api_files.document_names),
    path("proceedings/<slug:code>/documents/<int:family_id>/remove", api_files.document_remove),
    path("proceedings/<slug:code>/documents/<int:family_id>/drafts", api_files.drafts),
    path("proceedings/<slug:code>/documents/<int:family_id>/drafts/<int:draft_id>", api_files.draft_detail),
    path("proceedings/<slug:code>/documents/<int:family_id>/drafts/<int:draft_id>/make-version", api_files.draft_make_version),
    path("proceedings/<slug:code>/documents/<int:family_id>/versions/<int:version_id>/files", api_files.version_files),
    path("proceedings/<slug:code>/documents/<int:family_id>/versions/<int:version_id>/files/<int:file_id>", api_files.version_file_detail),
    path("proceedings/<slug:code>/documents/<int:family_id>/versions/<int:version_id>/remove", api_files.version_remove),
    path("proceedings/<slug:code>/documents/<int:family_id>/versions/<int:version_id>/move", api_files.version_move),
    path("proceedings/<slug:code>/documents/<int:family_id>/compare", api.compare_versions),
    path("proceedings/<slug:code>/documents/<int:family_id>/compare/confirm", api.confirm_comparison),
    path(
        "proceedings/<slug:code>/documents/<int:family_id>/versions/<int:version_id>/paragraphs",
        api.version_paragraphs,
    ),
    path(
        "proceedings/<slug:code>/documents/<int:family_id>/versions/<int:version_id>/paragraphs/detect",
        api.detect_version_paragraphs,
    ),
    path(
        "proceedings/<slug:code>/documents/<int:family_id>/versions/<int:version_id>/paragraphs/<int:paragraph_id>",
        paragraph_api.paragraph_detail,
    ),
    path(
        "proceedings/<slug:code>/documents/<int:family_id>/versions/<int:version_id>/paragraphs/<int:paragraph_id>/split",
        paragraph_api.paragraph_split,
    ),
    path(
        "proceedings/<slug:code>/documents/<int:family_id>/versions/<int:version_id>/paragraphs/<int:paragraph_id>/merge",
        paragraph_api.paragraph_merge,
    ),
    path(
        "proceedings/<slug:code>/documents/<int:family_id>/versions/<int:version_id>/paragraphs/<int:paragraph_id>/move",
        paragraph_api.paragraph_move,
    ),
    path("proceedings/<slug:code>/documents/pleading-versions", paragraph_api.pleading_versions_for_source),
    path(
        "proceedings/<slug:code>/documents/<int:family_id>/versions/<int:version_id>/paragraph-styles",
        paragraph_api.paragraph_styles,
    ),
    path(
        "proceedings/<slug:code>/documents/<int:family_id>/versions/<int:version_id>/suggest-matches",
        api.suggest_version_matches_view,
    ),
    path("proceedings/<slug:code>/court-timeline", api.court_timeline_view),
    path("proceedings/<slug:code>/review-queue", api.review_queue_list),
    path("proceedings/<slug:code>/review-queue/<int:item_id>/resolve", api.review_queue_resolve),
    # Case correspondence, letter drafts/signed versions & downloadable letter templates
    path("proceedings/<slug:code>/correspondence-recipients", correspondence_api.correspondence_recipients),
    path("proceedings/<slug:code>/letter-templates", correspondence_api.letter_templates_list),
    path("proceedings/<slug:code>/letter-templates/<int:template_id>", correspondence_api.letter_template_detail),
    path("proceedings/<slug:code>/letter-templates/<int:template_id>/download", correspondence_api.letter_template_download),
    path("proceedings/<slug:code>/case-correspondence", correspondence_api.case_correspondence_list),
    path("proceedings/<slug:code>/case-correspondence/from-email", correspondence_api.case_correspondence_from_email),
    path("proceedings/<slug:code>/case-correspondence/<int:entry_id>", correspondence_api.case_correspondence_detail),
    path("proceedings/<slug:code>/case-correspondence/<int:entry_id>/versions", correspondence_api.case_correspondence_add_version),
    path("proceedings/<slug:code>/case-correspondence/<int:entry_id>/upload-version", correspondence_api.case_correspondence_upload_version),
    path("proceedings/<slug:code>/case-correspondence/<int:entry_id>/download", correspondence_api.case_correspondence_download),
    path(
        "proceedings/<slug:code>/case-correspondence/<int:entry_id>/versions/<int:version_id>/download",
        correspondence_api.case_correspondence_version_download,
    ),
    path("proceedings/<slug:code>/case-correspondence/<int:entry_id>/promote-evidence", correspondence_api.case_correspondence_promote_evidence),
]
