"""Measure "May ask for something" on made-up messages.

    dist/qa/t.sh python /app/tests/integration/qualify_request_hints.py --set /app/tests/fixtures/request-hints/practice

It needs no database, no model and no case data. The folder has ``en.jsonl`` and/or ``ko.jsonl``, one message per line:
``{"id", "subject", "body", "from_us": true|false, "expect": true|false}``. ``expect``: the sender wants something back.
The body is split as the import splits it, so quoted messages and signatures are not read. The subject is not read
either, and ``from_us`` changes only the words on screen ("You may have asked"), not whether there is a hint.

- shown: messages with a hint;
- right: hints on messages that ask, of all shown;
- noise: hints on messages that ask for nothing, of all those;
- missed: messages that ask and got no hint, of all those.

A language passes with at least 60 messages where the rule speaks or should speak, 80 in 100 right and noise on at most
10 in 100. Every language is measured, also one that is off. A pass switches nothing on: that is ``request_hints.ON``,
after a set by somebody who has not seen the code, used for the first time. Exits with 1 when a language fails.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

SPOKEN, RIGHT, NOISE = 60, 0.80, 0.10


def own_words(body: str) -> list[str]:
    from caseorg_core.correspondence.parsers.eml import segment_text

    return [body[start:end] for segment, start, end in segment_text(body) if segment == "body"]


def measure(rows: list[dict]) -> dict:
    from caseorg_legal.register.request_hints import asks

    out = {"shown": 0, "right": 0, "noisy": [], "missed": [], "asking": 0, "quiet": 0}
    for row in rows:
        sentence = asks(own_words(row["body"]))
        out["asking" if row["expect"] else "quiet"] += 1
        if sentence:
            out["shown"] += 1
            if row["expect"]:
                out["right"] += 1
            else:
                out["noisy"].append((row["id"], sentence))
        elif row["expect"]:
            out["missed"].append((row["id"], " ".join(row["body"].split())))
    return out


def passes(m: dict) -> bool:
    spoken = m["shown"] + len(m["missed"])
    return (spoken >= SPOKEN and m["right"] >= RIGHT * m["shown"] > 0
            and m["quiet"] > 0 and len(m["noisy"]) <= NOISE * m["quiet"])


def share(part: int, whole: int) -> str:
    return f"{part} of {whole}" + (f" ({100 * part / whole:.0f}%)" if whole else "")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--set", type=Path, required=True, help="the folder with <lang>.jsonl")
    parser.add_argument("--misses", type=int, default=0, help="also print this many wrong and missed ones")
    options = parser.parse_args()
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()
    from caseorg_legal.register.request_hints import ON

    files = sorted(options.set.glob("*.jsonl"))
    if not files:
        parser.error(f"no <lang>.jsonl in {options.set}")
    failed = False
    for file in files:
        m = measure([json.loads(line) for line in file.read_text("utf-8").splitlines() if line.strip()])
        ok = passes(m)
        failed |= not ok
        print(f"{file.stem}: shown {m['shown']} · right {share(m['right'], m['shown'])} · noise "
              f"{share(len(m['noisy']), m['quiet'])} · missed {share(len(m['missed']), m['asking'])} · "
              f"speaks or should speak {m['shown'] + len(m['missed'])} · {'PASS' if ok else 'FAIL'} · "
              f"{'on' if file.stem in ON else 'off'} in the app")
        for name in ("noisy", "missed"):
            for ident, text in m[name][:options.misses]:
                print(f"    {name} {ident}: {text[:150]}")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
