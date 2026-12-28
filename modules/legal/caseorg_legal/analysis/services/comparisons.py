"""Source visibility for comparison reads and scoped sync."""

from django.db.models import Q

from caseorg_core.chronology.models import EventAccount
from caseorg_core.chronology.services import View
from caseorg_core.review import policy
from caseorg_core.sync.export_scope import register_model_scope

from ..models import StatementComparison, StatementPairAnswer


def accounts_in(proceeding):
    return EventAccount.objects.filter(event__links__proceeding=proceeding).filter(
        Q(proceeding=proceeding) | Q(proceeding__isnull=True),
    ).select_related(
        "event", "party", "anchor__version__evidence_item", "evidence_use__claim",
        "evidence_use__anchor__version__evidence_item",
    )


def permitted(account, view, actor):
    if not view.account_visible(account):
        return False
    return source_allowed(account, view, actor)


def source_allowed(record, view, actor):
    use = record.evidence_use
    anchor = use.anchor if use else record.anchor
    if anchor is None:
        return True
    acquisition = use.acquisition if use and use.proceeding_id == view.proceeding.id else None
    return policy.decide(actor, view.proceeding, version=anchor.version, acquisition=acquisition).allowed


def permitted_sources(records, view, actor):
    """The ids of ``records`` whose passage may be opened: ``source_allowed`` for many at once, in a fixed number of
    queries. A use of this case also needs its own copy to be open here."""
    if not policy.can(actor, policy.READ_EVIDENCE, view.proceeding):
        return {r.pk for r in records if (r.evidence_use.anchor if r.evidence_use else r.anchor) is None}
    own = {r.evidence_use.acquisition_id for r in records
           if r.evidence_use and r.evidence_use.proceeding_id == view.proceeding.id and r.evidence_use.acquisition_id}
    copies = {pk: (item, blob) for pk, item, blob in policy.ui_acquisitions(view.proceeding).filter(
        pk__in=own).values_list("pk", "evidence_item_id", "blob_id")} if own else {}
    allowed = set()
    for record in records:
        use = record.evidence_use
        anchor = use.anchor if use else record.anchor
        copy = use.acquisition_id if use and use.proceeding_id == view.proceeding.id else None
        if anchor is None or (view.sc.sources_visible(use=use, anchor=anchor) and (
                copy is None or copies.get(copy) == (anchor.version.evidence_item_id, anchor.version.blob_id))):
            allowed.add(record.pk)
    return allowed


def exact_accounts(proceeding):
    return accounts_in(proceeding).filter(
        Q(anchor__quote__gt="") | Q(evidence_use__anchor__quote__gt=""),
    )


def _visible_groups(group_ids):
    visible = set()
    groups = StatementComparison.objects.filter(pk__in=group_ids).select_related("proceeding", "created_by")
    for group in groups:
        accounts = list(exact_accounts(group.proceeding).filter(pk__in=group.accounts.values("pk")))
        view = View(group.proceeding)
        if len(accounts) == group.account_count and all(
            permitted(account, view, group.created_by) for account in accounts
        ):
            visible.add(group.pk)
    return visible


def _visible_members(member_ids):
    through = StatementComparison.accounts.through
    members = through.objects.filter(pk__in=member_ids)
    parents = set(members.values_list("statementcomparison_id", flat=True))
    return set(members.filter(statementcomparison_id__in=_visible_groups(parents)).values_list("pk", flat=True))


def _visible_answers(answer_ids):
    """An answer names two statements and may quote them: it goes only where its whole group may go."""
    given = StatementPairAnswer.objects.filter(pk__in=answer_ids)
    parents = set(given.values_list("comparison_id", flat=True))
    return set(given.filter(comparison__in=_visible_groups(parents)).values_list("pk", flat=True))


def register_sync_scope():
    paths = ("anchor__version__evidence_item", "evidence_use__anchor__version__evidence_item")
    register_model_scope(
        StatementComparison._meta.label, ("proceeding",),
        tuple(f"accounts__{path}" for path in paths), _visible_groups,
    )
    register_model_scope(
        StatementComparison.accounts.through._meta.label, ("statementcomparison__proceeding",),
        tuple(f"eventaccount__{path}" for path in paths), _visible_members,
    )
    register_model_scope(
        StatementPairAnswer._meta.label, ("comparison__proceeding",),
        tuple(f"{side}__{path}" for side in ("first", "second") for path in paths), _visible_answers,
    )
