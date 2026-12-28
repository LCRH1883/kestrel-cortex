"""Measure "several passages together" on the synthetic sets, from the search to the on-device model.

The database runs in Docker and the model needs the Mac's graphics chip, so it takes two steps with the app's own code:

    1. dist/qa/t.sh python /app/tests/integration/qualify_combinations.py groups --split dev > groups.txt
       puts each scenario in a scratch case and prints the groups of passages that the app would give to the model.
    2. PYTHONPATH=core:modules/legal:apps/legal/backend DJANGO_SECRET_KEY=x <python of a build with the runtime> -B \\
           tests/integration/qualify_combinations.py read --groups groups.txt --answers answers.jsonl --seconds 500
       lets the model read them and scores the result. Repeat until nothing is left.

To evaluate the reader alone on a synthetic set with exactly two independent documents
per scenario, run the second step as ``reader --answers reader.jsonl`` without a groups file.
Both records are supplied even for misleading pairs. This does not measure retrieval.

To include the background search for translated words, first run the local Python with
``terms --terms words.jsonl`` on the same synthetic claims, then give the file to the groups
step with ``--terms words.jsonl`` (or ``--terms -`` from stdin). Without it, measure literal retrieval
and the existing reference search alone. Generated words are never supplied to the reader.

Use the same --background folder in both steps to include 200 unrelated documents in cross-document cases.
Only positions are printed in step 1, never words. For a holdout, step 2 prints totals and no misses. An offer is right
when it holds exactly the passages that are needed and the fact is shown.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import sys
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import qualify_matching_sets as base

sets = base.sets
MARK = "GROUPS "


def text_of(passage) -> str:
    return f"{passage.by} ({passage.on.isoformat()}): {passage.text}"


def position(turn, places):
    """A duplicate quote in another document must not earn credit for the labelled source."""
    key = turn.source.run.version_id, turn.source.block.order
    index, passage = places[key]
    if (turn.author, turn.on, turn.text.strip()) != (passage.by, passage.on, passage.text):
        raise ValueError("The grouped passage differs from its original text")
    return index


def search_words(items, path, *, generate=False):
    """One reproducible on-device query per distinct synthetic claim. No passages or labels."""
    from caseorg_core.ai.services import embedded
    from caseorg_legal.analysis.services import link_combination_search as search

    code = base.digest("link_combination_search.py")
    claims = {item.fact for item in items if item.kind == "cross"}
    queries = {hashlib.sha256((code + fact).encode()).hexdigest(): fact for fact in sorted(claims)}
    lines = sys.stdin if str(path) == "-" else path.read_text().splitlines() if path.is_file() else ()
    result = {}
    for line in lines:
        key, words = json.loads(line)
        if (key not in queries or queries[key] in result or not isinstance(words, list) or len(words) > 28
                or not all(isinstance(w, str) and re.fullmatch("[a-z]{3,20}|[가-힣]{2,12}", w) for w in words)):
            raise ValueError("Invalid or stale search words. Use the same model, code and claims.")
        result[queries[key]] = tuple(words)
    if generate:
        if not embedded.available():
            raise ValueError("The on-device model is not available to this Python.")
        with path.open("a") as dest:
            for key, fact in queries.items():
                if fact not in result:
                    result[fact] = search.generate(fact) if search.safe(fact) else ()
                    print(json.dumps([key, result[fact]], ensure_ascii=False), file=dest, flush=True)
    if set(result) != claims:
        raise ValueError("Incomplete search words. Finish the terms step on the same synthetic claims.")
    return result


def groups(items, *, background=(), words=None) -> list[dict]:
    """For each scenario, the positions of the passages in each group, most promising first."""
    from django.conf import settings
    from django.db import transaction

    from caseorg_core.citations.testing import make_source
    from caseorg_legal.analysis.services import evidence_matching, link_combination, link_semantic_matching

    settings.CASEORG_COMBINED_PASSAGES_LANGUAGES = "en,ko"
    link_combination.enabled = lambda text: True  # The model is not in this container.
    link_semantic_matching.candidates = lambda *args, **kwargs: []
    # The scratch fact has no pleading behind it. The app also asks whether local AI may read the pleading.
    link_semantic_matching.permitted_target = lambda user, case, proposition: proposition["text"]
    user = base._user()
    case, fact = base._case(user)
    rows, extra = [], {}
    for index, passage in enumerate(background):
        _, version, _ = make_source(user, case, f"EV-{2000 + index}", [(text_of(passage), "embedded")])
        extra[version.pk, 1] = index, passage
    for number, item in enumerate(items):
        with transaction.atomic():
            fact.text = item.fact
            fact.save(update_fields=["text"])
            places = {key: (len(item.passages) + i, p) for key, (i, p) in extra.items()}
            sources = [[p] for p in item.passages] if item.kind == "cross" else [item.passages]
            for part, source in enumerate(sources):
                _, version, _ = make_source(user, case, f"EV-{7000 + number * 4 + part}",
                                            [(text_of(p), "embedded") for p in source])
                for order, passage in enumerate(source, 1):
                    places[version.pk, order] = (part if item.kind == "cross" else order - 1), passage
            found = evidence_matching.groups_for(user, case, claim_local_id="A1", proposition_local_id="P1")
            if words is not None and item.kind == "cross" and found.search_key:
                found = evidence_matching.groups_for(
                    user, case, claim_local_id="A1", proposition_local_id="P1",
                    prepared=(found.search_key, words[item.fact]),
                )
            rows.append({"id": item.id, "lang": item.lang, "windows": [
                [position(turn, places) for turn in window] for window in found.windows]})
            transaction.set_rollback(True)
    return rows


def background_passages(folder: Path):
    """Recreate the same indexed documents in the scratch case and the local reader."""
    pool = [item for item in sets.combinations("ko", folder) if item.shows_fact]
    if len(pool) < 100:
        raise ValueError("Need at least 100 background scenarios")
    random.Random(811).shuffle(pool)
    return tuple(p for item in pool[:100] for p in item.passages[:2])


def with_background(items, background):
    if background and any(item.kind != "cross" for item in items):
        raise ValueError("Use cross-document scenarios with background documents")
    return [replace(item, passages=item.passages + background) for item in items]


def retrieval(items, background, words=None):
    """Search supported claims among 200 unrelated documents."""
    positives = [item for item in items if item.shows_fact]
    if not positives:
        raise ValueError("No supported scenarios")
    rows = groups(positives, background=background, words=words)
    hits = [item.id for item, row in zip(positives, rows)
            if any(set(item.needed) <= set(window) for window in row["windows"])]
    print(f"Retrieved {len(hits)}/{len(rows)} with {len(background)} additional documents. "
          f"Candidate groups: {sum(len(row['windows']) for row in rows)}")


def read(items, windows: dict, answers: Path, seconds: float):
    """The finished scenarios with what the app would offer, and how many are left."""
    from caseorg_core.ai.services import embedded
    from caseorg_legal.analysis.services import link_combination_reading as reading
    from caseorg_legal.analysis.services.link_combination_fact import Turn

    if not embedded.available():
        raise SystemExit("The on-device model is not available to this Python.")
    if any(not 0 <= i < len(item.passages) for item in items
           for group in windows[item.lang, item.id] for i in group):
        raise ValueError("A retrieved passage is missing from this evaluation")
    done = {}
    if answers.exists():
        done = {row["key"]: tuple(row["needed"]) for row in map(json.loads, answers.read_text().splitlines())}
    start, rows, code = time.monotonic(), [], base.digest("link_combination*.py")
    with answers.open("a") as file:
        for item in items:
            offered = []
            for window in windows[item.lang, item.id]:
                # Mirror the source boundaries created by groups() without passing database IDs to the Mac.
                turns = []
                for i in window:
                    passage = item.passages[i]
                    source_id = i if item.kind == "cross" else 0
                    source = SimpleNamespace(run=SimpleNamespace(pk=source_id, version=SimpleNamespace(kind="pdf")))
                    turns.append(Turn(str(source_id), i, passage.by, passage.on, passage.text, source=source))
                key = f"{code}{reading._key(item.fact, turns)}"
                if key not in done:
                    if time.monotonic() - start > seconds:
                        break
                    done[key] = reading.read(item.fact, turns)
                    file.write(json.dumps({"key": key, "needed": done[key]}) + "\n")
                    file.flush()
                if done[key]:
                    offered = [frozenset(window[i] for i in done[key])]
                    break  # As in the app: at most one for a fact.
            else:
                rows.append((item, offered))
                continue
            if offered:
                rows.append((item, offered))
    return rows, len(items) - len(rows)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("step", choices=("terms", "groups", "read", "retrieval", "reader"))
    parser.add_argument("--split", choices=sets.SPLITS, default="dev")
    parser.add_argument("--prefix", choices=base.PREFIXES, default="")
    parser.add_argument("--folder", type=Path, default=sets.ROOT, help="folder containing passage files")
    parser.add_argument("--lang", choices=sets.LANGUAGES, help="limit the run to one language")
    parser.add_argument("--background", type=Path, help="separate Korean synthetic passage folder for the 200 background documents")
    parser.add_argument("--groups", type=Path)
    parser.add_argument("--terms", type=Path, help="file of search words for synthetic cross-document claims")
    parser.add_argument("--answers", type=Path)
    parser.add_argument("--seconds", type=float, default=500.0)
    args = parser.parse_args(argv)
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()
    languages = (args.lang,) if args.lang else sets.LANGUAGES
    items = [item for lang in languages for item in sets.combinations(lang, args.folder, prefix=args.prefix)
             if item.split == args.split]
    if args.step == "reader":
        if not args.answers or args.groups or args.background or args.terms:
            parser.error("reader needs --answers and does not use search inputs")
        if not items or any(item.kind != "cross" or len(item.passages) != 2 for item in items):
            parser.error("reader needs a set of two-document pairs")
        windows = {(item.lang, item.id): [[0, 1]] for item in items}
        print("Reader only. Both original documents supplied. Search was not tested.")
        return measure(items, windows, args.answers, args.seconds, args.split)
    if args.step == "terms":
        if not args.terms or str(args.terms) == "-":
            parser.error("terms needs --terms with an output file")
        print(f"Prepared search words for {len(search_words(items, args.terms, generate=True))} claims.")
        return 0
    if args.step == "read" and args.terms:
        parser.error("Use search words only to retrieve records, never to read them")
    words = search_words(items, args.terms) if args.terms else None
    if args.background and args.background.resolve() == args.folder.resolve():
        parser.error("Use a separate --background folder")
    background = background_passages(args.background) if args.background else ()
    if args.step == "read" and not (args.groups and args.answers):
        parser.error("read needs --groups and --answers")
    if args.step == "retrieval":
        if not background:
            parser.error("retrieval needs --background")
        with base.scratch_database():
            retrieval(items, background, words)
        return 0
    indexed = with_background(items, background)
    fingerprint = "INPUTS " + hashlib.sha256(repr(indexed).encode()).hexdigest()
    if args.step == "groups":
        with base.scratch_database():
            print(fingerprint)
            print(MARK + json.dumps(groups(items, background=background, words=words)))
        return 0
    lines = args.groups.read_text().splitlines()
    if (background or any(line.startswith("INPUTS ") for line in lines)) and fingerprint not in lines:
        parser.error("Use the same scenarios and background documents as the groups step")
    items = indexed
    line = next(line for line in lines if line.startswith(MARK))
    grouped = json.loads(line.removeprefix(MARK))
    windows = {(row["lang"], row["id"]): row["windows"] for row in grouped}
    if len(grouped) != len(items) or set(windows) != {(item.lang, item.id) for item in items}:
        parser.error("Each selected scenario must appear once in the groups file")
    return measure(items, windows, args.answers, args.seconds, args.split)


def measure(items, windows, answers, seconds, split):
    random.Random(3).shuffle(items)
    rows, left = read(items, windows, answers, seconds)
    tallies = sets.score_combinations(rows)
    for group, t in sorted(tallies.items()):
        print(f"{group:14} offered {t.offered:3} right {t.right:3} ({t.precision or 0:4.0%}) | "
              f"expected {t.expected:3} found {t.recall or 0:4.0%}")
    print(f"{left} left. Run the same command again." if left else "All measured.")
    if split != "holdout":
        print(*tallies["all"].misses, sep="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
