"""Read-only background collection for Outlook connections."""

import logging
from datetime import date, timedelta

from django.db import transaction
from django.utils import timezone
from django_q.tasks import async_task

from caseorg_core.platform.rls import rls_context

from .connectors import ConnectorError, graph, sync_allowed_folders
from .connectors.sync import _effective_shared_mailbox, _sync_graph_folder, selected_folders
from .models import MailAccount, MailSyncRun

logger = logging.getLogger(__name__)
PAGE_SIZE = 25
PAGE_STALE_AFTER = timedelta(minutes=30)


def _schedule(run):
    # The ORM broker uses the same database. Commit the next task with the cursor and counters it refers to.
    async_task("caseorg_core.correspondence.jobs.run_graph_sync_page", run.pk, run.step,
               task_name=f"outlook-sync-{run.pk}-{run.step}")


def _active(run):
    return run.status == MailSyncRun.Status.RUNNING and run.updated_at > timezone.now() - PAGE_STALE_AFTER


def serialize_graph_sync(run):
    status = run.status
    errors = run.errors
    if status == MailSyncRun.Status.RUNNING and not _active(run):
        status = MailSyncRun.Status.FAILED
        errors = [*errors, "Sync was interrupted. Start it again to resume from the saved progress."]
    return {
        "id": run.pk,
        "account_id": run.account_id,
        "account_name": run.account.name,
        "status": status,
        "folders_done": run.folder_index,
        "folder_count": len(run.folders),
        "imported_count": run.imported_count,
        "skipped_count": run.skipped_count,
        "filtered_out_count": run.filtered_out_count,
        "errors": errors,
    }


@transaction.atomic
def start_graph_sync(user, account_id, *, mailbox=None, since=None):
    active = MailSyncRun.objects.select_related("account").filter(
        account_id=account_id, account__created_by=user, status=MailSyncRun.Status.RUNNING,
    ).first()
    if active and _active(active):
        _effective_shared_mailbox(active.account, mailbox)
        return active
    account = MailAccount.objects.select_for_update().get(pk=account_id, created_by=user,
                                                          kind=MailAccount.Kind.MICROSOFT_GRAPH)
    mailbox = _effective_shared_mailbox(account, mailbox)
    current = MailSyncRun.objects.filter(account=account).first()
    if current and _active(current):
        return current
    if not account.enabled:
        raise ConnectorError("This mail account is disabled.")
    if not (account.graph_tokens or account.graph_client_secret or account.secret_env_var):
        raise ConnectorError("Connect Outlook before syncing folders.")
    folders = selected_folders(account)
    if not folders:
        raise ConnectorError("Select and save at least one Outlook folder first.")
    cutoff = date.fromisoformat(graph._parse_since(since)[:10]) if since else None
    if current:
        current.delete()
    run = MailSyncRun.objects.create(account=account, folders=folders, mailbox=mailbox, since=cutoff)
    _schedule(run)
    return run


def run_graph_sync_page(run_id, step):
    with rls_context(bypass=True):
        owner = MailSyncRun.objects.filter(pk=run_id).values_list("account__created_by_id", flat=True).first()
    if owner is None:
        return
    with rls_context(actor_id=owner, destination="ui"):
        try:
            _run_page(run_id, step, owner)
        except Exception:
            logger.exception("Outlook sync run %s step %s failed", run_id, step)
            MailSyncRun.objects.filter(pk=run_id, step=step, status=MailSyncRun.Status.RUNNING).update(
                status=MailSyncRun.Status.FAILED,
                errors=["Sync was interrupted. Start it again to resume from the saved progress."],
                updated_at=timezone.now(),
            )


@transaction.atomic
def _run_page(run_id, step, owner):
    account_id = MailSyncRun.objects.filter(pk=run_id).values_list("account_id", flat=True).first()
    account = MailAccount.objects.select_for_update(of=("self",)).select_related("created_by").filter(
        pk=account_id, created_by_id=owner,
    ).first()
    run = MailSyncRun.objects.select_for_update().filter(pk=run_id, step=step, status=MailSyncRun.Status.RUNNING).first()
    if run is None or account is None:
        return
    if not account.enabled or not account.created_by.is_active or account.shared_mailbox != run.mailbox:
        run.status = MailSyncRun.Status.FAILED
        run.errors.append("The Outlook account settings changed during sync. Check them and start again.")
        run.save()
        return

    result = _sync_graph_folder(account.created_by, None, account.pk, run.folders[run.folder_index],
                                run.mailbox, run.since, PAGE_SIZE, False, max_pages=1)
    for key in ("imported", "skipped", "filtered_out"):
        field = f"{key}_count"
        setattr(run, field, getattr(run, field) + result[key])
    run.errors.extend(error["detail"] for error in result["errors"])
    if not result["has_more"]:
        run.folder_index += 1
    if run.folder_index == len(run.folders):
        run.status = MailSyncRun.Status.FAILED if run.errors else MailSyncRun.Status.COMPLETE
    run.step += 1
    run.save()
    if run.status == MailSyncRun.Status.RUNNING:
        _schedule(run)


def sync_graph_connections() -> None:
    with rls_context(bypass=True):
        accounts = list(
            MailAccount.objects.filter(
                kind=MailAccount.Kind.MICROSOFT_GRAPH, auto_sync=True, enabled=True,
                created_by__is_active=True,
            )
            .exclude(graph_tokens="", graph_client_secret="")
            .exclude(manual_sync_run__status=MailSyncRun.Status.RUNNING,
                     manual_sync_run__updated_at__gt=timezone.now() - PAGE_STALE_AFTER)
            .select_related("created_by")
        )
    for account in accounts:
        with rls_context(actor_id=account.created_by_id, destination="ui"):
            sync_allowed_folders(account.created_by, None, account, limit_per_folder=25, scheduled=True)
