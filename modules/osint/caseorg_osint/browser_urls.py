from django.urls import path

from . import browser_api


captures = "investigations/<int:investigation_id>/browser-captures"
source = "investigations/<int:investigation_id>/originals/<int:source_id>/browser-capture"

urlpatterns = [
    path("browser-capture/helper.zip", browser_api.helper_zip),
    path(captures + "/preview", browser_api.browser_import, {"preview": True}),
    path(captures, browser_api.browser_import),
    path(source, browser_api.browser_artifact),
    path(source + "/html", browser_api.browser_artifact, {"artifact": "html"}),
    path(source + "/replay", browser_api.browser_artifact, {"artifact": "replay"}),
    path(source + "/screenshot", browser_api.browser_artifact, {"artifact": "screenshot"}),
]
