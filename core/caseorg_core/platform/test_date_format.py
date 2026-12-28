"""Settings → Date format: one choice per installation, read with the time zone rules at start-up."""

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.platform.models import DisplaySettings

pytestmark = pytest.mark.django_db


@pytest.fixture
def signed_in():
    user = get_user_model().objects.create_user("datefmt", password="a-long-test-password")
    c = APIClient()
    c.force_authenticate(user)
    return c


def test_default_names_the_month_and_time_zone_carries_it():
    assert APIClient().get("/api/time-zone").json()["date_format"] == "D MMM YYYY"


def test_each_style_can_be_chosen_and_is_stored_once(signed_in):
    body = signed_in.get("/api/settings/date-format").json()
    assert body == {"date_format": "D MMM YYYY",
                    "choices": ["YYYY-MM-DD", "DD/MM/YYYY", "MM/DD/YYYY", "D MMM YYYY"]}
    for style in body["choices"]:
        resp = signed_in.patch("/api/settings/date-format", {"date_format": style}, format="json")
        assert resp.status_code == 200 and resp.json()["date_format"] == style
        assert APIClient().get("/api/time-zone").json()["date_format"] == style
    assert DisplaySettings.objects.count() == 1


def test_unknown_style_is_refused_and_needs_sign_in(signed_in):
    resp = signed_in.patch("/api/settings/date-format", {"date_format": "YY.M.D"}, format="json")
    assert resp.status_code == 400
    assert APIClient().patch("/api/settings/date-format", {"date_format": "DD/MM/YYYY"},
                             format="json").status_code in (401, 403)
