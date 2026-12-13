#!/usr/bin/env python3
"""Split the backend test suite into N shards by top-level package, for parallel CI jobs.

    python3 scripts/ci/test-shards.py 4 1          paths for shard 1 of 4 (inside the app container: /app/...)
    python3 scripts/ci/test-shards.py 4 --list     every shard with its packages and test counts
    python3 scripts/ci/test-shards.py 4 --check    fail unless every test file is in exactly one shard

The units are the packages directly under pyproject's ``testpaths`` (plus any test file lying directly in a
testpath), so a new package is picked up without editing CI. Units are weighted by how many test functions
they hold and packed greedily, which is deterministic: the same tree always gives the same shards.
Standard library only (it runs on the CI runner, outside the image).
"""

from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONTAINER_ROOT = "/app"
TEST_FILE = re.compile(r"^(tests\.py|test_.*\.py)$")
TEST_FUNC = re.compile(r"^\s*(async\s+)?def test_", re.M)


def testpaths() -> list[str]:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text())
    return config["tool"]["pytest"]["ini_options"]["testpaths"]


def test_files(path: Path) -> list[Path]:
    if path.is_file():
        return [path] if TEST_FILE.match(path.name) else []
    return sorted(p for p in path.rglob("*.py") if TEST_FILE.match(p.name) and "__pycache__" not in p.parts)


def units() -> dict[str, int]:
    """Relative unit path -> number of test functions (at least 1, so empty units still count)."""
    found = {}
    for tp in testpaths():
        for child in sorted((ROOT / tp).iterdir()):
            files = test_files(child)
            if files:
                weight = sum(len(TEST_FUNC.findall(f.read_text(errors="replace"))) for f in files)
                found[child.relative_to(ROOT).as_posix()] = max(weight, 1)
    return found


def shards(n: int) -> list[list[str]]:
    bins: list[list[str]] = [[] for _ in range(n)]
    loads = [0] * n
    for name, weight in sorted(units().items(), key=lambda kv: (-kv[1], kv[0])):
        i = loads.index(min(loads))
        bins[i].append(name)
        loads[i] += weight
    return [sorted(b) for b in bins]


def check(n: int) -> int:
    assigned = [u for b in shards(n) for u in b]
    covered = {f for u in assigned for f in test_files(ROOT / u)}
    every = {f for tp in testpaths() for f in test_files(ROOT / tp)}
    missing = sorted(p.relative_to(ROOT).as_posix() for p in every - covered)
    if len(assigned) != len(set(assigned)) or missing or any(not b for b in shards(n)):
        print("Shards do not cover the suite exactly once; missing:", *missing, sep="\n  ", file=sys.stderr)
        return 1
    print(f"{len(every)} test files in {len(assigned)} packages, {n} shards: every file in exactly one shard")
    return 0


def main(argv: list[str]) -> int:
    if len(argv) != 2 or not argv[0].isdigit():
        print(__doc__, file=sys.stderr)
        return 2
    n = int(argv[0])
    if argv[1] == "--check":
        return check(n)
    if argv[1] == "--list":
        weights = units()
        for i, b in enumerate(shards(n), 1):
            print(f"shard {i}: {sum(weights[u] for u in b)} tests: {' '.join(b)}")
        return 0
    k = int(argv[1])
    if not 1 <= k <= n:
        print(f"shard must be 1..{n}", file=sys.stderr)
        return 2
    print(" ".join(f"{CONTAINER_ROOT}/{u}" for u in shards(n)[k - 1]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
