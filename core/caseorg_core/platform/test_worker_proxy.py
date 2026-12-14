"""Forked Django Q workers on macOS must never ask the system for proxy settings (it crashes them)."""

import urllib.request
from unittest.mock import patch

from caseorg_core.platform.apps import _avoid_macos_proxy_lookup_in_forked_workers as avoid


def test_macos_worker_reads_proxies_from_the_environment_only():
    env = {"PATH": "/usr/bin"}
    assert avoid(["manage.py", "qcluster"], env, "darwin") is True
    assert env["no_proxy"]
    with patch.dict("os.environ", env, clear=True), \
            patch.object(urllib.request, "getproxies_macosx_sysconf", side_effect=AssertionError("asked macOS"),
                         create=True):
        assert urllib.request.getproxies() == {"no": env["no_proxy"]}  # from the environment, no system lookup


def test_left_alone_elsewhere_or_when_a_proxy_is_set():
    assert avoid(["manage.py", "serve_desktop"], {}, "darwin") is False
    assert avoid(["manage.py", "qcluster"], {}, "linux") is False
    env = {"HTTPS_PROXY": "http://proxy.example:3128"}
    assert avoid(["manage.py", "qcluster"], env, "darwin") is False and "no_proxy" not in env
