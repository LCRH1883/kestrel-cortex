import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

pytestmark = pytest.mark.django_db
URL = "/api/settings/list-preferences"


@pytest.fixture
def user(db):
    return get_user_model().objects.create_user(username="list-viewer")


def test_list_preferences_survive_new_session_and_reset_only_one_list(user):
    client = APIClient()
    assert client.get(URL).status_code in (401, 403)
    client.force_authenticate(user)
    prefs = {"list:A:documents": '{"sort":"Date"}', "list:B:documents": '{"query":"demo"}'}
    body = {"username": user.get_username(), "changes": prefs}
    assert client.patch(URL, body, format="json").status_code == 200
    reopened = APIClient()
    reopened.force_authenticate(user)
    assert reopened.get(URL).json() == prefs
    reopened.force_authenticate(get_user_model().objects.create_user(username="another-viewer"))
    assert reopened.get(URL).json() == {}
    assert reopened.patch(URL, body, format="json").status_code == 403
    body["changes"] = {"list:A:documents": None}
    assert client.patch(URL, body, format="json").status_code == 200
    assert client.get(URL).json() == {"list:B:documents": prefs["list:B:documents"]}


def test_invalid_preference_batch_is_rejected(user):
    client = APIClient()
    client.force_authenticate(user)
    changes = {"list:A": "ok", "list:B": "x" * 16385}
    assert client.patch(URL, {"username": user.get_username(), "changes": changes}, format="json").status_code == 400
    assert client.get(URL).json() == {}
