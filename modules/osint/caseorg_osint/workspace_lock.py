"""Keep a backup and a permanent deletion from working on the same files at once."""

from contextlib import contextmanager

from django.db import connection

KEY = 7304150926


@contextmanager
def reading_vault():
    """Hold deletions off while a backup lists and then copies the originals."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_lock_shared(%s)", [KEY])
        try:
            yield
        finally:
            cursor.execute("SELECT pg_advisory_unlock_shared(%s)", [KEY])


def may_erase():
    """Take the lock until the caller's transaction ends, or report that a backup is running."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_xact_lock(%s)", [KEY])
        return cursor.fetchone()[0]
