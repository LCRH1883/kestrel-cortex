from django.db import migrations


def reset_graph_delta_links(apps, schema_editor):
    """Restart Outlook folder sync from the beginning.

    Earlier delta links were started with ``$top``, which Graph treats as a cap on
    the whole initial sync, so only the newest messages of each folder arrived.
    Clearing the cursor makes the next sync walk the full folder; messages already
    archived are skipped, so nothing is imported twice.
    """
    MailSyncState = apps.get_model("correspondence", "MailSyncState")
    MailSyncState.objects.filter(account__kind="microsoft_graph").exclude(delta_link="").update(delta_link="")


class Migration(migrations.Migration):
    dependencies = [("correspondence", "0015_mail_account_sent_folders")]

    operations = [migrations.RunPython(reset_graph_delta_links, migrations.RunPython.noop)]
