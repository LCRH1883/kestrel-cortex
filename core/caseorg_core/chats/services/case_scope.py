"""Case scope (scope_models): which stretches of time are out of scope, and filters that keep them out.

The switched-on windows cut time into **folds**: maximal stretches that are out of scope for the same reason, either
one Excluded window ("excluded") or no Included window ("not_included"). Each fold has a stable key built from its
bounds, so a fold opened in the timeline (``?scope_open=``) stays open while the windows stay the same.

Messages without a time are never out of scope. Nothing here writes, except ``add`` / ``change`` / ``remove``.
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from ..models import ChatScope, ChatScopeLog

EXCLUDED = "excluded"
NOT_INCLUDED = "not_included"


@dataclass(frozen=True)
class Fold:
    key: str
    start: datetime | None  # inclusive; None = from the beginning
    end: datetime | None  # exclusive; None = to the end
    status: str  # EXCLUDED | NOT_INCLUDED
    scope: ChatScope | None  # the Excluded window; None for time outside every Included window

    def contains(self, at: datetime) -> bool:
        return (self.start is None or at >= self.start) and (self.end is None or at < self.end)

    def q(self, field: str = "sent_at", offset: timedelta = timedelta(0)) -> Q:
        """Messages in this fold, with their chat's clock correction ``offset`` (``at`` = field + offset)."""
        q = Q(**{f"{field}__isnull": False})
        if self.start is not None:
            q &= Q(**{f"{field}__gte": self.start - offset})
        if self.end is not None:
            q &= Q(**{f"{field}__lt": self.end - offset})
        return q

    def payload(self) -> dict:
        s = self.scope
        return {"key": self.key, "status": self.status, "start": self.start, "end": self.end,
                "scope": s.id if s else None, "name": s.name if s else ""}


def _ms(at: datetime | None) -> str:
    return "" if at is None else str(int(at.timestamp() * 1000))


def _covers(w: ChatScope, lo: datetime | None, hi: datetime | None) -> bool:
    """Whether window ``w`` covers the elementary stretch [lo, hi) (never cut by an end of ``w``)."""
    return ((w.start is None or (lo is not None and w.start <= lo))
            and (w.end is None or (hi is not None and hi <= w.end)))


class CaseScope:
    def __init__(self, windows: list[ChatScope]):
        self.windows = [w for w in windows if w.enabled and w.removed_at is None]
        self.folds = self._folds()
        self._starts = [f.start or datetime.min.replace(tzinfo=UTC) for f in self.folds]

    def __bool__(self) -> bool:
        return bool(self.folds)

    def _folds(self) -> list[Fold]:
        if not self.windows:
            return []
        includes = [w for w in self.windows if w.mode == ChatScope.Mode.INCLUDE]
        excludes = sorted((w for w in self.windows if w.mode == ChatScope.Mode.EXCLUDE),
                          key=lambda w: (w.start is not None, w.start or datetime.min.replace(tzinfo=UTC), w.id))
        bounds = sorted({b for w in self.windows for b in (w.start, w.end) if b is not None})
        edges: list[datetime | None] = [None, *bounds, None]
        runs: list[list] = []  # [reason, lo, hi]
        for lo, hi in zip(edges, edges[1:]):
            out = next((w for w in excludes if _covers(w, lo, hi)), None)
            reason = (EXCLUDED, out) if out else (
                (NOT_INCLUDED, None) if includes and not any(_covers(w, lo, hi) for w in includes) else None)
            if reason is None:
                continue
            if runs and runs[-1][0] == reason and runs[-1][2] == lo:
                runs[-1][2] = hi
            else:
                runs.append([reason, lo, hi])
        return [Fold(f"{_ms(lo)}_{_ms(hi)}", lo, hi, status, w) for (status, w), lo, hi in runs]

    def fold_at(self, at: datetime | None) -> Fold | None:
        if at is None or not self.folds:
            return None
        i = bisect_right(self._starts, at) - 1
        return self.folds[i] if i >= 0 and self.folds[i].contains(at) else None

    def out_q(self, field: str = "sent_at", offset: timedelta = timedelta(0), *, folds=None) -> Q | None:
        """Messages out of scope (in ``folds``, default all), or None when there are none."""
        folds = self.folds if folds is None else folds
        if not folds:
            return None
        q = Q()
        for f in folds:
            q |= f.q(field, offset)
        return q


def for_case(proceeding) -> CaseScope:
    return CaseScope(list(ChatScope.objects.filter(proceeding=proceeding, removed_at__isnull=True)))


# ------------------------------------------------------------------ chats of evidence: search and AI


def out_messages(proceeding, scope: CaseScope | None = None, *, version_ids=None):
    """Filed chat messages of ``proceeding`` that are out of scope (a ChatMessage queryset), or None.

    Every visible chat version counts (an older version kept after a file was replaced is searched too), each with
    its own clock correction."""
    from ..models import ChatMessage, ChatSource

    scope = for_case(proceeding) if scope is None else scope
    if not scope:
        return None
    from . import visible

    sources = ChatSource.objects.filter(version__in=visible.chat_versions(proceeding))
    if version_ids is not None:
        sources = sources.filter(version_id__in=list(version_ids))
    q = Q()
    found = False
    for version_id, offset in sources.values_list("version_id", "clock_offset_seconds"):
        q |= Q(run__version_id=version_id) & scope.out_q(offset=timedelta(seconds=offset))
        found = True
    return ChatMessage.objects.filter(q) if found else None


def out_block_query(proceeding):
    """The ids of out-of-scope chat message blocks as a subquery (for ``exclude(pk__in=...)``), or None."""
    found = out_messages(proceeding)
    return None if found is None else found.values("block_id")


def out_blocks(proceeding, block_ids, *, version_ids=None) -> set[int]:
    """Ids among ``block_ids`` of text blocks that are out-of-scope chat messages."""
    found = out_messages(proceeding, version_ids=version_ids)
    if found is None:
        return set()
    return set(found.filter(block_id__in=list(block_ids)).values_list("block_id", flat=True))


# ------------------------------------------------------------------ changes, each logged


def _log(scope: ChatScope, action: str, user) -> None:
    ChatScopeLog.objects.create(scope=scope, action=action, name=scope.name, mode=scope.mode, start=scope.start,
                                end=scope.end, enabled=scope.enabled, created_by=_user(user))


def _user(user):
    return user if getattr(user, "pk", None) else None


@transaction.atomic
def add(proceeding, user, *, mode: str, start, end, name: str = "", enabled: bool = True) -> ChatScope:
    scope = ChatScope.objects.create(proceeding=proceeding, mode=mode, start=start, end=end, name=name.strip()[:200],
                                     enabled=enabled, created_by=_user(user))
    _log(scope, ChatScopeLog.Action.ADDED, user)
    return scope


@transaction.atomic
def change(scope: ChatScope, user, **fields) -> ChatScope:
    """Update ``fields`` (name, mode, start, end, enabled). Logged as on / off when only the switch moved."""
    if "name" in fields:
        fields["name"] = (fields["name"] or "").strip()[:200]
    moved = {k: v for k, v in fields.items() if getattr(scope, k) != v}
    if not moved:
        return scope
    for k, v in moved.items():
        setattr(scope, k, v)
    scope.save()
    action = ((ChatScopeLog.Action.ON if scope.enabled else ChatScopeLog.Action.OFF) if set(moved) == {"enabled"}
              else ChatScopeLog.Action.CHANGED)
    _log(scope, action, user)
    return scope


@transaction.atomic
def remove(scope: ChatScope, user) -> None:
    scope.removed_at = timezone.now()
    scope.removed_by = _user(user)
    scope.save(update_fields=["removed_at", "removed_by", "updated_at"])
    _log(scope, ChatScopeLog.Action.REMOVED, user)


def payload(scope: ChatScope) -> dict:
    return {"id": scope.id, "name": scope.name, "mode": scope.mode, "start": scope.start, "end": scope.end,
            "enabled": scope.enabled, "created_at": scope.created_at, "updated_at": scope.updated_at}


def log_payload(entry: ChatScopeLog) -> dict:
    return {"id": entry.id, "scope": entry.scope_id, "action": entry.action, "name": entry.name, "mode": entry.mode,
            "start": entry.start, "end": entry.end, "enabled": entry.enabled, "at": entry.created_at,
            "by": entry.created_by.get_username() if entry.created_by else None}
