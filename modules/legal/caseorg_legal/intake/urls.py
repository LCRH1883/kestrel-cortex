from django.urls import path

from . import api

urlpatterns = [
    path("proceedings/<slug:code>/pleading-drafts", api.pleading_drafts),
    path("proceedings/<slug:code>/pleading-drafts/<int:draft_id>/rebuild", api.pleading_draft_rebuild),
    path("proceedings/<slug:code>/pleading-drafts/<int:draft_id>/file", api.pleading_draft_file),
    path("proceedings/<slug:code>/pleading-drafts/<int:draft_id>/answers", api.pleading_draft_answers),
    path("proceedings/<slug:code>/pleading-drafts/<int:draft_id>/answers/paragraphs", api.pleading_draft_answer_paragraphs),
    path("proceedings/<slug:code>/pleading-drafts/<int:draft_id>/answers/relief", api.pleading_draft_answer_relief),
    path(
        "proceedings/<slug:code>/pleading-drafts/<int:draft_id>/answers/relief-from-paragraphs",
        api.pleading_draft_relief_from_paragraphs,
    ),
    path("proceedings/<slug:code>/pleadings", api.pleadings),
    path("proceedings/<slug:code>/pleadings/<int:family_id>/suggestions", api.pleading_suggestions),
    path("proceedings/<slug:code>/pleadings/<int:family_id>/suggestions/local", api.local_pleading_suggestions),
    path("proceedings/<slug:code>/pleadings/<int:family_id>/suggestions/local/confirm", api.confirm_local_pleading_suggestion),
]
