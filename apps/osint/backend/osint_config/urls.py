from django.urls import include, path, re_path

from caseorg_core.platform.spa import spa_index_view
from caseorg_osint import accounts, health

urlpatterns = [
    path("api/auth/session", accounts.session),
    path("api/auth/login", accounts.sign_in),
    path("api/auth/logout", accounts.sign_out),
    path("api/auth/password", accounts.change_password),
    path("api/setup", accounts.owner_setup),
    path("api/health/live", health.live),
    path("api/health/ready", health.ready),
    path("api/", include("caseorg_osint.urls")),
    re_path(r"^(?:capture-import/?|account/?|trash/?|investigations(?:/[0-9]+(?:/(?:investigation|research|evidence|review|search))?)?/?|)$", spa_index_view),
]
