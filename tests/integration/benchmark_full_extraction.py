"""Opt-in pytest benchmark using isolated synthetic HTML and WhatsApp imports."""

import json
import os
from dataclasses import asdict
from html import escape
from pathlib import Path
from time import perf_counter

import pytest

from caseorg_core.cases.models import Proceeding
from caseorg_core.chats.tests import test_api as chats
from caseorg_core.chats.tests.test_api import client, user  # noqa: F401
from caseorg_core.extraction import tests as documents
from caseorg_legal.analysis.models import GraphSuggestion, SuggestionRun
from caseorg_legal.analysis.services import (
    fact_fields, fact_grounding, fact_model, fact_runs, fact_sources, suggestion_runs,
)

from benchmark_local_extraction import matches

SUITES = ("cases", "extended", "validation")
LABELS = {
    "amount": ("reported_event", "reported", "amount"),
    "date": ("reported_event", "reported", "date"),
    "alleged": ("reported_event", "alleged", "attribution"),
    "hypothetical": ("reported_event", "hypothetical", "condition"),
    "denied": ("reported_event", "denied", "action"),
    "promise": ("promise", "reported", "action"),
    "promisedate": ("promise", "reported", "date"),
    "deadline": ("deadline", "reported", "deadline"),
}


def sources(suite):
    path = Path(__file__).with_name(f"full_extraction_{suite}.txt")
    for entry in path.read_text(encoding="utf-8").strip().split("\n\n"):
        header, *lines = entry.splitlines()
        _, kind, language, name = header.split()
        rows = []
        for line in lines:
            text, *labels = line.split("|")
            expected = []
            for label in labels:
                key, value = label.split(":", 1)
                assert value in text
                expected.append((*LABELS[key], value))
            rows.append((text, expected))
        yield pytest.param(suite, kind, language, name, rows, id=f"{suite}-{kind}-{name}")


def sender(index):
    return "Alex Doe" if index % 2 else "Sam Lee"


def ingest(user, client, kind, language, name, rows):
    if kind == "doc":
        html = [f'<!doctype html><html lang="{language}"><head><meta charset="utf-8"></head><body>']
        for i, (text, _) in enumerate(rows):
            tag = "h1" if i == 0 else "h2" if i in (1, 8) else "p"
            html.append(f"<{tag}>{escape(text)}</{tag}>")
        html.append("</body></html>")
        version = documents.ingest(user, "\n".join(html).encode(), name + ".html")
        run = documents.process(version)
        assert run.status == "ready", run.error
        return version
    assert kind == "chat"
    transcript = "".join(
        f"2025-10-{13 + i // 12:02}, {1 + (i % 12) // 2}:{i:02}\u202fp.m. - {sender(i)}: {text}\n"
        for i, (text, _) in enumerate(rows)
    )
    uploaded = chats.upload(client, transcript, name=f"WhatsApp Chat with {name}.txt",
                            timezone=chats.VAN, self_name="Sam Lee")
    source = chats.source_for(uploaded["label"])
    chats.process(source)
    return source.version


def scan(user, case, version, rows, model, log):
    version, run = fact_sources.reading(user, case, version_id=version.pk)
    blocks = list(fact_sources.source_blocks(version, run, case).order_by("order"))
    assert [b.text for b in blocks] == [text for text, _ in rows]
    replies = []
    for i, (block, (text, expected)) in enumerate(zip(blocks, rows, strict=True)):
        claims = {}
        windows = []
        start = 0
        while start is not None:
            src = fact_sources.read_window(user, case, version_id=version.pk, block_id=block.pk,
                                           start=start, expected_run_id=run.pk)
            if version.kind == version.Kind.CHAT and start == 0:
                prior = [(sender(j), rows[j][0]) for j in range(max(0, i - 2), i)]
                assert src.context == (*prior, (sender(i), None))
            window = src.window
            entry = dict(start=start, context=src.context, rule=bool(fact_fields.literal_event(window.text)))
            t = perf_counter()
            try:
                output = model.extract(window.text, context=src.context)
                replies.append((src, output))
                valid = fact_sources.validate_reply(user, case, src, output, example_passages=fact_model.EXAMPLE_PASSAGES)
                for claim in valid:
                    claims[fact_runs._key(src, claim)] = claim
            except fact_grounding.GroundingError as exc:
                if not replies or replies[-1][0] != src:
                    replies.append((src, exc))
                entry["error"] = str(exc)
            entry["seconds"] = perf_counter() - t
            windows.append(entry)
            start = src.next_start
        passed = all("error" not in w for w in windows) and matches(list(claims.values()), expected)
        log(index=i + 1, text=text, expected=expected, passed=passed, windows=windows,
            claims=[asdict(c) for c in claims.values()])
    return replies


@pytest.mark.skipif(not os.getenv("FACT_BENCHMARK_LOG"), reason="Opt-in live-model benchmark")
@pytest.mark.parametrize("suite,kind,language,name,rows", [row for suite in SUITES for row in sources(suite)])
def test_full_extraction(suite, kind, language, name, rows, user, client, monkeypatch):
    path = Path(os.environ["FACT_BENCHMARK_LOG"])

    def log(**data):
        with path.open("a", encoding="utf-8") as out:
            print(json.dumps(dict(suite=suite, name=name, kind=kind, language=language, **data), ensure_ascii=False), file=out)

    case = Proceeding.objects.get(code="C1")
    version = ingest(user, client, kind, language, name, rows)
    assert fact_model.port()
    model = fact_model.LocalFactModel(fact_model.port())
    model.check_model()
    model.extract("A delivery was recorded.")
    replies = scan(user, case, version, rows, model, log)
    model.check_model()
    replay(user, case, version, replies, monkeypatch, log)


def replay(user, case, version, replies, monkeypatch, log):
    """Run the review queue against the same outputs, including fail-closed batches."""
    pending = iter(replies)
    consumed = 0

    def extract(self, text, *, context=()):
        nonlocal consumed
        src, output = next(pending)
        assert (text, context) == (src.window.text, src.context)
        consumed += 1
        if isinstance(output, Exception):
            raise output
        return output

    monkeypatch.setattr(fact_model.LocalFactModel, "extract", extract)
    previous = ""
    while True:
        scan_run = fact_runs.start(case, user, label=version.evidence_item.label, version=version.number,
                                   continue_run=previous)
        suggestion_runs.execute(scan_run.run_id)
        scan_run.refresh_from_db()
        saved = GraphSuggestion.objects.filter(run_id=scan_run.run_id)
        assert not saved.filter(citations_ok=False).exists()
        log(batch=scan_run.status, consumed=consumed, saved=saved.count(), reason=scan_run.error)
        if scan_run.status == SuggestionRun.Status.FAILED:
            assert not saved.exists() and "ungrounded" in scan_run.error
            break
        assert scan_run.status == SuggestionRun.Status.DONE
        if not scan_run.scope.get("next"):
            assert consumed == len(replies)
            break
        previous = scan_run.run_id
