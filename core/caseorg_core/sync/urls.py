"""Sync routes, mounted under /api/ by config/urls.py.

``sync/v1/…`` is the device protocol (bearer device token, see auth.py); ``settings/sync/…`` is the
staff-only management screen (session sign-in).
"""

from django.urls import path

from . import api, api_blobs, api_settings

urlpatterns = [
    path("sync/v1/hello", api.hello),
    path("sync/v1/pair", api.pair),
    path("sync/v1/labels/reserve", api.reserve_labels),
    path("sync/v1/changes", api.changes),
    path("sync/v1/push", api.push_changes),
    path("sync/v1/blobs/missing", api_blobs.missing),
    path("sync/v1/blobs/uploads", api_blobs.start_upload),
    path("sync/v1/blobs/uploads/<uuid:upload_id>", api_blobs.upload),
    path("sync/v1/blobs/<str:sha256>", api_blobs.download),
    path("settings/sync/devices", api_settings.devices),
    path("settings/sync/devices/<int:device_id>/revoke", api_settings.revoke_device),
    path("settings/sync/pairing-codes", api_settings.create_pairing_code),
    path("settings/sync/policies", api_settings.policies),
    path("settings/sync/policies/<uuid:proceeding_uuid>", api_settings.policy_detail),
    path("settings/sync/cases", api_settings.cases),
    path("settings/sync/status", api_settings.status),
    path("settings/sync/pair", api_settings.pair),
    path("settings/sync/peer", api_settings.peer),
    path("settings/sync/pull", api_settings.pull),
    path("settings/sync/rejoin", api_settings.rejoin),
    path("settings/sync/pause", api_settings.pause_sync),
    path("settings/sync/resume", api_settings.resume_sync),
    path("settings/sync/disconnect", api_settings.disconnect),
    path("settings/sync/conflicts", api_settings.conflicts),
    path("settings/sync/conflicts/<int:conflict_id>/resolve", api_settings.resolve_conflict),
]
