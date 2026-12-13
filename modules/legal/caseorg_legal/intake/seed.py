"""Demo data: intake adds no demo rows, but removes pleading drafts made in demo cases so they can be deleted."""

from .models import PleadingDraft, PleadingDraftParty


def remove_synthetic() -> int:
    drafts = PleadingDraft.objects.filter(proceeding__is_synthetic=True)
    PleadingDraftParty.objects.filter(draft__in=drafts).delete()
    return drafts.delete()[0]
