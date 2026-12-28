"""Measure the AI suggestion for "Do these two agree?" on made-up pairs of statements in English and Korean.

    python tests/integration/qualify_statement_answers.py [--set practice] [--misses 10]

It needs the on-device model; no database, no case data, and it saves nothing. The limits below were written before the
first run. A language may be switched on (CASEORG_STATEMENT_ANSWER_LANGUAGES) only when a set by somebody who has not
seen the code, used for the first time, passes all of them, for "agrees" and for "conflicts" each:

- SHOWN: at least 60 suggestions of that answer;
- RIGHT: at least 90 in 100 of them right;
- OPPOSITE: at most 2 in 100 of them the opposite of what is right (the worst fault);

and for the language as a whole:

- NOISE: a suggestion on at most 10 in 100 pairs that settle nothing.

It exits with 1 when a language is on in the app and does not pass here.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "tests" / "fixtures" / "statement-answers"
SHOWN, RIGHT, OPPOSITE, NOISE = 60, 0.90, 0.02, 0.10
DECISIVE = ("agrees", "conflicts")


def entries(folder: Path, language: str) -> list[dict]:
    path = folder / f"{language}.jsonl"
    return [json.loads(line) for line in path.read_text("utf-8").splitlines() if line] if path.exists() else []


def judge(results: list[tuple[str, str | None]]) -> tuple[bool, list[str]]:
    """(passes, lines) for (what is right, what was suggested) of one language."""
    seen, passes, lines = Counter(results), True, []
    for answer in DECISIVE:
        opposite, = set(DECISIVE) - {answer}
        shown = sum(n for (_, given), n in seen.items() if given == answer)
        right, against = seen[answer, answer], seen[opposite, answer]
        ok = shown >= SHOWN and right >= RIGHT * shown and against <= OPPOSITE * shown
        passes &= ok
        of = sum(n for (expected, _), n in seen.items() if expected == answer)
        lines.append(f"  {answer:10} shown {shown:3}  right {right:3}  opposite {against:2}  found {right} of {of}"
                     f"  -> {'passes' if ok else 'does not pass'}")
    unsettled = sum(n for (expected, _), n in seen.items() if expected == "not_settled")
    noise = sum(n for (expected, given), n in seen.items() if expected == "not_settled" and given)
    ok = bool(unsettled) and noise <= NOISE * unsettled
    lines.append(f"  noise      {noise} of {unsettled} pairs that settle nothing -> {'passes' if ok else 'does not pass'}")
    return passes and ok, lines


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", default="practice", help="a folder in tests/fixtures/statement-answers")
    parser.add_argument("--raw", default="", help="also write what the model made of each pair to this file (JSON lines)")
    parser.add_argument("--misses", type=int, default=0, help="also print this many wrong or missed pairs per language")
    args = parser.parse_args()
    for part in ("apps/legal/backend", "core", "modules/legal"):
        sys.path.insert(0, str(ROOT / part))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()
    from caseorg_core.ai.services import embedded
    from caseorg_legal.analysis.services import statement_ai_answer as ai
    from caseorg_legal.analysis.services.language_switch import switched_on

    if not embedded.available():
        print("The on-device model is not here. Nothing was measured.")
        return 2
    print(f"{ai.RULE}, {embedded.MODEL_ID}, set {args.set}, sure enough at {ai.SURE_ENOUGH}")
    on, failed = switched_on(ai.SWITCH), False
    for language in ("en", "ko"):
        pairs = entries(FOLDER / args.set, language)
        results, wrong = [], []
        for pair in pairs:
            asked = []

            def choose(messages, answers, asked=asked):
                asked.append(embedded.choose(messages, answers))
                return asked[-1]

            given = ai.ask_model(tuple(pair["first"]), tuple(pair["second"]), choose=choose)
            if args.raw:
                with open(args.raw, "a", encoding="utf-8") as file:
                    file.write(json.dumps({**pair, "language": language, "given": given, "asked": asked}, ensure_ascii=False) + "\n")
            results.append((pair["expect"], given))
            if given != (pair["expect"] if pair["expect"] in DECISIVE else None):
                wrong.append(f"    {pair['first'][0]} | {pair['second'][0]} | right {pair['expect']}, suggested {given}")
        passes, lines = judge(results)
        print(f"{language}: {len(pairs)} pairs -> {'may be on' if passes else 'must be off'},"
              f" is {'on' if language in on else 'off'} in the app")
        print("\n".join([*lines, *wrong[:args.misses]]))
        failed |= language in on and not passes
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
