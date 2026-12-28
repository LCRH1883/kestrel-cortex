"""Offline paired evaluation. Only the named synthetic fixtures can be loaded."""

import argparse
import json
import os
import sys
from collections import Counter
from datetime import date
from time import monotonic
from types import SimpleNamespace

import matching_set_files as sets

DIAGNOSTIC = ("blind-twenty-dec28", "blind-twenty-end-dec28")
CALIBRATION = (*DIAGNOSTIC, "blind-nineteen-dec28", "blind-nineteen-end-dec28")
PAIRED = {21: ("blind-twenty-one-dec28",), 22: ("blind-twenty-two-dec28",),
          23: ("blind-twenty-three-dec28",), 24: ("blind-twenty-four-dec28",),
          25: ("blind-twenty-five-dec28",), 26: ("blind-twenty-six-dec28",),
          27: ("blind-twenty-seven-dec28",), 28: ("blind-twenty-eight-dec28",),
          29: ("blind-twenty-nine-dec28",), 30: ("blind-thirty-dec28",),
          31: ("blind-thirty-one-dec28",), 32: ("blind-thirty-two-dec28",),
          33: ("blind-thirty-three-dec28",), 34: ("blind-thirty-four-dec28",),
          35: ("blind-thirty-five-dec28",), 36: ("blind-thirty-six-dec28",),
          37: ("blind-thirty-seven-dec28",), 38: ("blind-thirty-eight-dec28",)}


def examples(folder):
    """Rounds 28, 30, 32, 34, 36 and 38 keep both passages fixed and change only the claim."""
    root = sets.ROOT / folder
    if folder not in (*PAIRED[28], *PAIRED[30], *PAIRED[32], *PAIRED[34], *PAIRED[36], *PAIRED[38]):
        yield from sets.combinations("ko", root)
        return
    for row in map(json.loads, (root / "claims_ko.jsonl").read_text().splitlines()):
        if row["claim"] == row["near"]:
            raise ValueError("Expected two distinct claims")
        records = tuple(sets.Passage(kind, "synthetic author", date(2026, 12, 1), row[key])
                        for kind, key in (("report", "a"), ("letter", "b")))
        for key, suffix in (("claim", ""), ("near", ".near")):
            yield sets.Combination(row["id"] + suffix, "ko", "holdout", "cross", row[key],
                                   records, (0, 1), key == "claim")


def locations():
    from caseorg_legal.analysis.services.link_combination_events import Span

    path = sets.ROOT / "diagnostic-ko-dec28.jsonl"
    result = {}
    for row in map(json.loads, path.read_text().splitlines()):
        key = row["id"] + ("" if row["supported"] else ".near")
        if key in result:
            raise ValueError("Repeated example")
        result[key] = tuple(Span(*row[k]) for k in ("trigger", "duty", "start", "done"))
    return result


def incumbent(item):
    from caseorg_core.ai.services import embedded
    from caseorg_legal.analysis.services.link_combination_fact import Turn
    from caseorg_legal.analysis.services.link_combination_reading import read

    turns = []
    for j, p in enumerate(item.passages):
        source = SimpleNamespace(run=SimpleNamespace(pk=j, version=SimpleNamespace(kind="pdf")))
        turns.append(Turn(str(j), j, p.by, p.on, p.text, source=source))
    return sorted(read(item.fact, turns, write=embedded.write_then_choose, choose=embedded.choose)) == [0, 1]


def measure(mode, *, round_number=21):
    from caseorg_core.ai.services import embedded
    from caseorg_legal.analysis.services import link_combination_events as events

    anchors = locations() if mode == "reviewed" else {}
    folders = {"reviewed": DIAGNOSTIC, "automatic": DIAGNOSTIC, "calibrate": CALIBRATION}.get(
        mode, PAIRED[round_number])
    counts = Counter()
    seen = set()
    for folder in folders:
        for item in examples(folder):
            if item.id in seen:
                raise ValueError("Duplicate scenario")
            seen.add(item.id)
            texts = tuple(p.text for p in item.passages)
            if len(texts) != 2 or item.kind != "cross":
                raise ValueError("Need two independent passages")
            started = monotonic()
            margins = ()
            if mode == "baseline":
                outcome = "supported" if incumbent(item) else "abstain"
            else:
                reviewed = None
                if mode == "reviewed":
                    # Use only the independently annotated spans, never the conflict label.
                    auto = events.extract(texts)
                    if auto is None:
                        raise ValueError("Diagnostic requires a parseable date pair")
                    stamps = auto.dates
                    reviewed = events.Events(*anchors.pop(item.id), stamps)
                decision = events.assess(item.fact, texts, embedded.choose, reviewed=reviewed)
                outcome, margins = decision.outcome, decision.margins
            elapsed = monotonic() - started
            yes = item.shows_fact
            counts[yes] += 1
            result = dict(id=item.id, expected=yes, outcome=outcome, seconds=round(elapsed, 3))
            if mode == "calibrate":
                result["margins"] = margins
            yield result
    if anchors or not counts or counts[True] != counts[False]:
        raise ValueError("Incomplete paired benchmark")


def summary(rows):
    """Report coverage and false suggestions together. A solved pair must get both right."""
    offers = {row["id"] for row in rows if row["outcome"] == "supported"}
    valid = {row["id"] for row in rows if row["expected"]}
    near = {row["id"] for row in rows if not row["expected"]}
    if not valid or {k + ".near" for k in valid} != near or len(rows) != 2 * len(valid):
        raise ValueError("Unpaired decisions")
    solved = sum(k in offers and k + ".near" not in offers for k in valid)
    return dict(pairs=len(valid), found=len(valid & offers), false=len(near & offers), solved=solved,
                missed=Counter(r["outcome"] for r in rows if r["expected"] and r["id"] not in offers))


if __name__ == "__main__":
    import django

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("calibrate", "automatic", "reviewed", "baseline", "candidate"))
    parser.add_argument("--round", type=int, choices=tuple(PAIRED), help="paired set for baseline or candidate")
    args = parser.parse_args()
    if args.round and args.mode not in ("baseline", "candidate"):
        parser.error("--round only applies to baseline or candidate")
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    django.setup()
    rows = []
    for result in measure(args.mode, round_number=args.round or 21):
        rows.append(result)
        print(json.dumps(result), flush=True)
    print(json.dumps(summary(rows)), file=sys.stderr)
