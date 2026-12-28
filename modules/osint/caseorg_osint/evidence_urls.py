from django.urls import path

from . import (
    attachment_api, evidence_api, file_compare_api, ocr_api, photo_api, recognition_api, recording_api,
    line_review, redactions, transcription_api, visual_api,
)

base = "investigations/<int:investigation_id>/originals"
item = base + "/<int:source_id>"
urlpatterns = [
    path("speech-models", transcription_api.models),
    path(base, evidence_api.original_list),
    path(item, evidence_api.original_record),
    path(item + "/redactions", redactions.prepare),
    path(item + "/redacted.pdf", redactions.export),
    path(item + "/assessment", evidence_api.original_assessment),
    path(item + "/file", evidence_api.original_file),
    path(item + "/pages/<int:number>", evidence_api.original_page),
    path(item + "/anchors", evidence_api.anchors),
    path(item + "/compare", file_compare_api.compare),
    path(item + "/attachments", attachment_api.attachments),
    path(item + "/photo", photo_api.photo_details),
    path(item + "/recording", recording_api.recording),
    path(item + "/transcript/lines/<int:line_id>", line_review.review),
    path(item + "/transcript/<int:reading_id>/export", line_review.export),
    path(item + "/transcript", transcription_api.transcript),
    path(item + "/recognition", recognition_api.file_text),
    path(item + "/visual/<int:number>/text", ocr_api.page_text),
    path(item + "/visual/<int:number>/redacted.png", visual_api.redacted_page),
    path(item + "/visual/<int:number>", visual_api.visual_page),
    path(item + "/anchors/<int:anchor_id>/region", visual_api.region_image),
]
