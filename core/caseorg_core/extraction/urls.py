"""API routes for the extraction app, mounted under /api/ by config/urls.py."""

from django.urls import path

from . import api, document_comparison_api, pdf_review_api

V = "proceedings/<slug:code>/evidence/<str:label>/versions/<int:number>"

urlpatterns = [
    path("proceedings/<slug:code>/evidence-comparison", document_comparison_api.compare),
    path("proceedings/<slug:code>/evidence-comparison/choices", document_comparison_api.choices),
    path("proceedings/<slug:code>/evidence-comparison/matches", document_comparison_api.matches),
    path(f"{V}/csv", api.csv_reading),
    path(f"{V}/workbook", api.workbook_reading),
    path(f"{V}/reader", api.reader),
    path(f"{V}/preview", api.preview),
    path(f"{V}/pdf-reviews", pdf_review_api.pdf_reviews),
    path(f"{V}/pdf-reviews/<int:review_id>", pdf_review_api.pdf_review_detail),
    path(f"{V}/pdf-reviews/<int:review_id>/source", pdf_review_api.pdf_review_source),
    path(f"{V}/pdf-reviews/restore", pdf_review_api.restore_pdf_reading),
    path("proceedings/<slug:code>/blocks/<int:block_id>", api.block_text),
]
