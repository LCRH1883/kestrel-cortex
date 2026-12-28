"""Replay the synthetic bilingual timing cases on the embedded model, without search or database access."""

import json
import os
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1] / "fixtures/matching-sets"
FILES = {"practice": "bilingual-times-dec26.jsonl", "validation": "bilingual-times-check-dec26.jsonl"}


def cases(split):
    return [json.loads(line) for line in (ROOT / FILES[split]).read_text(encoding="utf-8").splitlines()]


def measure(read, split):
    from caseorg_legal.analysis.services.language_switch import languages_of
    from caseorg_legal.analysis.services.link_combination_fact import Turn

    def record(i, text):
        source = SimpleNamespace(run=SimpleNamespace(pk=i, version=SimpleNamespace(kind="pdf")))
        return Turn(str(i), i, "Test author", None, text, source=source)

    results = {"en": Counter(), "ko": Counter()}
    for case in cases(split):
        language, = languages_of(case["fact"])
        turns = [record(i, case[key]) for i, key in enumerate(("a", "b"))]
        answer = read(case["fact"], turns)
        counts = results[language]
        counts["valid"] += case["supported"]
        counts["shown"] += bool(answer)
        counts["right"] += case["supported"] and answer == (0, 1)
    return results


if __name__ == "__main__":
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()
    from caseorg_core.ai.services import embedded
    from caseorg_legal.analysis.services.link_combination_reading import read

    if not embedded.available():
        raise SystemExit("The on-device model is not available.")
    for split in FILES:
        for lang, result in measure(read, split).items():
            print(f"{split} {lang} right {result['right']} shown {result['shown']} valid {result['valid']}")
