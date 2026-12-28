"""Opt-in local benchmark. Fixed synthetic passages only. No case database or vault."""

import json
import statistics
from pathlib import Path
from time import perf_counter

import django


CASES = Path(__file__).with_name("local_extraction_examples.jsonl")


def matches(claims, expected):
    """Require a distinct grounded claim for every target and reject extra claims."""
    if len(claims) != len(expected):
        return False
    if not claims:
        return True
    kind, stance, field, written = expected[0]
    return any(
        claim.kind == kind and claim.stance == stance
        and field in claim.fields and claim.fields[field].text == written
        and matches(claims[:i] + claims[i+1:], expected[1:])
        for i, claim in enumerate(claims)
    )


def main():
    django.setup()
    from caseorg_legal.analysis.services import fact_fields, fact_grounding as grounding, fact_model

    port = fact_model.port()
    if not port:
        raise SystemExit("Enable the local fact pilot and set CASEORG_FACT_OLLAMA_PORT.")
    model = fact_model.LocalFactModel(port)
    model.check_model()
    cases = [json.loads(line) for line in CASES.read_text(encoding="utf-8").splitlines()]
    results = []
    for case in [{"text": "A delivery was recorded.", "context": []}, *cases]:
        text = case["text"]
        expected = case.get("expected", [])
        if any(field[-1] not in text for field in expected):
            raise ValueError("A benchmark label does not match the source.")
        start = perf_counter()
        try:
            response = model.extract(text, context=case["context"])
            claims = grounding.validate_output(
                grounding.SourceWindow(1, 0, text), response, example_passages=fact_model.EXAMPLE_PASSAGES,
            )
            status = "pass" if matches(claims, expected) else "mismatch"
        except grounding.GroundingError:
            status = "rejected"
        elapsed = perf_counter() - start
        if "id" not in case:
            continue  # Warm-up only.
        row = {key: case[key] for key in ("id", "source", "language", "split")}
        row.update(status=status, seconds=elapsed, rule=bool(fact_fields.literal_event(text)))
        print(json.dumps(row), flush=True)
        results.append(row)
    model.check_model()
    print(json.dumps({
        "model": model.model_id, "total": len(results), "passed": sum(r["status"] == "pass" for r in results),
        "rejected": sum(r["status"] == "rejected" for r in results),
        "median_seconds": statistics.median(r["seconds"] for r in results),
    }))


if __name__ == "__main__":
    main()
