"""How a merge record (``PartyMerge``, ``ThingMerge``) names the rows it moved, so it can be undone on any copy of the
case: a row has another id on every copy, and only its sync id is the same everywhere."""

from __future__ import annotations

from caseorg_core.sync import identity


def written(model, pk, *field) -> list:
    """[model label, this copy's id, field, sync id, this copy]. Records made by an older version end after the field."""
    return [model._meta.label, pk, *field, str(identity.uuid_for_pk(model, pk) or ""), _this_copy()]


def here(model, pk, uuid: str = "", copy: str = ""):
    """This copy's id for a row named by ``written``; None when the row isn't here. The copy that wrote it goes by its
    own id: sync may since have given the row the server's sync id."""
    if not uuid or copy == _this_copy():
        return pk
    return identity.pk_for_uuid(model, uuid)


def _this_copy() -> str:
    return str(identity.current_replica().uuid)
