"""Runs event discovery to the end for the chronology tests (no tests here)."""

from .services import timeline_discovery as discovery


def _discover_all(user, proceeding, run):
    cursor = None
    while True:
        cursor = discovery.discover(user, proceeding, run, after_block=cursor)
        if cursor is None:
            break
