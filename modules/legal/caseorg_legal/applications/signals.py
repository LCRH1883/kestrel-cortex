"""Keep applications against a group in step with the group's members.

``Application.respondents`` holds every party an application's selection covers. A group's members change when
a party's role or status changes (role groups) or a custom group's members change, so those saves re-expand
the applications of that case that chose a group.
"""

from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from caseorg_core.cases.models import PartyGroupMember, ProceedingParty


def _refresh(proceeding_id: int) -> None:
    from .services import refresh_respondents

    refresh_respondents(proceeding_id)


@receiver(post_save, sender=ProceedingParty, dispatch_uid="applications_party_saved")
@receiver(post_delete, sender=ProceedingParty, dispatch_uid="applications_party_deleted")
def _party_changed(sender, instance: ProceedingParty, **kwargs) -> None:
    _refresh(instance.proceeding_id)


@receiver(post_save, sender=PartyGroupMember, dispatch_uid="applications_member_saved")
@receiver(post_delete, sender=PartyGroupMember, dispatch_uid="applications_member_deleted")
def _member_changed(sender, instance: PartyGroupMember, **kwargs) -> None:
    _refresh(instance.group.proceeding_id)
