"""Things a product adds when a case is started, without core importing the product.

A product registers a callable ``(proceeding, user) -> None`` in its ``AppConfig.ready``. ``case_started`` runs
each one inside the transaction that creates the case, so a failure leaves no half-started case.
"""

from __future__ import annotations

from collections.abc import Callable

_on_started: dict[str, Callable] = {}


def on_case_started(key: str, fn: Callable) -> None:
    _on_started[key] = fn


def case_started(proceeding, user) -> None:
    for fn in list(_on_started.values()):
        fn(proceeding, user)
