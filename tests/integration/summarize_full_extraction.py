"""Summarize one complete benchmark JSONL log. Only synthetic benchmark data is expected."""

import json
import sys
from collections import defaultdict
from pathlib import Path


def summarize(log):
    sources = defaultdict(list)
    for line in log:
        row = json.loads(line)
        sources[row["name"]].append(row)
    if not sources:
        raise ValueError("Empty benchmark log.")
    for name, records in sources.items():
        blocks = [r for r in records if "index" in r]
        batches = [r for r in records if "batch" in r]
        if not blocks or not batches or records != blocks + batches:
            raise ValueError(f"{name} has an incomplete or repeated run. Use a new log for each run.")
        if [r["index"] for r in blocks] != list(range(1, len(blocks) + 1)):
            raise ValueError(f"{name} has missing or repeated blocks.")
        windows = [w for r in blocks for w in r["windows"]]
        complete = batches[-1]["batch"] == "done"
        if complete and batches[-1]["consumed"] != len(windows):
            raise ValueError(f"{name} is missing a continuation batch.")
        if not complete and batches[-1]["batch"] != "failed":
            raise ValueError(f"{name} has an unfinished batch.")
        yield {
            "name": name,
            "blocks": len(blocks),
            "passed": sum(r["passed"] for r in blocks),
            "unexpected": sum(not r["expected"] and bool(r["claims"]) for r in blocks),
            "rejected": sum(any("error" in w for w in r["windows"]) for r in blocks),
            "saved": sum(b["saved"] for b in batches),
            "complete": complete,
            "missed": [r["index"] for r in blocks if not r["passed"]],
        }


def main(path):
    with path.open(encoding="utf-8") as log:
        results = list(summarize(log))
    for row in results:
        print(json.dumps(row))
    totals = {k: sum(r[k] for r in results) for k in
              ("blocks", "passed", "unexpected", "rejected", "saved", "complete")}
    print(json.dumps({"sources": len(results), **totals}))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
