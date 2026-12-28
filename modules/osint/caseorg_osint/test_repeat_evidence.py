from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from caseorg_core.workspaces.models import Matter

from .acquisitions import capture
from .assessment_models import SourceAssessment, assessment_map
from .documents import scope
from .models import Investigation, SourceAnchor
from .repeat_evidence import repeat_groups


class RepeatEvidenceTests(TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.enterContext(self.settings(OSINT_VAULT_DIR=Path(folder)))
        self.user = get_user_model().objects.create_user(username="synthetic-analyst")
        self.client.force_login(self.user)
        self.inv = Investigation.objects.create(matter=Matter.objects.create(), owner=self.user, title="Notice")
        self.quote = "Tenders for the bridge survey close on 26 December."

    def record(self, text, *, investigation=None, **fields):
        return capture(investigation or self.inv, self.user, SimpleUploadedFile("notice.txt", text.encode()),
                       {"request_id": uuid4(), "url": "https://example.test/news", **fields})[0]

    def test_reader_finds_direct_matches_and_excludes_hidden_or_unrelated_sources(self):
        original = self.record(self.quote)
        identical = self.record(self.quote, previous=original.pk)
        reformatted = self.record(self.quote.replace(" ", "\n"))
        same_origin = self.record("A later account attributes the date to the city.")
        self.record("An independent field note from the same website.")
        for source, label in ((original, "City release"), (same_origin, " city   RELEASE ")):
            SourceAssessment.objects.create(acquisition=source, origin=label, assessed_by=self.user)
        withdrawn = self.record(self.quote)
        withdrawn.read_allowed = False
        withdrawn.save(update_fields=["read_allowed"])
        other = Investigation.objects.create(matter=Matter.objects.create(), owner=self.user, title="Separate")
        self.record(self.quote, investigation=other)

        url = f"/api/investigations/{self.inv.pk}/originals"
        response = self.client.get(f"{url}/{original.pk}/repeats")
        self.assertEqual(response.status_code, 200)
        self.assertEqual({m["id"]: m["reasons"] for m in response.json()["matches"]}, {
            identical.pk: ["identical_file", "capture_series"],
            reformatted.pk: ["matching_text"],
            same_origin.pk: ["declared_origin"],
        })
        self.assertNotContains(response, "City release")
        self.assertEqual(self.client.get(f"{url}/{withdrawn.pk}/repeats").status_code, 404)

    def test_matching_sentence_in_different_articles_before_citation(self):
        statement = "Field staff recorded the revised completion date for the western bridge survey."
        first = self.record("First bulletin. " + statement + " Read more.")
        second = self.record("From the local gazette. " + statement.replace("western bridge", "western\nbridge"))
        self.record("Another article. Read more.")
        other = Investigation.objects.create(matter=Matter.objects.create(), owner=self.user, title="Separate")
        self.record("Separate bulletin. " + statement, investigation=other)
        url = f"/api/investigations/{self.inv.pk}/originals/{first.pk}/repeats"
        matches = self.client.get(url).json()["matches"]
        self.assertEqual([(m["id"], m["reasons"]) for m in matches], [(second.pk, ["shared_text"])])
        source_a, source_b = [s for s in scope.originals(self.inv, self.user).order_by("pk")
                              if s.pk in (first.pk, second.pk)]
        whole_a = SourceAnchor.objects.create(acquisition=first, kind="file")
        whole_b = SourceAnchor.objects.create(acquisition=second, kind="file")
        start = len("First bulletin. ")
        excerpt = SourceAnchor.objects.create(acquisition=first, kind="text", page=1, start=start,
                                              end=start + len(statement), quote=statement)
        other_excerpt = SourceAnchor.objects.create(acquisition=first, kind="text", page=1, start=0, end=15,
                                                    quote="First bulletin.")
        for a in (whole_a, excerpt):
            with self.assertNumQueries(1):
                self.assertEqual(repeat_groups([source_a, source_b], [a, whole_b], {}), [{
                    "reason": "shared_text", "original_ids": [first.pk, second.pk], "anchor_ids": [a.pk, whole_b.pk],
                }])
        self.assertEqual(repeat_groups([source_a, source_b], [other_excerpt, whole_b], {}), [])

    def test_overlap_requires_two_selected_originals_and_a_substantive_matching_passage(self):
        original = self.record(self.quote)
        copy = self.record("Other coverage: " + self.quote)
        short = "bridge"
        def passage(source, text, offset):
            return SourceAnchor.objects.create(acquisition=source, kind="text", page=1, start=offset,
                                               end=offset + len(text), quote=text)
        first = passage(original, self.quote, 0)
        passage(original, self.quote, 0)
        copied = passage(copy, self.quote, len("Other coverage: "))
        passage(original, short, self.quote.index(short))
        passage(copy, short, len("Other coverage: ") + self.quote.index(short))
        originals = list(scope.originals(self.inv, self.user))
        anchors = list(scope.source_anchors(self.inv, self.user))
        reviews = assessment_map(s.pk for s in originals)
        with self.assertNumQueries(0):
            self.assertEqual(repeat_groups(originals, anchors, reviews), [{
                "reason": "shared_passage", "original_ids": [original.pk, copy.pk], "anchor_ids": [first.pk, copied.pk],
            }])
            self.assertEqual(repeat_groups([original], anchors, reviews), [])
            self.assertEqual(repeat_groups(originals, [first], reviews), [])
        url = f"/api/investigations/{self.inv.pk}/originals/{original.pk}/repeats"
        self.assertEqual(self.client.get(url).json()["matches"][0]["reasons"], ["shared_passage"])
