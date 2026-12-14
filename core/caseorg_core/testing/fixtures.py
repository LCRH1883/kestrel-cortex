"""Shared pytest plugin for Kestrel Cortex / Cortex Case tests."""

import pytest


@pytest.fixture(autouse=True)
def isolated_vault(settings, tmp_path):
    """Every test gets its own vault; tests never touch the real one."""
    settings.VAULT_DIR = tmp_path / "vault"
    (settings.VAULT_DIR / "tmp").mkdir(parents=True)
    return settings.VAULT_DIR
