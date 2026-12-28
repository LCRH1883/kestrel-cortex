"""The older list of places that use one item, as the record-link picker reads it. Screens use ``documents.api_uses``."""

from caseorg_core.documents import item_uses

# The picker resolves these itself, to check their classifications.
RESOLVED_BY_PICKER = {"email": "mail", "letter": "letter"}


def overview_groups(proceeding, item, *, record_ids=None, user=None):
    """``record_ids``: the picker's sets, which get the emails and letters instead of rows. Drafts need a ``user``.
    A provider that fails raises, as this list has nowhere to say that it is not whole."""
    uses = item_uses.shown(user, proceeding, [item], strict=True).uses.get(item.pk, [])
    if record_ids is not None:
        for row in uses:
            if row["kind"] in RESOLVED_BY_PICKER:
                record_ids[RESOLVED_BY_PICKER[row["kind"]]].add(row["record"])
        uses = [row for row in uses if row["kind"] not in RESOLVED_BY_PICKER]
    return [{"heading": group["heading"], "links": [{key: row[key] for key in ("url", "reference", "title")}
                                                    for row in group["links"]]}
            for group in item_uses.older_groups(uses)]
