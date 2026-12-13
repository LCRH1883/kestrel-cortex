"""Activity (audit) log: an append-only record of who did what. ``audit.record(...)`` never raises."""


def record(actor, action: str, **kwargs):
    from .service import record as _record

    return _record(actor, action, **kwargs)
