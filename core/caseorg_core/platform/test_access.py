"""``can``: today's answers, which must not change while there is one owner."""

from types import SimpleNamespace

import pytest
from django.contrib.auth.models import AnonymousUser

from caseorg_core.cases.models import Membership, Proceeding
from caseorg_core.platform import access


def person(**flags):
    return SimpleNamespace(**{"is_authenticated": True, "is_active": True, "is_staff": False, "is_superuser": False,
                              **flags})


@pytest.mark.parametrize("action", sorted(access.ACTIONS))
@pytest.mark.parametrize("actor", [None, AnonymousUser(), object()])
def test_nobody_may_do_anything_without_signing_in(action, actor):
    assert access.can(actor, action, None) is False


@pytest.mark.parametrize("action", sorted(access.CASE_ACTIONS))
def test_anyone_signed_in_may_work_on_every_case(action):
    assert access.can(person(), action, object()) is True


def test_installation_actions_keep_their_rules():
    assert not access.can(person(), access.SEE_ACTIVITY)
    assert access.can(person(is_staff=True), access.SEE_ACTIVITY)
    assert access.can(person(is_superuser=True), access.SEE_ACTIVITY)
    assert not access.can(person(is_staff=True), access.UPDATE_SERVER)
    assert access.can(person(is_superuser=True), access.UPDATE_SERVER)
    assert not access.can(person(is_superuser=True, is_active=False), access.UPDATE_SERVER)
    assert not access.can(person(is_staff=True), access.RESTORE_BACKUP)
    assert access.can(person(is_superuser=True), access.RESTORE_BACKUP)


def test_a_misspelt_action_is_an_error():
    with pytest.raises(ValueError):
        access.can(person(is_superuser=True), "case.veiw")


@pytest.mark.django_db
def test_memberships_are_a_placeholder_and_change_nothing(django_user_model):
    guest = django_user_model.objects.create_user("guest", password="a-long-test-password")
    case = Proceeding.objects.create(code="T1", label="Test case")
    Membership.objects.create(user=guest, proceeding=case, role=Membership.Role.GUEST)
    assert access.can(guest, access.CHANGE_CASE, case) is True
