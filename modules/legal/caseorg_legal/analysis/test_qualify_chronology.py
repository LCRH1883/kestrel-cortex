"""Pytest qualification gate for broadened chronology date & spreadsheet handling."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from caseorg_core.extraction.tests import client, user  # noqa: F401
from .test_evidence_matching import receipt_case  # noqa: F401


def _load_qualify_module():
    path = Path("/app/tests/integration/qualify_chronology.py")
    if not path.exists():
        path = Path(__file__).resolve().parents[4] / "tests" / "integration" / "qualify_chronology.py"
    spec = importlib.util.spec_from_file_location("qualify_chronology", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    import sys

    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_chronology_synthetic_qualification_passes(user, receipt_case):  # noqa: F811
    mod = _load_qualify_module()
    report = mod.run_qualification(user, receipt_case)
    failures = [c for c in report["cases"] if not c["passed"]]
    assert report["ambiguous_leaked_to_timeline"] == 0, failures
    assert report["unlinked_accepted_events"] == 0, failures
    assert report["failed"] == 0, failures
    assert report["qualified"] is True
    assert report["total_cases"] >= 19
    assert report["events_accepted"] >= 50
    assert report["kept_out_of_timeline_undated"] >= 18
