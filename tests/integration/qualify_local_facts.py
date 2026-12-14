"""Qualify the pinned model using synthetic scenarios, not evidence or a live database."""

import django


def main():
    django.setup()
    from caseorg_legal.analysis.services import fact_grounding as grounding, fact_model

    port = fact_model.port()
    if port is None:
        raise SystemExit("Set CASEORG_FACT_OLLAMA_PORT to the isolated, cloud-disabled Ollama port.")
    model = fact_model.LocalFactModel(port)
    model.check_model()
    cases = (
        ("On 14 March I promised to pay by 30 April.", (
            ("promise", "reported", "date", "14 March"),
            ("deadline", "reported", "deadline", "30 April"),
        )),
        ("The tenant did not send the payment on 12 May 2025.", (
            ("reported_event", "denied", "action", "did not send the payment"),
        )),
        ("If the keys arrive, I might deliver the parcel on 4 April.", (
            ("reported_event", "hypothetical", "condition", "If the keys arrive"),
        )),
        ("Iris said that Morgan told her that the parcel had been collected.", (
            ("reported_event", "alleged", "attribution", "Iris said that Morgan told her"),
        )),
        ("Jo says the parcel arrived on 12 June 2025. Pat says it did not arrive then.", (
            ("reported_event", "alleged", "attribution", "Jo says"),
            ("reported_event", "alleged", "attribution", "Pat says"),
        )),
        ("The following blank page is intentionally unmarked.", ()),
        ("민지는 3월 14일에 4월 30일까지 돈을 갚겠다고 약속했다.", (
            ("promise", "reported", "date", "3월 14일"),
            ("deadline", "reported", "deadline", "4월 30일"),
        )),
        ("민지는 2025년 5월 12일에 대금을 보내지 않았다.", (
            ("reported_event", "denied", "action", "대금을 보내지 않았다"),
        )),
        ("열쇠가 도착하면, 유나는 4월 4일에 소포를 배달할 수도 있다.", (
            ("reported_event", "hypothetical", "condition", "열쇠가 도착하면"),
        )),
        ("😀 민지는 2025년 3월14일에 2025년 4월30일까지 돈을 갚겠다고 약속했다.", (
            ("promise", "reported", "date", "2025년 3월14일"),
            ("deadline", "reported", "deadline", "2025년 4월30일"),
        )),
    )
    failures = []
    for index, (text, expected) in enumerate(cases, 1):
        try:
            claims = grounding.validate_output(grounding.SourceWindow(1, 0, text), model.extract(text),
                                               example_passages=fact_model.EXAMPLE_PASSAGES)
            if len(claims) != len(expected) or not all(any(
                claim.kind == kind and claim.stance == stance and field in claim.fields
                and claim.fields[field].text == wording for claim in claims
            ) for kind, stance, field, wording in expected):
                failures.append((index, "unexpected claims", [(c.kind, c.stance, c.fields) for c in claims]))
        except (fact_model.AnalysisError, grounding.GroundingError) as exc:
            failures.append((index, str(exc)))
    if failures:
        for failure in failures:
            print(failure)
        raise SystemExit(1)
    print(f"{len(cases)} synthetic model scenarios passed ({model.model_id}).")


if __name__ == "__main__":
    main()
