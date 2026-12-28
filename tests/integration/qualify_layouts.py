"""Measure how well the chronology finds dates that stand in the layout of a document. Made-up documents only.

Run inside the app image, with TEST_DB_NAME set to a new name that starts with test_:
    python /app/tests/integration/qualify_layouts.py [--lang en] [--final] [--prefix more_] [--folder DIR] [--only ID ...] [--show]

It makes and removes its own database and vault. ``--final`` prints totals only and is meant for one last measurement.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), "/app/apps/legal/backend"]

import layout_set_files as layouts  # noqa: E402
import matching_set_files as sets  # noqa: E402


def rows(documents, *, show=False):
    from qualify_chronology import _ingest_and_discover
    from qualify_matching_sets import _user, offered_date

    from caseorg_core.cases.models import Proceeding
    from caseorg_legal.analysis.models import GraphSuggestion

    user, made = _user(), layouts.files(documents)
    case = Proceeding.objects.create(code="SETS", label="Sets", title="Layout sets", is_synthetic=True)
    for document in documents:
        filename, raw = made[document.id]
        version, suggestions = _ingest_and_discover(case, user, filename=filename, raw=raw, content_type="")
        if show:
            print(f"--- {document.id} {document.format}")
            for block in version.extraction_runs.order_by("-generation").first().blocks.order_by("order"):
                print(f"  [{block.block_type} {block.block_key or block.page}] {block.text!r}")
            for one in suggestions:
                print("  =>", one.kind, one.payload)
        found = []
        for one in suggestions:
            if one.kind == GraphSuggestion.Kind.EVENT:
                quotes = [c.anchor.quote for c in one.citations.select_related("anchor") if c.role != "context"]
                found.append((offered_date(one.payload, one.unresolved_questions), " ".join([*quotes, one.payload["description"]])))
        yield document, found


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--lang", choices=sets.LANGUAGES, action="append")
    parser.add_argument("--final", action="store_true")
    parser.add_argument("--prefix", default="", help="another practice set: more_ or confirm_")
    parser.add_argument("--folder", type=Path, default=sets.ROOT)
    parser.add_argument("--only", nargs="*")
    parser.add_argument("--show", action="store_true", help="print what was read and suggested (practice files only)")
    args = parser.parse_args(argv)
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()
    from qualify_matching_sets import scratch_database

    prefix = "final_" if args.final else args.prefix
    documents = [d for lang in args.lang or sets.LANGUAGES for d in layouts.read(args.folder / f"{prefix}layout_{lang}.txt", lang)
                 if not args.only or d.id in args.only]
    with scratch_database():
        tallies = layouts.score(rows(documents, show=args.show and not args.final))
    percent = lambda value: "   -" if value is None else f"{value:4.0%}"  # noqa: E731
    print(f"{len(documents)} documents")
    for group, t in sorted(tallies.items()):
        print(f"{group:34} offered {t.offered:4} right {t.right:4} wrong {t.wrong:4} | expected {t.expected:4} found {t.found:4}"
              f" | right {percent(t.precision)} found {percent(t.recall)}" + (f" | asks {t.asked}" if t.asked else ""))
    if not args.final and "all" in tallies:
        for name, lines in (("wrong", tallies["all"].misses), ("not found", tallies["all"].missing)):
            for line in lines:
                print(f"  {name} {line}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
