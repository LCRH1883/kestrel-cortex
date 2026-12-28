"""Security headers come from Django on every response, so a build without Nginx keeps them. Synthetic data only."""

import io
import secrets
import uuid
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.intake import import_file
from caseorg_core.platform import headers

pytestmark = pytest.mark.django_db
PASSWORD = secrets.token_urlsafe()
CSP = headers.CONTENT_SECURITY_POLICY


@pytest.fixture
def client(db):
    get_user_model().objects.create_user("viewer", password=PASSWORD)
    c = APIClient()
    assert c.login(username="viewer", password=PASSWORD)
    return c


def assert_common(resp):
    assert resp["X-Content-Type-Options"] == "nosniff"
    assert resp["Referrer-Policy"] == "no-referrer"
    assert resp["X-Frame-Options"] in ("DENY", "SAMEORIGIN")


def test_policy_is_the_one_nginx_used():
    for part in ("default-src 'self'", "script-src 'self' blob:", "connect-src 'self' blob: data:",
                 "worker-src 'self' blob:", "frame-src 'self' blob:", "base-uri 'self'", "form-action 'self'"):
        assert part in CSP
    assert "http" not in CSP and "unsafe-eval" not in CSP


def test_nginx_conf_sets_the_same_policy_for_the_web_app_and_not_for_the_api():
    conf = Path(__file__).resolve().parents[3] / "apps" / "legal" / "server" / "nginx.conf"
    if not conf.exists():
        pytest.skip("nginx.conf is not mounted in this container")
    text = conf.read_text()
    assert f'add_header Content-Security-Policy "{CSP}" always;' in text
    api_block = text.split("location /api/", 1)[1].split("}", 1)[0]
    assert "add_header" not in api_block


def test_api_json_responses_carry_the_headers(client):
    for resp in (client.get("/api/auth/session"), client.get("/api/health/live"), APIClient().get("/api/proceedings")):
        assert resp["Content-Security-Policy"] == CSP
        assert_common(resp)
    assert client.get("/api/auth/session")["X-Frame-Options"] == "DENY"  # JSON is never framed


def test_pages_django_serves_outside_the_api_carry_the_headers(client):
    resp = client.get("/index.html")  # the web app's files: Nginx today; Django (WhiteNoise) in the desktop app
    assert resp.status_code == 404
    assert resp["Content-Security-Policy"] == CSP
    assert_common(resp)


def test_a_file_response_keeps_its_own_stricter_policy(client):
    c1 = Proceeding.objects.create(code="HDR1", title="Synthetic v. Header", is_synthetic=True)
    user = get_user_model().objects.get(username="viewer")
    result = import_file(user=user, stream=io.BytesIO(b"synthetic plain text"), filename="note.md", proceeding=c1,
                         request_id=uuid.uuid4().hex, synthetic=True)
    label = result.acquisition.evidence_item.label
    resp = client.get(f"/api/proceedings/HDR1/evidence/{label}/versions/1/file")
    assert resp.status_code == 200
    assert resp["Content-Security-Policy"].startswith("default-src 'none'") and "sandbox" in resp[
        "Content-Security-Policy"]
    assert_common(resp)


def test_only_a_file_to_save_may_be_loaded_in_a_frame(client):
    """The web app saves through a hidden frame. WebKit drops even an attachment there when framing is denied."""
    Proceeding.objects.create(code="HDR2", title="Synthetic v. Frame", is_synthetic=True)
    saved = client.get("/api/proceedings/HDR2/people.csv")
    assert saved.status_code == 200 and saved["Content-Disposition"].startswith("attachment")
    assert saved["X-Frame-Options"] == "SAMEORIGIN"
    refused = client.get("/api/proceedings/NOPE/people.csv")
    assert refused.status_code == 404 and refused["X-Frame-Options"] == "DENY"
