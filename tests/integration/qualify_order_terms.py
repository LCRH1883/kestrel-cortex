"""Measure "Find in the order" with the on-device model on made-up orders. Never a real order, never a database.

    python tests/integration/qualify_order_terms.py tests/fixtures/order-terms/practice

It asks the app's built-in model, through the call the app itself makes (``term_finder.ask_about``). With
``--url http://127.0.0.1:11434`` it asks the same model in a local Ollama instead, which is the app's second way.

The limits were fixed before the first run and are in tests/fixtures/order-terms/README.md. A person still has to read
the short sentences. Add --review worksheet.html to compare them with their original words offline.
"""

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

import django

MODEL = "qwen3.5:4b-q4_K_M"
RIGHT, FOUND, DATES, EMPTY_ORDERS, ENOUGH = 0.85, 0.80, 0.90, 0.10, 60


def read(path: Path):
    parties, pages, expected, target = [], [], [], None
    for line in path.read_text(encoding="utf-8").splitlines():
        if line == "parties":
            target = parties
        elif line == "expect":
            target = expected
        elif line == "page":
            target = []
            pages.append(target)
        elif target is not None:
            target.append(line)
    cells = lambda rows: [[c.strip() for c in row.split("|")] for row in rows if row.strip()]  # noqa: E731
    return cells(parties), [(i, "\n".join(p)) for i, p in enumerate(pages, 1)], cells(expected)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--review", type=Path, help="write a local worksheet for human review of synthetic descriptions")
    parser.add_argument("--url", help="ask a local Ollama here instead of the app's built-in model")
    args = parser.parse_args()
    django.setup()
    from caseorg_core.ai.models import AiProfile
    from caseorg_core.ai.services import embedded
    from caseorg_core.ai.services.mention_candidates import NameTerm, name_index
    from caseorg_legal.applications import order_paragraphs, order_reading as reading, term_asking, term_finder, term_screening

    if args.url:
        model = AiProfile(name="Practice", kind=AiProfile.Kind.LOCAL_OLLAMA, destination="local_ai", base_url=args.url,
                          model_id=MODEL, timeout_s=300)
    else:
        if embedded.MODEL_ID.split("@")[0] != MODEL or not embedded.available():
            sys.exit("The app's built-in model is not available here. Use --url to ask a local Ollama.")
        model = AiProfile(name="Practice", kind=term_finder.BUILT_IN, destination="local_ai", model_id=embedded.MODEL_ID)

    n = dict.fromkeys(("orders", "expected", "suggested", "right", "found", "not_in_order", "wrong_date", "wrong_person",
                       "dated", "date_given", "date_left", "person_left", "empty", "empty_hit", "not_required",
                       "refused", "unanswered", "pages_with_omissions"), 0)
    review_rows = []
    started = time.monotonic()
    for path in sorted(args.folder.glob("*.txt")):
        parties, pages, expected = read(path)
        names = name_index([NameTerm(i, value) for i, p in enumerate(parties, 1) for value in p[:2] if value])
        people = [reading.Person(i, i, p[2]) for i, p in enumerate(parties, 1)]
        units, omitted = term_screening.for_model(pages)
        n["pages_with_omissions"] += len(omitted)
        answer = term_finder.ask_about(units, model, json.loads)
        n["orders"] += 1
        n["expected"] += len(expected)
        n["dated"] += sum(day[:1].isdigit() for _, day, _ in expected)
        n["refused"] += answer.refused
        n["unanswered"] += answer.unanswered
        n["not_required"] += len(reading.numbered(pages)) - len({e[0].split("(")[0] for e in expected if e[0] != "-"})
        waiting = list(expected)
        print(f"\n{path.name}")
        for position, sentence in sorted(answer.chosen.items()):
            unit = units[position]
            due = reading.due(unit.words)
            who = reading.who(unit.words, names, people, unit.ordered)
            got = (unit.paragraph or "-", due.day or ("?" if due.ask else "-"), parties[who - 1][0] if who else "-")
            n["suggested"] += 1
            n["not_in_order"] += not reading.in_order(unit.words, unit.page, pages)
            here = [e for e in waiting if e[0] == got[0]]
            match = next((e for e in here if e[1] == got[1]), here[0] if here else None)
            note = "not required"
            if match:
                waiting.remove(match)
                n["right"] += 1
                n["found"] += 1
                note = ""
                if match[1][:1].isdigit():
                    n["date_given"] += got[1] == match[1]
                if got[1][:1].isdigit() and got[1] != match[1]:
                    n["wrong_date"] += 1
                    note += " WRONG DATE"
                elif got[1] != match[1]:
                    n["date_left"] += 1
                if got[2] != "-" and got[2] != match[2]:
                    n["wrong_person"] += 1
                    note += " WRONG PERSON"
                elif got[2] != match[2]:
                    n["person_left"] += 1
            description = reading.short(sentence, unit.words, names)
            review_rows.append((path.stem, unit.page, got[0], unit.words, description, got[2], got[1]))
            print(f"  {' '.join(got):50} {description}{f'  <- {note.strip()}' if note else ''}")
        for missed in waiting:
            print(f"  missed: {' | '.join(missed)}")
        if not expected:
            n["empty"] += 1
            n["empty_hit"] += bool(answer.chosen)
    if args.review:
        from order_review import worksheet

        worksheet(args.review, review_rows)
    share = lambda a, b: a / b if b else 1.0  # noqa: E731
    checks = {
        "words in the order": n["not_in_order"] == 0,
        "no wrong date": n["wrong_date"] == 0,
        "no wrong person": n["wrong_person"] == 0,
        "right": share(n["right"], n["suggested"]) >= RIGHT,
        "found": share(n["found"], n["expected"]) >= FOUND,
        "dates given": share(n["date_given"], n["dated"]) >= DATES,
        "orders that require nothing": share(n["empty_hit"], n["empty"]) <= EMPTY_ORDERS,
        "every paragraph answered": n["unanswered"] == 0,
    }
    code = hashlib.sha1(b"".join(Path(m.__file__).read_bytes() for m in (order_paragraphs, reading, term_asking, term_finder, term_screening))).hexdigest()
    print("\n" + json.dumps({**n, "seconds": round(time.monotonic() - started), "model": MODEL,
                             "asked": "local Ollama" if args.url else "built-in", "code": code}, indent=1))
    for name, ok in checks.items():
        print(f"{'pass' if ok else 'FAIL'}  {name}")
    if min(n["expected"], n["not_required"]) < ENOUGH:
        print(f"Too few examples to count: at least {ENOUGH} required and {ENOUGH} not required.")
    print("Human review of the descriptions is required separately.")
    sys.exit(not all(checks.values()) or min(n["expected"], n["not_required"]) < ENOUGH)


if __name__ == "__main__":
    main()
