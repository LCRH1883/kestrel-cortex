"""Measure the checks of "What might be wrong" that read words, on made-up suggestions in English and Korean.

    dist/qa/t.sh python /app/tests/integration/qualify_suggestion_checks.py [--set blind | --set numbers] [--misses 5]

It needs no database, no model and no case data. Each entry of ``tests/fixtures/suggestion-checks`` has a suggestion, a
passage and the codes that should appear; an evidence link has a fact, a passage and its writer. ``--set`` names a folder in it with another set. For each check and language:

- right: warnings shown that should be shown, of all shown;
- missed: planted faults that were not shown;
- noise: clean suggestions with at least one warning (per language, for all checks together).

A check may be on in a language with at least 60 shown, 95% right, and noise on at most 1 clean suggestion in 20. One
that misses this belongs in ``OFF`` of ``suggestion_checks`` or ``suggestion_link_checks``: it then counts as not run there. The script measures every check,
also those that are off, and exits with 1 when one is on in the app that does not pass. A pass does not switch a check
on: that needs a set by somebody who has not seen the code, used for the first time.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path

FOLDER = Path(__file__).resolve().parents[1] / "fixtures" / "suggestion-checks"
LANGUAGES = ("en", "ko")
SHOWN, RIGHT, NOISE = 60, 0.95, 0.05
TAKEN_OUT = {"timing", "reported"}  # measured with links-blind and then removed; the set still names them


def entries(folder: Path, language: str) -> list[dict]:
    return [json.loads(line) for line in (folder / f"{language}.jsonl").read_text("utf-8").splitlines() if line]


def shown(entry: dict) -> list[str]:
    from caseorg_core.ai.services import suggestion_checks

    if "fact" in entry:
        from caseorg_legal.analysis.services import suggestion_link_checks

        results = suggestion_link_checks.read(entry["fact"], entry["passage"], entry["writer"])
        return [r.check.code for r in results if r.check]
    if "translation" in entry:
        result = suggestion_checks.missing_numbers(entry["passage"], entry["translation"], entry["into"])
        return [result.check.code] if result.check else []
    result = suggestion_checks.read_day(entry["suggestion"]["date"], [entry["passage"]])
    return [result.check.code] if result.check else []


def measure(folder: Path, language: str, misses: int) -> bool:
    from caseorg_core.ai.services import suggestion_checks
    from caseorg_legal.analysis.services import suggestion_link_checks

    off = suggestion_checks.OFF | suggestion_link_checks.OFF
    right, wrong, missed, faults, noisy, clean = Counter(), Counter(), Counter(), Counter(), 0, 0
    examples = []
    for entry in entries(folder, language):
        expected, codes = [c for c in entry["expect"] if c not in TAKEN_OUT], shown(entry)
        faults.update(expected)
        right.update(c for c in codes if c in expected)
        wrong.update(c for c in codes if c not in expected)
        missed.update(c for c in expected if c not in codes)
        if not entry["expect"]:
            clean += 1
            noisy += bool(codes)
        if sorted(codes) != sorted(expected):
            about = entry.get("fact") or entry.get("translation") or entry["suggestion"]["date"]
            examples.append(f"    {about} | {entry['passage']} | expected {expected or 'none'}, shown {codes or 'none'}")
    noise = noisy / clean
    print(f"{language}: noise {noisy} of {clean} clean suggestions ({noise:.1%})")
    agrees = True
    for code in sorted(faults | wrong):
        total = right[code] + wrong[code]
        share = right[code] / total if total else 0
        passes = total >= SHOWN and share >= RIGHT and noise <= NOISE
        on = (code, language) not in off
        agrees &= passes or not on
        print(f"  {code:18} shown {total:3}  right {right[code]:3} ({share:.1%})  missed {missed[code]} of {faults[code]}"
              f"  -> {'may be on' if passes else 'must be off'}, is {'on' if on else 'off'} in the app")
    print("\n".join(examples[:misses]), end="\n" if examples and misses else "")
    return agrees


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--misses", type=int, default=0, help="also print this many wrong or missed entries per language")
    parser.add_argument("--set", default="", help="a folder in tests/fixtures/suggestion-checks (default: the practice set)")
    args = parser.parse_args()
    import django

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    django.setup()
    here = [language for language in LANGUAGES if (FOLDER / args.set / f"{language}.jsonl").exists()]
    return 0 if here and all([measure(FOLDER / args.set, language, args.misses) for language in here]) else 1


if __name__ == "__main__":
    sys.exit(main())
