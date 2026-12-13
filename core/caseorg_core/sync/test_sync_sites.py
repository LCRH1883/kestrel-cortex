"""Synthetic site and device isolation. Separate sites are separate data stores, not per-case ACLs."""

import io
import uuid

import pytest
from django.contrib.auth import get_user_model
from django.db import transaction
from rest_framework.test import APIClient

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import fixtures
from caseorg_core.documents.intake import import_file
from caseorg_core.drafts.testing import make_text_source
from caseorg_core.platform.version import SYNC_PROTOCOL
from caseorg_core.sync import client
from caseorg_core.sync.identity import current_replica
from caseorg_core.sync.models import Replica, SyncDevice, SyncPairingCode, SyncPeer
from caseorg_core.sync.s3_testing import ReplayTransport
from caseorg_core.sync.transport import SyncError

pytestmark = pytest.mark.django_db
V1 = "/api/sync/v1"
SETTINGS = "/api/settings/sync"


def _owner(name):
    actor = get_user_model().objects.create_superuser(name, password=None)
    browser = APIClient()
    browser.force_authenticate(actor)
    return actor, browser


def _code(browser):
    result = browser.post(f"{SETTINGS}/pairing-codes", {"trust_site": True}, format="json")
    assert result.status_code == 201
    return result.json()["code"]


def _pair(code, replica, **extra):
    data = {"pairing_code": code, "replica_uuid": str(replica), **extra}
    return APIClient().post(f"{V1}/pair", data, format="json")


def _device(browser, replica):
    response = _pair(_code(browser), replica)
    assert response.status_code == 201
    device = APIClient()
    device.credentials(HTTP_AUTHORIZATION="Bearer " + response.json()["device_token"])
    return device


def test_shared_site_requires_explicit_trust_before_issuing_codes():
    _, first = _owner("first")
    assert first.get(f"{SETTINGS}/devices").json()["shared_site"] is False
    _owner("second")
    assert first.get(f"{SETTINGS}/devices").json()["shared_site"] is True
    for fields in ({}, {"trust_site": False}, {"trust_site": "true"}, {"trust_site": 1}):
        assert first.post(f"{SETTINGS}/pairing-codes", fields, format="json").status_code == 400
    assert not SyncPairingCode.objects.exists()
    _code(first)


def test_device_cannot_be_reassigned_and_revocation_only_affects_that_device():
    a, first = _owner("first")
    b, second = _owner("second")
    replica = uuid.uuid4()
    old = _device(first, replica)
    assert _pair(_code(second), replica).status_code == 409
    assert old.get(f"{V1}/changes").status_code == 200
    paired = SyncDevice.objects.get(replica_uuid=replica)
    assert paired.user_id == a.pk
    other = _device(second, uuid.uuid4())
    assert SyncDevice.objects.filter(user=b).count() == 1
    assert first.post(f"{SETTINGS}/devices/{paired.pk}/revoke").status_code == 200
    assert _pair(_code(second), replica).status_code == 409
    assert old.get(f"{V1}/changes").status_code == 401
    assert other.get(f"{V1}/changes").status_code == 200
    assert _device(first, replica).get(f"{V1}/changes").status_code == 200
    assert old.get(f"{V1}/changes").status_code == 401


@pytest.mark.parametrize("field", ["is_active", "is_staff"])
def test_no_device_or_pending_code_access_after_owner_disabled_or_demoted(field):
    user, browser = _owner("staff")
    device = _device(browser, uuid.uuid4())
    code = _code(browser)
    get_user_model().objects.filter(pk=user.pk).update(**{field: False})
    assert _pair(code, uuid.uuid4()).status_code == 403
    assert device.get(f"{V1}/changes").status_code == 401
    assert device.get(f"{V1}/blobs/" + "a" * 64).status_code == 401
    assert device.post(f"{V1}/push", {"changes": []}, format="json").status_code == 401


def test_wrong_site_refuses_pairing_before_minting_a_device():
    _, browser = _owner("owner")
    code, replica = _code(browser), uuid.uuid4()
    assert _pair(code, replica, expected_hub_uuid=str(uuid.uuid4())).status_code == 409
    assert not SyncDevice.objects.exists()
    assert _pair(code, replica, expected_hub_uuid=str(current_replica().uuid)).status_code == 201


def _connect(user, hub):
    transport = ReplayTransport({f"POST {V1}/pair": (201, {
        "device_token": "cxs_synthetic", "hub_replica_uuid": str(hub),
    })})
    return client.pair_with_hub("https://sync.example", "unused", "Laptop", user, transport=transport)


def test_paired_site_identity_survives_disconnect_and_an_old_server_ignoring_the_hint():
    user, _ = _owner("owner")
    site = uuid.uuid4()
    _connect(user, site)
    with pytest.raises(SyncError, match="another site"):
        _connect(user, uuid.uuid4())
    assert SyncPeer.objects.get().hub_replica_uuid == site
    client.disconnect_from_hub(user)
    with pytest.raises(SyncError, match="another site"):
        _connect(user, uuid.uuid4())
    assert not SyncPeer.objects.exists()
    assert _connect(user, site).hub_replica_uuid == site


@pytest.mark.parametrize("identity", [None, "another-site"])
def test_missing_or_changed_hub_stops_before_upload_or_pull(identity):
    user, _ = _owner("owner")
    _connect(user, uuid.uuid4())
    transport = ReplayTransport({f"POST {V1}/hello": (200, {"ok": True, "replica_uuid": identity})})
    assert client.sync_once(user=user, transport=transport)["status"] == SyncPeer.Status.ERROR
    assert transport.calls == [f"POST {V1}/hello"]


def test_independent_sites_do_not_share_sync_search_or_file_access(settings, tmp_path):
    # Model two independent stores by resetting to the transaction baseline and
    # switching vault roots. Deliberately reuse the same case code at both sites.
    with transaction.atomic():
        settings.VAULT_DIR = tmp_path / "first-vault"
        (settings.VAULT_DIR / "tmp").mkdir(parents=True)
        user, first = _owner("first")
        case = Proceeding.objects.create(code="C1", court_file_number="S1", court="Court", title="First")
        make_text_source(user, case, "EV-8251", ["Northwind"])
        uploaded = import_file(user=user, stream=io.BytesIO(fixtures.text_pdf([["First site"]])),
                               filename="letter.pdf", proceeding=case, request_id=uuid.uuid4().hex, synthetic=True)
        endpoint = f"/api/proceedings/C1/evidence/{uploaded.acquisition.evidence_item.label}/versions/1/file"
        blob = f"{V1}/blobs/{uploaded.version.blob.sha256}"
        search = "/api/proceedings/C1/search"
        assert first.get(search, {"q": "Northwind"}).json()["results"]
        assert first.get(endpoint).status_code == 200
        device = _device(first, uuid.uuid4())
        assert device.get(blob).status_code == 200
        assert device.get(f"{V1}/changes").status_code == 200
        transaction.set_rollback(True)

    settings.VAULT_DIR = tmp_path / "second-vault"
    (settings.VAULT_DIR / "tmp").mkdir(parents=True)
    Replica.objects.filter(pk=1).update(uuid=uuid.uuid4())
    user, second = _owner("second")
    case = Proceeding.objects.create(code="C1", court_file_number="S2", court="Court", title="Second")
    make_text_source(user, case, "EV-9751", ["Windmill"])
    assert second.get(search, {"q": "Windmill"}).json()["results"]
    assert not second.get(search, {"q": "Northwind"}).json()["results"]
    assert second.get(endpoint).status_code == 404
    assert device.get(f"{V1}/changes").status_code == 401
    assert device.get(blob).status_code == 401
    local = _device(second, uuid.uuid4())
    assert local.get(blob).status_code == 404
    status = local.post(f"{V1}/hello", {"app_version": "0.9.20", "sync_protocol": SYNC_PROTOCOL,
                                       "schema_fingerprint": "s-1-synthetic"}, format="json").json()
    assert status["ok"] and status["status"] == "update_desktop"
    assert b"Northwind" not in local.get(f"{V1}/changes").content
