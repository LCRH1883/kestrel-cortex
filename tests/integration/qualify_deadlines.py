"""Measure "Find deadlines" in Korean with the on-device model on made-up mail. Never real mail, never a database.

    python tests/integration/qualify_deadlines.py tests/fixtures/deadlines/practice-ko --url http://127.0.0.1:11434

It asks the model exactly what the app asks and reads its answer with the app's own code. ``--rules`` skips the model and
takes every sentence, to see what the rules alone find. The limits were fixed before the code was written and are in
tests/fixtures/deadlines/README.md.
"""

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

import django

MODEL = "qwen3.5:4b-q4_K_M"
RIGHT, FOUND, EMPTY, ENOUGH, ENOUGH_EMPTY = 0.85, 0.80, 0.10, 60, 30


def read(path: Path):
    sent, parts, expected, target = "", [], [], None
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("sent ") and not sent:
            sent = line[5:].strip()
        elif line in ("message", "attachment"):
            target = []
            parts.append((line, target))
        elif line == "expect":
            target = expected
        elif target is not None:
            target.append(line)
    return sent, [(kind, "\n".join(p)) for kind, p in parts], [[c.strip() for c in e.split("|", 2)] for e in expected if e.strip()]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--url", default="http://127.0.0.1:11434")
    parser.add_argument("--rules", action="store_true")
    args = parser.parse_args()
    django.setup()
    from caseorg_core.ai.models import AiProfile
    from caseorg_core.ai.services import item_text, left_out, providers
    from caseorg_legal.analysis.services.suggestion_runs import _candidates_from_text
    from caseorg_legal.court_calendar import date_titles, deadline_finder as finder, deadline_reading as reading, deadline_words_ko, deadline_dates_ko

    reading.KOREAN = True
    model = AiProfile(name="Practice", kind=AiProfile.Kind.LOCAL_OLLAMA, destination="local_ai", base_url=args.url, model_id=MODEL, timeout_s=300)
    n = dict.fromkeys(("messages", "expected", "suggested", "right", "not_in_message", "wrong_date", "wrong_time", "time_left",
                       "empty", "empty_hit", "failed"), 0)
    started = time.monotonic()
    for path in sorted(args.folder.glob("*.txt")):
        sent, parts, expected = read(path)
        passages = [{"label": f"COR-{i}", "version": 1, "page": 1, "block_id": None, "offset": offset, "quote": quote}
                    for i, (_, text) in enumerate(parts, 1) for offset, quote in item_text.pieces(text)]
        dates = {f"COR-{i}": sent for i, (kind, _) in enumerate(parts, 1) if kind == "message"}
        found = reading.sentences(left_out.split(passages)[0], dates)[:finder.MAX_SENTENCES]
        if args.rules:
            answer = [{"passage": i, "kind": "deadline", "title": ""} for i in range(1, len(found) + 1)]
        else:
            data = {"instructions": "", "passages": [{"passage": i, "label": p["label"], "quote": p.get("shown") or p["quote"]} for i, p in enumerate(found, 1)]}
            try:
                answer = _candidates_from_text(providers.adapter_for(model).complete(
                    model, finder.SELECT, json.dumps(data, ensure_ascii=False), max_tokens=2400, json_schema=finder.SCHEMA), limit=finder.MAX_FOUND)
            except Exception as exc:  # noqa: BLE001 - counted, and the message is made up
                n["failed"] += 1
                answer = []
                print(f"{path.name}: {exc}")
        n["messages"] += 1
        n["expected"] += len(expected)
        waiting, seen, rows = list(expected), set(), []
        for raw in answer:
            for item in reading.check_all(raw, found, dates, selection=True):
                if {(item["date"], item["time"], item["named"]), (item["date"], item["time"], item["quote"])} & seen:
                    continue
                seen |= {(item["date"], item["time"], item["named"]), (item["date"], item["time"], item["quote"])}
                rows.append(item)
        for item in rows:
            n["suggested"] += 1
            quote = reading.squash(item["quote"])
            n["not_in_message"] += not any(quote in reading.squash(text) for _, text in parts)
            same = [e for e in waiting if e[0] == item["date"]]
            match = next((e for e in same if reading.squash(e[2]) in quote), same[0] if same else None)
            note = "not one to find"
            if match:
                waiting.remove(match)
                n["right"] += 1
                note = ""
                if item["time"] and item["time"] != match[1]:
                    n["wrong_time"] += 1
                    note = f"WRONG TIME, {match[1]}"
                elif not item["time"] and match[1] not in "-?":
                    n["time_left"] += 1
                    note = f"no time, {match[1]}"
            elif any(reading.squash(e[2]) in quote for e in waiting):
                n["wrong_date"] += 1
                note = "WRONG DATE"
            if note:
                print(f"{path.name}: {item['date']} {item['time'] or '-'} [{item['title']}] {item['quote'][:160]}  <- {note}")
        for missed in waiting:
            pointed = [found[int(r["passage"]) - 1]["quote"] for r in answer if str(r.get("passage")).isdigit() and 0 < int(r["passage"]) <= len(found)]
            why = "read wrongly" if any(reading.squash(missed[2]) in reading.squash(q) for q in pointed) else "not pointed at"
            print(f"{path.name}: missed ({why}) {' | '.join(missed)}")
        if not expected:
            n["empty"] += 1
            n["empty_hit"] += bool(rows)
    share = lambda a, b: a / b if b else 1.0  # noqa: E731
    checks = {
        "words in the message": n["not_in_message"] == 0,
        "no wrong date": n["wrong_date"] == 0,
        "no wrong time": n["wrong_time"] == 0,
        "right": share(n["right"], n["suggested"]) >= RIGHT,
        "found": share(n["right"], n["expected"]) >= FOUND,
        "messages with nothing to find": share(n["empty_hit"], n["empty"]) <= EMPTY,
        "every message answered": n["failed"] == 0,
    }
    code = hashlib.sha1(b"".join(Path(m.__file__).read_bytes() for m in (reading, deadline_words_ko, deadline_dates_ko, date_titles)) + finder.SELECT.encode()).hexdigest()
    print("\n" + json.dumps({**n, "seconds": round(time.monotonic() - started), "model": "rules only" if args.rules else MODEL, "code": code}, indent=1))
    for name, ok in checks.items():
        print(f"{'pass' if ok else 'FAIL'}  {name}")
    if n["expected"] < ENOUGH or n["empty"] < ENOUGH_EMPTY:
        print(f"Too few examples to count: at least {ENOUGH} dates and {ENOUGH_EMPTY} messages with nothing to find.")
    sys.exit(not all(checks.values()))


if __name__ == "__main__":
    main()
