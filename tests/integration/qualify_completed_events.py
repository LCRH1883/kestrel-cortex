"""Run synthetic documents through import, extraction, review and timeline placement.

Run in the same isolated test environment as qualify_matching_sets.py. Each
JSON line supplies text, language and the expected completed days and phrases.
The author and blind reviewer agree on the days before scoring. Report both
missed events and false offers, including extra offers on an otherwise correct day.
"""

import argparse
import json
from collections import Counter
from pathlib import Path

import django

from qualify_chronology import _accept_and_verify_events, _ingest_and_discover
from qualify_matching_sets import _user, scratch_database


def evaluate(documents, *, details=False):
    from caseorg_core.cases.models import Proceeding
    from caseorg_legal.analysis.models import GraphSuggestion
    from caseorg_legal.analysis.services import timeline_missed

    user = _user()
    scores = {"en": Counter(), "ko": Counter()}
    for index, row in enumerate(documents, 1):
        case = Proceeding.objects.create(code=f"EVT-{index}", label="Synthetic", title="Event check", is_synthetic=True)
        version, proposals = _ingest_and_discover(
            case, user, filename=f"report-{index}.md", raw=row["text"].encode(), content_type="text/markdown",
        )
        offers = [p for p in proposals if p.kind == GraphSuggestion.Kind.EVENT]
        accepted, placed, _, errors = _accept_and_verify_events(case, user, version, offers)
        if errors or len(accepted) != len(offers):
            raise AssertionError((index, errors))
        targets = list(row["expected"])
        if any(not t["anchor"] or t["anchor"] not in row["text"] for t in targets):
            raise ValueError(f"Invalid source wording for document {index}")
        score = scores[row["lang"]]
        score.update(documents=1, expected=len(targets), offered=len(offers))
        extra = []
        for event, _ in accepted:
            # A dated record explicitly labelled "Did not happen" is a separate
            # review item. Never give it credit for a completed act on that day.
            if timeline_missed.split(event.description):
                score["non_occurrence"] += 1
                continue
            quotes = [account.anchor.quote for account in event.accounts.select_related("anchor") if account.anchor]
            match = next((t for t in targets if event.pk in placed and event.precision == "day"
                          and str(event.date_start) == t["day"] and not event.date_end
                          and any(t["anchor"] in q for q in quotes)), None)
            if match:
                targets.remove(match)
                score["correct"] += 1
            else:
                extra.append((str(event.date_start), event.description))
        score.update(missed=len(targets), extra=len(extra), exact=int(not targets and not extra))
        if details and (targets or extra):
            print("MISS", index, row["text"], targets, extra, flush=True)
    return {key: dict(value) for key, value in scores.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--details", action="store_true", help="only inspect examples after scoring")
    args = parser.parse_args()
    documents = [json.loads(line) for line in args.fixture.read_text().splitlines() if line.strip()]
    if not documents:
        parser.error("empty fixture")
    django.setup()
    with scratch_database():
        print(json.dumps(evaluate(documents, details=args.details)))


if __name__ == "__main__":
    main()
