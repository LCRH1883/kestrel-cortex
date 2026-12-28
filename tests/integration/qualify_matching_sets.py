"""Measure today's matching and chronology code on the synthetic matching sets. Changes nothing outside its own database.

Run inside the app image, for example:
    docker compose -f apps/legal/server/compose.yaml run --rm -v "$PWD/tests:/app/tests:ro" \
        app python /app/tests/integration/qualify_matching_sets.py direction

Tune on the default dev part. ``--split holdout`` is for a final measurement and prints totals only.

``direction --ai`` adds the on-device model. It needs the model and a graphics chip, so it runs outside Docker, with the
Python of a build that contains the runtime. No database is opened. It works in slices: repeat the same command until
nothing is left. ``--answers`` keeps the finished pairs between slices; do not open that file for a holdout.
    PYTHONPATH=core:modules/legal:apps/legal/backend DJANGO_SECRET_KEY=x <python> -B \\
        tests/integration/qualify_matching_sets.py direction --ai --seconds 60 --answers <file>
``--prefix extra_`` and ``--prefix practice_`` read the other practice sets. ``--prefix confirm_``, ``confirm2_``
(chronology only) and ``final_`` read the final checks. ``--folder`` reads another folder. Several passages together are
measured by ``qualify_combinations.py``.
"""

from __future__ import annotations

import argparse
import contextlib
import functools
import hashlib
import io
import json
import os
import random
import sys
import tempfile
import time
from email.message import EmailMessage
from email.utils import format_datetime
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), "/app/apps/legal/backend"]

import matching_set_files as sets  # noqa: E402

SENDERS = frozenset({"email", "chat"})
PREFIXES = ("", "extra_", "practice_", "confirm_", "confirm2_", "final_")


def direction_rows(pairs):
    from caseorg_legal.analysis.services.link_literal_direction import classify_literal

    def judge(pair):
        # Messages have a known sender, as in the app. Letters and affidavits are read as plain text.
        sender = pair.passage.by if pair.passage.document in SENDERS else None
        plain = classify_literal(pair.fact, pair.passage.text).direction
        if plain in sets.DECISIVE or sender is None:
            return plain
        return classify_literal(pair.fact, pair.passage.text, sender=sender).direction

    return [(pair, judge(pair)) for pair in pairs]


def ai_direction_rows(pairs, answers: Path, seconds: float):
    """The wording rules, then the model, as the app would ask. Returns the finished pairs and how many are left."""
    from caseorg_legal.analysis.services import link_ai_direction as ai

    done = {}
    if answers.exists():
        done = {row["key"]: row["direction"] for row in map(json.loads, answers.read_text().splitlines())}
    rules = {pair.id: direction for pair, direction in direction_rows(pairs)}

    def key(pair):  # A changed line in the set, or another model, is asked again.
        parts = (pair.lang, pair.id, pair.fact, repr(pair.passage), ai.AI_RULE, _code_digest())
        return hashlib.sha256("\n".join(parts).encode()).hexdigest()

    start = time.monotonic()
    with answers.open("a") as file:
        for pair in pairs:
            if key(pair) in done or time.monotonic() - start > seconds:
                continue
            direction = rules[pair.id]
            if direction not in sets.DECISIVE:
                p = pair.passage
                result = ai.ask_model(pair.fact, p.text, writer=p.by, document=p.document, on=p.on)
                if result.reason == "model_unavailable":
                    raise SystemExit("The on-device model is not available to this Python.")
                direction = result.direction or f"none:{result.reason}"
            done[key(pair)] = direction
            file.write(json.dumps({"key": key(pair), "direction": direction}) + "\n")
            file.flush()
    rows = [(pair, done[key(pair)]) for pair in pairs if key(pair) in done]
    return rows, len(pairs) - len(rows)


def _code_digest() -> str:
    return digest("link_ai_direction*.py") + digest("link_literal_direction.py")


@functools.cache
def digest(pattern: str) -> str:
    """Changes with the model or with the code that asks it, so that nothing is mixed in one answers file."""
    from caseorg_core.ai.services import embedded
    from caseorg_legal.analysis import services

    files = sorted(Path(services.__path__[0]).glob(pattern))
    return embedded.MODEL_ID + hashlib.sha256(b"".join(file.read_bytes() for file in files)).hexdigest()


def may_switch_on(tallies, lang) -> str:
    """The rule in the plan: no wrong direction in at least 150 answers, and at least 60% of true pairs found."""
    t = tallies.get(lang)
    if t is None:
        return "not measured"
    passed = t.wrong == 0 and t.right >= 150 and (t.recall or 0) >= 0.6
    return (f"{'PASSED' if passed else 'not passed'}: {t.wrong} wrong in {t.offered} answers (0 in at least 150), "
            f"{t.recall or 0:.0%} found (at least 60%)")


@contextlib.contextmanager
def scratch_database():
    """A new empty test database and vault. Refuses any other database."""
    from django.db import connection
    from django.test.utils import override_settings, setup_test_environment, teardown_test_environment

    name = connection.settings_dict["TEST"].get("NAME") or ""
    if not name.startswith("test_") or name == connection.settings_dict["NAME"]:
        raise SystemExit("Set TEST_DB_NAME to a new name that starts with test_.")
    original = connection.settings_dict["NAME"]
    setup_test_environment()
    connection.creation.create_test_db(verbosity=0, autoclobber=False)
    try:
        assert connection.settings_dict["NAME"] == name
        with tempfile.TemporaryDirectory(prefix="matching-sets-") as folder:
            vault = Path(folder) / "vault"
            (vault / "tmp").mkdir(parents=True)
            with override_settings(VAULT_DIR=vault):
                yield
    finally:
        connection.creation.destroy_test_db(original, verbosity=0)
        teardown_test_environment()


def _case(user):
    from caseorg_core.cases.models import ClaimIssue, Proceeding
    from caseorg_legal.analysis.models import ElementProposition, FactualProposition

    case = Proceeding.objects.create(code="SETS", label="Sets", title="Matching sets", is_synthetic=True)
    claim = ClaimIssue.objects.create(proceeding=case, local_id="A1", title="Matching sets")
    fact = FactualProposition.objects.create(proceeding=case, local_id="P1", text="Not set.", created_by=user)
    ElementProposition.objects.create(claim=claim, proposition=fact, created_by=user)
    return case, fact


def _user():
    from django.contrib.auth import get_user_model

    return get_user_model().objects.create_superuser(username="matching_sets", password=os.urandom(16).hex())


def _document(item):
    if item.document in SENDERS:
        from datetime import UTC, datetime, time

        message = EmailMessage()
        message["From"] = "Writer <writer@sets.example.invalid>"
        message["To"] = "Reader <reader@sets.example.invalid>"
        message["Date"] = format_datetime(datetime.combine(item.on, time(18), tzinfo=UTC))
        message["Subject"] = "Synthetic message"
        message["Message-ID"] = f"<{item.id}@sets.example.invalid>"
        message.set_content(item.text)
        return f"{item.id}.eml", message.as_bytes()
    import docx

    # A Word file, as people have them. In Markdown "2026. 5. 9." starts a list and a first line "Date:" looks like an email.
    letter, out = docx.Document(), io.BytesIO()
    letter.add_paragraph(f"{'작성일' if item.lang == 'ko' else 'Date'}: {item.on.isoformat()}")
    letter.add_paragraph(item.text)
    letter.save(out)
    return f"{item.id}.docx", out.getvalue()


def offered_date(payload, questions=()):
    """What one suggestion tells the user about its day: ordinary, marked, or left open between two readings."""
    from caseorg_legal.analysis.services import timeline_missed, timeline_states

    written, description = payload.get("date") or {}, payload.get("description")
    if timeline_missed.split(description):
        return sets.suggested(written, mark="missed")
    if kind := timeline_states.kind_of(description):
        return sets.suggested(written, mark=kind)
    both = timeline_states.two_readings(written)
    if both and timeline_states.question(written) in (questions or ()):
        return sets.readings("/".join(both))
    return sets.suggested(written)


def date_rows(items):
    from qualify_chronology import _ingest_and_discover

    from caseorg_core.cases.models import Proceeding
    from caseorg_legal.analysis.models import GraphSuggestion

    user = _user()
    case = Proceeding.objects.create(code="SETS", label="Sets", title="Matching sets", is_synthetic=True)
    rows = []
    for item in items:
        filename, raw = _document(item)
        _, suggestions = _ingest_and_discover(case, user, filename=filename, raw=raw, content_type="")
        values = []
        for suggestion in suggestions:
            quotes = [c.anchor.quote for c in suggestion.citations.select_related("anchor") if c.role != "context"]
            # The message's own sent date and the letter's own heading are not in the passage.
            if suggestion.kind == GraphSuggestion.Kind.EVENT and any(q and q.strip() in item.text for q in quotes):
                values.append(offered_date(suggestion.payload, suggestion.unresolved_questions))
        rows.append((item, values))
    return rows


SETS = {
    "direction": (sets.pairs, direction_rows, sets.score_directions, False),
    "chronology": (sets.dated, date_rows, sets.score_dates, True),
}


def report(name, split, languages, *, folder=sets.ROOT, prefix="", answers=None, seconds=60.0) -> dict:
    load, run, score, needs_database = SETS[name]
    items = [item for lang in languages for item in load(lang, folder, prefix) if item.split == split]
    left = 0
    if answers is not None:
        random.Random(3).shuffle(items)  # Every slice is a fair sample of languages and documents.
        rows, left = ai_direction_rows(items, answers, seconds)
    else:
        with scratch_database() if needs_database else contextlib.nullcontext():
            rows = run(items)
    tallies = score(rows)
    return {
        **({"left": left, "switch": {lang: may_switch_on(tallies, lang) for lang in languages}}
           if answers is not None else {}),
        "set": name, "split": split, "items": len(items),
        "groups": {
            group: {
                "offered": t.offered, "right": t.right, "wider": t.wider, "wrong": t.wrong,
                "expected": t.expected, "found": t.found, "precision": t.precision, "recall": t.recall,
            }
            for group, t in sorted(tallies.items())
        },
        "wrong": [] if split == "holdout" else tallies["all"].misses,
        "missing": [] if split == "holdout" else tallies["all"].missing,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("set", choices=sorted(SETS))
    parser.add_argument("--split", choices=sets.SPLITS, default="dev")
    parser.add_argument("--lang", choices=sets.LANGUAGES, action="append")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--folder", type=Path, default=sets.ROOT)
    parser.add_argument("--prefix", choices=PREFIXES, default="")
    parser.add_argument("--ai", action="store_true", help="direction only: also ask the on-device model")
    parser.add_argument("--answers", type=Path, help="with --ai: where finished pairs are kept between slices")
    parser.add_argument("--seconds", type=float, default=60.0, help="with --ai: stop asking after this long")
    args = parser.parse_args(argv)
    if args.ai and (args.set != "direction" or args.answers is None):
        parser.error("--ai needs the direction set and --answers FILE.")
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()
    result = report(args.set, args.split, args.lang or sets.LANGUAGES, folder=args.folder, prefix=args.prefix,
                    answers=args.answers if args.ai else None, seconds=args.seconds)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    percent = lambda value: "   -" if value is None else f"{value:4.0%}"  # noqa: E731
    print(f"{result['set']}, {result['split']}: {result['items']} items")
    print(f"{'':24} offered right wrong | expected found | precision recall")
    for group, t in result["groups"].items():
        if not (t["offered"] or t["expected"]):
            continue
        print(f"{group:24} {t['offered']:7} {t['right']:5} {t['wrong']:5} | {t['expected']:8} {t['found']:5} | "
              f"{percent(t['precision']):>9} {percent(t['recall']):>6}")
    if "left" in result:
        print(f"{result['left']} pairs left. Run the same command again." if result["left"] else "All pairs measured.")
        for lang, verdict in result["switch"].items():
            print(f"switch-on rule, {lang}: {verdict}")
    for line in result["wrong"]:
        print("  wrong", line)
    for line in result["missing"]:
        print("  not found", line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
