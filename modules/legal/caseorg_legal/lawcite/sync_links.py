"""Citation links in drafts across synced copies (sync S3).

A draft's text holds in-app citation links with this database's ids (see ``links.py``):
``/c/<code>/authorities?id=12&pin=3`` and ``/c/<code>/legislation?section=45`` (or ``?inst=7``).
Another copy numbers its rows differently, so the ids are rewritten as the revision syncs:

- leaving the hub, each id becomes the row's sync uuid (``id=0190…``);
- arriving on a desktop, each sync uuid becomes that desktop's id for the same row.

Anything that cannot be resolved (an external link, a row the desktop does not have) is left exactly as
it is. Registered with ``caseorg_core.sync.hooks`` from ``LawciteConfig.ready``; core never imports this.
"""

from __future__ import annotations

import re
import uuid

from django.apps import apps

from caseorg_core.sync import hooks
from caseorg_core.sync.identity import pk_for_uuid, uuid_for_pk

# Which model each query parameter names, per kind of link.
PARAMS = {
    "authorities": {"id": "authorities.Authority", "pin": "authorities.AuthorityPinpoint"},
    "legislation": {"section": "legislation.Section", "inst": "legislation.Instrument"},
}
TEXT_FIELDS = (("drafts.WorkingRevision", "text"),)

_URL = re.compile(r"/c/[^/\s?#()\[\]<>\"']+/(authorities|legislation)/?\?[^\s()\[\]<>\"']*")
_PARAM = re.compile(r"(?<=[?&;])(id|pin|section|inst)=([^&\s#;]+)")


def _rewrite(text: str, convert) -> str:
    def one_url(m: re.Match) -> str:
        names = PARAMS[m.group(1)]

        def one_param(p: re.Match) -> str:
            label = names.get(p.group(1))
            if label is None:
                return p.group(0)
            new = convert(apps.get_model(label), p.group(2))
            return p.group(0) if new is None else f"{p.group(1)}={new}"

        return _PARAM.sub(one_param, m.group(0))

    return _URL.sub(one_url, text)


def _to_uuid(model, value: str) -> str | None:
    if not value.isdigit():
        return None
    found = uuid_for_pk(model, int(value))
    return str(found) if found else None


def _to_local(model, value: str) -> str | None:
    try:
        sync_uuid = uuid.UUID(value)
    except ValueError:
        return None
    pk = pk_for_uuid(model, sync_uuid)
    return None if pk is None else str(pk)


def export_links(text: str) -> str:
    """Local ids → sync uuids."""
    return _rewrite(text, _to_uuid)


def import_links(text: str) -> str:
    """Sync uuids → this copy's ids."""
    return _rewrite(text, _to_local)


def register() -> None:
    for model_label, field_name in TEXT_FIELDS:
        hooks.register_text_rewriter(model_label, field_name, export_fn=export_links, import_fn=import_links)
