from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from caseorg_core.workspaces.models import Matter

from .documents.scope import original_path
from .models import Investigation, PlaceObservation, SourceAnchor


class PlaceTests(TestCase):
    def setUp(self):
        self.enterContext(self.settings(OSINT_VAULT_DIR=Path(self.enterContext(TemporaryDirectory()))))
        owner = get_user_model().objects.create_user(username="synthetic-cartographer")
        self.inv = Investigation.objects.create(owner=owner, matter=Matter.objects.create(), title="Park inventory")
        self.client.force_login(owner)
        self.base = f"/api/investigations/{self.inv.pk}"
        self.url = self.base + "/places"
        self.original, self.anchor = self.passage("Beacon at the pier")

    def post(self, url, **fields):
        return self.client.post(url, fields, content_type="application/json")

    def patch(self, url, **fields):
        return self.client.patch(url, fields, content_type="application/json")

    def passage(self, text):
        source = self.client.post(self.base + "/originals", {
            "request_id": str(uuid4()), "file": SimpleUploadedFile("inventory.txt", text.encode()),
        }).json()
        anchor = self.post(f"{self.base}/originals/{source['id']}/anchors",
                           kind="text", page=1, start=0, end=len(text)).json()
        return source, anchor["id"]

    def fields(self, **changes):
        return {"request_id": str(uuid4()), "title": "Pier", "anchor_ids": [self.anchor],
                "precision": "point", "latitude": 0, "longitude": 0, **changes}

    def test_precision_bounds_and_unknown_locations(self):
        for changes in ({"latitude": -91}, {"longitude": 181}, {"latitude": "NaN"}, {"latitude": None},
                        {"radius_km": 1}, {"precision": "unknown"}, {"precision": "area", "radius_km": 0},
                        {"precision": "area", "radius_km": 20_001}, {"anchor_ids": []}):
            with self.subTest(changes=changes):
                self.assertEqual(self.post(self.url, **self.fields(**changes)).status_code, 400)
        for latitude, longitude in [(-90, 180), (90, -180)]:
            point = self.post(self.url, **self.fields(latitude=latitude, longitude=longitude)).json()
            self.assertEqual((point["latitude"], point["longitude"]), (latitude, longitude))
        detail = f"{self.url}/{point['id']}"
        area = self.patch(detail, precision="area", radius_km=20_000).json()
        self.assertEqual((area["latitude"], area["radius_km"]), (90, 20_000))
        unknown = self.patch(detail, precision="unknown").json()
        self.assertEqual([unknown[k] for k in ("latitude", "longitude", "radius_km")], [None] * 3)
        self.assertEqual(self.patch(detail, precision="point").status_code, 400)

    def test_open_original_correct_retry_and_retract(self):
        fields = self.fields()
        response = self.post(self.url, **fields)
        self.assertEqual(response.status_code, 201, response.content)
        saved = response.json()
        detail = f"{self.url}/{saved['id']}"
        self.assertEqual(self.post(self.url, **fields).json(), saved)
        self.assertEqual(self.post(self.url, **{**fields, "title": "Elsewhere"}).status_code, 409)
        citation, = self.client.get(detail).json()["citations"]
        self.assertEqual((citation["anchor_id"], citation["original_id"], citation["version"], citation["sha256"],
                          citation["quote"]), (self.anchor, self.original["id"], 1, self.original["sha256"],
                                               "Beacon at the pier"))
        self.post(self.url, **self.fields(title="Acre"))
        page = self.client.get(self.url, {"place_id": saved["id"], "page_size": 1, "anchor_id": self.anchor}).json()
        self.assertEqual((page["page"], page["places"][0]["id"], page["places"][0]["latitude"]), (2, saved["id"], 0))
        self.assertNotIn("citations", page["places"][0])
        corrected = self.patch(detail, longitude=-3, note="Rechecked").json()
        self.assertEqual((corrected["id"], corrected["longitude"], corrected["citations"]), (saved["id"], -3, [citation]))
        self.assertEqual(self.client.delete(detail).status_code, 204)
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.assertEqual(self.post(self.url, **fields).status_code, 404)
        self.assertTrue(SourceAnchor.objects.filter(pk=self.anchor).exists())

    def test_all_links_and_originals_control_visibility(self):
        identity, identity_anchor = self.passage("The pier is named Beacon")
        dated, dated_anchor = self.passage("Survey held in July")
        entity = self.post(self.base + "/entities", request_id=str(uuid4()), kind="place",
                           label="Beacon", anchor_id=identity_anchor).json()["id"]
        event = self.post(self.base + "/timeline", request_id=str(uuid4()), title="Survey", precision="unknown",
                          anchor_ids=[dated_anchor]).json()["id"]
        chart, chart_anchor = self.passage("Orientation confirmed by survey")
        payload = self.fields(entity_id=entity, event_id=event, anchor_ids=[self.anchor, chart_anchor])
        place = self.post(self.url, **payload).json()
        detail = f"{self.url}/{place['id']}"
        self.assertEqual(place["entity"], {"id": entity, "label": "Beacon"})
        self.assertEqual((place["event"]["title"], place["event"]["precision"]), ("Survey", "unknown"))
        analysis = self.url + "/spatial"
        observed, = self.client.get(analysis).json()["places"]
        self.assertEqual(observed["event"]["id"], event)
        self.assertNotIn("citations", observed)
        filters = {"original_id": self.original["id"], "event_id": event, "entity_id": entity}
        self.assertEqual(self.client.get(self.url, filters).json()["total"], 1)
        other = Investigation.objects.create(owner=self.inv.owner, matter=Matter.objects.create(), title="Other park")
        self.assertEqual(self.post(f"/api/investigations/{other.pk}/places", **payload).status_code, 404)
        for source in [identity, dated, self.original, chart]:
            grant = f"{self.base}/originals/{source['id']}"
            self.patch(grant, read_allowed=False)
            self.assertEqual(self.client.get(detail).status_code, 404)
            self.assertEqual(self.client.get(analysis).json()["places"], [])
            self.assertEqual(self.client.get(self.url).json()["total"], 0)
            self.assertEqual(self.client.get(self.url, {"place_id": place["id"]}).status_code, 404)
            if source != self.original:
                self.assertEqual(self.client.get(self.url, {"anchor_id": self.anchor}).json()["total"], 0)
            self.patch(grant, read_allowed=True)
        original_path(self.inv.matter_id, identity["sha256"]).unlink()
        self.assertEqual(self.client.get(detail).status_code, 409)
        self.assertEqual(self.client.get(analysis).status_code, 409)
        self.assertEqual(self.client.get(self.url, {"original_id": self.original["id"]}).status_code, 409)
        self.assertEqual(self.post(self.url, **self.fields(entity_id=entity)).status_code, 409)
        self.assertEqual(PlaceObservation.objects.count(), 1)
        self.assertEqual(self.client.delete(f"{self.base}/timeline/{event}").status_code, 204)
        self.assertEqual(self.client.get(self.url).json()["places"], [])
