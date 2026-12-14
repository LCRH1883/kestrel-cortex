"""Name each court document after its current version's title (the old name is kept as another name), and give
versions saved without a title one: the first version the document's original name, later ones the name then. An
amended version that kept the title of the version before it becomes "Amended …"."""

from django.db import migrations


def forwards(apps, schema_editor):
    Family = apps.get_model("register", "DocumentFamily")
    Version = apps.get_model("register", "DocumentFamilyVersion")
    for family in Family.objects.all().iterator():
        current = (
            Version.objects.filter(family=family, is_current=True).first()
            or Version.objects.filter(family=family).order_by("-version_number").first()
        )
        title = (current.title if current else "").strip()
        if not title or title == family.display_label:
            continue
        names = [n for n in (family.other_names or []) if n.casefold() != title.casefold()]
        if family.display_label and family.display_label.casefold() not in {n.casefold() for n in names}:
            names.append(family.display_label)
        family.display_label = title
        family.other_names = names[:20]
        family.save(update_fields=["display_label", "other_names"])


def titles(apps, schema_editor):
    Family = apps.get_model("register", "DocumentFamily")
    Version = apps.get_model("register", "DocumentFamilyVersion")
    for family in Family.objects.all().iterator():
        names = list(family.other_names or [])
        for v in Version.objects.filter(family=family, title="").order_by("version_number"):
            v.title = (names[0] if v.version_number == 1 and names else family.display_label)[:300]
            v.save(update_fields=["title"])


def _amended(title: str) -> str:
    t = title.strip()
    low = t.lower()
    if low.startswith("further amended "):
        return t
    if low.startswith("amended "):
        return f"Further {t}"
    return f"Amended {t}" if t else t


def amended_titles(apps, schema_editor):
    """An amended version that kept the title of the version it amends is retitled "Amended …"."""
    Version = apps.get_model("register", "DocumentFamilyVersion")
    for v in Version.objects.filter(role="amended").select_related("predecessor").order_by("family_id", "version_number"):
        before = v.predecessor or Version.objects.filter(
            family_id=v.family_id, version_number__lt=v.version_number
        ).order_by("-version_number").first()
        if before is not None and before.title and v.title.strip() == before.title.strip():
            v.title = _amended(before.title)[:300]
            v.save(update_fields=["title"])


class Migration(migrations.Migration):
    dependencies = [("register", "0007_deleted_pleading")]
    operations = [
        migrations.RunPython(titles, migrations.RunPython.noop),
        migrations.RunPython(amended_titles, migrations.RunPython.noop),
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
