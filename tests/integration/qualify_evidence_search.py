"""Measure evidence search on a labelled synthetic set at several case sizes: what it finds, what it must not show, speed.

Run in the app image on its own database (the name in TEST_DB_NAME must start with test_ and must not exist):
    docker compose -f apps/legal/server/compose.yaml run --rm --no-deps -T -e TEST_DB_NAME=test_search_set \\
        -v "$PWD/tests:/app/tests:ro" app python /app/tests/integration/qualify_evidence_search.py

Two of the app's own searches are asked every question. The search box (search.service, with similar spelling for the
misspelled questions) and the search given to an AI service outside this computer (ai.services.embeddings, hosted). The
database, with no files behind the documents, is made for the run and removed afterwards. Meaning search is not
measured: its model is not in the image and nothing is downloaded. Exit code 1 means something hidden was shown.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), "/app/apps/legal/backend"]

import evidence_search_set as sets  # noqa: E402

BATCH = 1000
BROAD = ("invoice", "meeting", "roof", "회의", "청구서", "지붕")  # words on a large share of all pages


class Corpus:
    """One case that grows, and the places around it that its search must not look in."""

    def __init__(self, user):
        from caseorg_core.cases.models import Proceeding

        self.user = user
        self.case = Proceeding.objects.create(code="FIND", label="Find", title="Search set", is_synthetic=True)
        self.other = Proceeding.objects.create(code="OTHER", label="Other", title="Another case", is_synthetic=True)
        self.ids: dict[str, str] = {}  # label -> document id in the set
        self.hidden: set[str] = set()
        self.withheld: set[str] = set()  # privileged: shown to the owner, never to an outside AI service
        self.visible = self.number = 0

    def add_set(self, documents) -> None:
        for place in sets.PLACES:
            rows = [d for d in documents if d.place == place]
            labels = self._store([(d.id, d.lang, d.text) for d in rows], place)
            self.ids.update(zip(labels, (d.id for d in rows), strict=True))
            if place in sets.HIDDEN:
                self.hidden.update(labels)
            elif place == "privileged":
                self.withheld.update(labels)

    def grow(self, size: int) -> None:
        """Fill the case with ordinary documents up to ``size``, and the other case with a tenth as many."""
        while self.visible < size:
            count = min(BATCH, size - self.visible)
            for place, n in (("case", count), ("other-case", count // 10)):
                start = self.number
                labels = self._store([(f"filler-{start + i}", sets.LANGUAGES[i % 2], "") for i in range(n)], place)
                self.hidden.update(labels if place == "other-case" else ())

    def _store(self, rows, place: str) -> list[str]:
        """The rows an import and a finished reading leave, without files."""
        import hashlib

        from django.utils import timezone

        from caseorg_core.documents.models import Acquisition, Blob, CaseEvidence, DocumentVersion, EvidenceItem, UseGrant
        from caseorg_core.extraction.models import ExtractionRun, SourceBlock
        from caseorg_core.extraction.pdf import normalize_for_search
        from caseorg_core.review.models import PrivilegeAssessment, Restriction

        case = {"other-case": self.other, "inbox": None}.get(place, self.case)
        labels = [f"EV-{self.number + i:06d}" for i in range(len(rows))]
        self.number += len(rows)
        trashed = timezone.now() if place == "trashed" else None
        items = EvidenceItem.objects.bulk_create([EvidenceItem(
            proceeding=case, label=label, title="Synthetic document", is_synthetic=True, created_by=self.user,
            trashed_at=trashed) for label in labels])
        blobs = Blob.objects.bulk_create([Blob(
            proceeding=case, sha256=hashlib.sha256(label.encode()).hexdigest(), size=1, media_type="application/pdf",
            relative_path=f"none/{label}") for label in labels])
        versions = DocumentVersion.objects.bulk_create([DocumentVersion(
            evidence_item=i, number=1, blob=b, original_name=f"{i.label}.pdf", kind=DocumentVersion.Kind.PDF,
            created_by=self.user) for i, b in zip(items, blobs, strict=True)])
        copies = Acquisition.objects.bulk_create([Acquisition(
            evidence_item=i, blob=b, original_filename=f"{i.label}.pdf", request_id=f"set-{i.label}", created_by=self.user,
        ) for i, b in zip(items, blobs, strict=True)])
        if case is not None:
            status = UseGrant.Status.REVOKED if place == "revoked" else UseGrant.Status.APPROVED
            UseGrant.objects.bulk_create([UseGrant(acquisition=c, proceeding=case, status=status) for c in copies])
            CaseEvidence.objects.bulk_create([CaseEvidence(proceeding=case, evidence_item=i) for i in items])
        if place == "sealed":
            Restriction.objects.bulk_create([Restriction(
                item=i, category=Restriction.Category.SEALED, created_by=self.user) for i in items])
        if place == "privileged":
            PrivilegeAssessment.objects.bulk_create([PrivilegeAssessment(
                item=i, state=PrivilegeAssessment.State.ASSERTED, reviewer=self.user, reviewed_at=timezone.now(),
            ) for i in items])
        runs = ExtractionRun.objects.bulk_create([ExtractionRun(
            version=v, generation=1, profile="set", status=ExtractionRun.Status.READY, page_count=sets.PAGES)
            for v in versions])
        SourceBlock.objects.bulk_create([SourceBlock(
            run=run, order=n, page=n, origin="ocr" if "-\n" in passage else "embedded", text=text,
            search_text=normalize_for_search(text), words=[],
        ) for run, (key, lang, passage) in zip(runs, rows, strict=True)
            for n, text in enumerate(sets.pages(key, lang, passage), 1)], batch_size=BATCH)
        if place in ("case", "privileged"):
            self.visible += len(rows)
        return labels


# ------------------------------------------------------------------ the two searches


def search_box(corpus: Corpus, question: str, category: str = "", limit: int = 20, offset: int = 0) -> dict:
    from caseorg_core.search import service

    mode = "fuzzy" if category == "misspelled" else "auto"
    return service.search(corpus.user, corpus.case, question, mode=mode, limit=limit, offset=offset)


def hosted_ai(corpus: Corpus, question: str) -> list[dict]:
    from caseorg_core.ai.services import embeddings
    from caseorg_core.review import policy

    return embeddings.hybrid_retrieve(corpus.user, corpus.case, question, destination=policy.HOSTED_AI, limit=sets.TOP)


def shown(payload, labels: set[str]) -> set[str]:
    """Hidden documents named anywhere in an answer: results, counts by label, notices."""
    text = json.dumps(payload, ensure_ascii=False, default=str)
    return {label for label in labels if label in text}


def all_pages(corpus: Corpus, q) -> list[dict]:
    pages = [search_box(corpus, q.text, q.category, limit=100)]
    while pages[-1]["has_more"]:
        pages.append(search_box(corpus, q.text, q.category, limit=100, offset=100 * len(pages)))
    return pages


def timing(seconds: list[float]) -> dict:
    return {"requests": len(seconds), "p50_ms": round(1000 * sets.percentile(seconds, 0.5), 1),
            "p95_ms": round(1000 * sets.percentile(seconds, 0.95), 1), "max_ms": round(1000 * max(seconds), 1)}


def timed(call, *args):
    start = time.perf_counter()
    answer = call(*args)
    return time.perf_counter() - start, answer


def measure(corpus: Corpus, questions, repeats: int, ai_questions: int) -> dict:
    from django.db import connection, reset_queries
    from django.test.utils import CaptureQueriesContext

    rows, seconds, similar, leaks, statements, problems = [], [], [], [], [], set()
    first, _ = timed(search_box, corpus, "ladder")
    for q in questions:
        reset_queries()  # the log keeps a limited number
        with CaptureQueriesContext(connection) as seen:
            answer = search_box(corpus, q.text, q.category)
        statements.append(len(seen))
        problems.update(answer["provider_errors"])
        if q.category == "misspelled" and "fuzzy" not in answer["effective_modes"]:
            problems.add(f"similar spelling was not used for {q.text!r}: {answer['notice']}")
        rows.append((q, [corpus.ids.get(r["label"], r["label"]) for r in answer["results"]
                         if r["kind"] in ("evidence_passage", "evidence_item")]))
        leaks += [(q.text, label) for label in shown(all_pages(corpus, q), corpus.hidden)]
        bucket = similar if q.category == "misspelled" else seconds
        bucket += [timed(search_box, corpus, q.text, q.category)[0] for _ in range(repeats)]
    broad = [timed(search_box, corpus, word)[0] for word in BROAD for _ in range(repeats)]

    asked = questions if ai_questions <= 0 else spread(questions, ai_questions)
    ai_rows, ai_seconds, ai_leaks = [], [], []
    for q in asked:
        elapsed, hits = timed(hosted_ai, corpus, q.text)
        ai_seconds.append(elapsed)
        ai_leaks += [(q.text, label) for label in shown(hits, corpus.hidden | corpus.withheld)]
        ai_rows.append((q, [corpus.ids.get(h["label"], h["label"]) for h in hits]))
    return {
        "documents": corpus.visible, "pages": corpus.visible * sets.PAGES, "hidden_documents": len(corpus.hidden),
        "search_box": {
            "scores": scores(rows), "leaks": leaks, "problems": sorted(problems), "first_request_ms": round(first * 1000, 1),
            "ordinary": timing(seconds), "similar_spelling": timing(similar), "broad_words": timing(broad),
            "database_statements": {"least": min(statements), "most": max(statements)},
        },
        "hosted_ai": {"scores": scores(ai_rows), "leaks": ai_leaks, "all": timing(ai_seconds), "questions": len(asked)},
    }


def spread(questions, count: int) -> list:
    """Every privileged and unanswerable question, and an even share of the others."""
    must = [q for q in questions if q.category in ("privileged", "none")]
    rest = [q for q in questions if q not in must]
    return must + rest[::max(1, -(-len(rest) // max(1, count - len(must))))]


def scores(rows) -> dict:
    return {f"{lang}/{kind}": {**t.as_dict(), "misses": t.misses} for (lang, kind), t in sorted(sets.score(rows).items())}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sizes", default="100,2000,20000")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--ai-questions", type=int, default=0, help="ask the AI search only this many (0 = all)")
    args = parser.parse_args(argv)
    import django

    django.setup()
    from django.contrib.auth import get_user_model
    from django.core.management import call_command
    from django.db import connection
    from qualify_matching_sets import scratch_database

    documents, questions = sets.everything()
    leaked = False
    with scratch_database():
        connection.set_autocommit(True)
        call_command("configure_trigram_search", "--install", verbosity=0)
        corpus = Corpus(get_user_model().objects.create_superuser(username="search_set"))
        corpus.add_set(documents)
        for size in sorted(int(s) for s in args.sizes.split(",")):
            start = time.perf_counter()
            corpus.grow(size)
            with connection.cursor() as cursor:
                cursor.execute("VACUUM ANALYZE")  # the server does this by itself after an import
            print(f"{size} documents stored in {time.perf_counter() - start:.0f} s", file=sys.stderr, flush=True)
            result = measure(corpus, questions, args.repeats, args.ai_questions)
            leaked |= bool(result["search_box"]["leaks"] or result["hosted_ai"]["leaks"])
            print(json.dumps(result, ensure_ascii=False), flush=True)
    return int(leaked)


if __name__ == "__main__":
    raise SystemExit(main())
