from base64 import b64decode
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from PIL import Image
from pillow_heif import register_heif_opener

from caseorg_core.workspaces.models import Matter

from .models import Acquisition, Investigation


def photo(gps=None, **tags):
    exif = Image.Exif()
    exif.update({0x010F: "Example", 0x0110: "Example Camera 5", 0x0131: "Editor 2.0\x00", 0x0132: "2026:12:03 10:00:00"})
    exif.get_ifd(0x8769).update({0x9003: "2026:12:01 09:30:15", 0xA434: "Lens 28mm", **{int(k[1:], 16): v for k, v in tags.items()}})
    if gps:
        exif.get_ifd(0x8825).update(gps)
    out = BytesIO()
    Image.new("RGB", (40, 30), "navy").save(out, format="JPEG", exif=exif)
    return out.getvalue()


# Written by macOS from the picture below, held upright: stored on its side with a turn to apply.
UPRIGHT = b64decode(
    "AAAAJGZ0eXBoZWljAAAAAG1pZjFNaVBybWlhZk1pSEJoZWljAAABw21ldGEAAAAAAAAAIWhkbHIAAAAAAAAAAHBpY3QAAAAAAAAAAAAAAAAAAA"
    "AAJGRpbmYAAAAcZHJlZgAAAAAAAAABAAAADHVybCAAAAABAAAADnBpdG0AAAAAAAEAAAA4aWluZgAAAAAAAgAAABVpbmZlAgAAAAABAABodmMx"
    "AAAAABVpbmZlAgAAAQACAABFeGlmAAAAABppcmVmAAAAAAAAAA5jZHNjAAIAAQABAAAA5mlwcnAAAADFaXBjbwAAABNjb2xybmNseAACAAIABo"
    "AAAAAMY2xsaQDLAEAAAAAUaXNwZQAAAAAAAABQAAAAKAAAAAlpcm90AwAAABBwaXhpAAAAAAMICAgAAABxaHZjQwEDcAAAALAAAAAAAB7wAPz9"
    "+PgAAAsDoAABABdAAQwB//8DcAAAAwCwAAADAAADAB5wJKEAAQAjQgEBA3AAAAMAsAAAAwAAAwAeoBQgQcFMbiHuRZVNwICBgCCiAAEACUQBwG"
    "FyyERTZAAAABlpcG1hAAAAAAAAAAEAAQaBAgMFhoQAAAAsaWxvYwAAAABEAAACAAEAAAABAAACJwAAAEIAAgAAAAEAAAH3AAAAMAAAAAFtZGF0"
    "AAAAAAAAAIIAAAAGRXhpZgAATU0AKgAAAAgAAgEQAAIAAAACWAAAAAESAAMAAAABAAYAAAAAAAAAAAA+KAGvo2NGgXz//drP//bl+y/QB7D8xZ"
    "Bf51f7mKv/AZ///ilnp1ip7p/+HOvwYoH/b4XjtgAXoCdhJy1Dvbg="
)


def heic(size=(80, 40), exif=None, others=()):
    """A synthetic iPhone-style file: the left half is red and the right half blue."""
    register_heif_opener()
    image = Image.new("RGB", size, "red")
    image.paste("blue", (size[0] // 2, 0, *size))
    out = BytesIO()
    image.save(out, format="HEIF", save_all=bool(others), append_images=list(others), **({"exif": exif} if exif else {}))
    return out.getvalue()


class PhotoTests(TestCase):
    def setUp(self):
        self.enterContext(self.settings(OSINT_VAULT_DIR=Path(self.enterContext(TemporaryDirectory()))))
        self.client.force_login(get_user_model().objects.create_user(username="photo-reader"))
        self.inv = Investigation.objects.create(owner_id=self.client.session["_auth_user_id"],
                                                matter=Matter.objects.create(), title="Harbour")
        self.base = f"/api/investigations/{self.inv.pk}/originals"

    def details(self, data, name="photo.jpg"):
        source = self.client.post(self.base, {"request_id": str(uuid4()), "file": SimpleUploadedFile(name, data)}).json()["id"]
        return self.client.get(f"{self.base}/{source}/photo")

    def test_camera_date_and_position(self):
        gps = {1: "S", 2: (33.0, 51.0, 30.0), 3: "E", 4: (151.0, 12.0, 45.0), 5: b"\x01", 6: 4.25}
        self.assertEqual(self.details(photo(gps, x9011="+11:00")).json(), {
            "width": 40, "height": 30, "camera": "Example Camera 5", "lens": "Lens 28mm", "software": "Editor 2.0",
            "taken": "2026-12-01T09:30:15+11:00", "changed": "2026-12-03T10:00:00",
            "location": {"latitude": -33.858333, "longitude": 151.2125, "altitude": -4.2}})

    def test_missing_or_impossible_values_are_left_out(self):
        self.assertEqual(self.details(photo()).json()["taken"], "2026-12-01T09:30:15")
        for gps in ({1: "N", 2: (0.0, 0.0, 0.0), 3: "E", 4: (0.0, 0.0, 0.0)}, {1: "N", 2: (99.0, 0.0, 0.0), 3: "E", 4: (1.0, 0.0, 0.0)},
                    {2: (10.0, 0.0, 0.0), 4: (1.0, 0.0, 0.0)}):
            self.assertIsNone(self.details(photo(gps)).json()["location"], gps)
        plain = BytesIO()
        Image.new("RGB", (8, 8)).save(plain, format="PNG")
        found = self.details(plain.getvalue(), "plain.png").json()
        self.assertEqual((found["camera"], found["taken"], found["location"]), ("", None, None))
        self.assertEqual(self.details(b"not an image").status_code, 400)
        self.assertEqual(self.details(b"words", "note.txt").status_code, 404)

    def test_heic_details_preview_and_region(self):
        exif = Image.Exif()
        exif.update({0x010F: "Example", 0x0110: "Example Phone"})
        exif.get_ifd(0x8769).update({0x9003: "2026:12:01 09:30:15"})
        exif.get_ifd(0x8825).update({1: "N", 2: (49.0, 15.0, 0.0), 3: "W", 4: (123.0, 6.0, 0.0)})
        found = self.details(heic(exif=exif), "IMG_0001.HEIC").json()
        self.assertEqual((found["camera"], found["taken"]), ("Example Phone", "2026-12-01T09:30:15"))
        self.assertEqual((found["location"]["latitude"], found["location"]["longitude"]), (49.25, -123.1))
        self.assertEqual((found["width"], found["height"]), (80, 40))
        page = f"{self.base}/{Acquisition.objects.get().pk}/visual/1"
        shown = self.client.get(page)
        picture = Image.open(BytesIO(shown.content))
        self.assertEqual((picture.size, shown["X-Page-Count"]), ((80, 40), "1"))
        self.assertGreater(picture.getpixel((10, 20))[0], 200)
        self.assertGreater(picture.getpixel((70, 20))[2], 200)
        saved = self.client.post(page, {"x": 0, "y": 0, "width": 40, "height": 40, "preview_sha256": shown["X-Preview-SHA256"]},
                                 content_type="application/json")
        self.assertEqual(saved.status_code, 201, saved.content)

    def test_heic_with_several_pictures_shows_the_main_one(self):
        self.details(heic(others=[Image.new("RGB", (30, 30), "green")]), "burst.heic")
        shown = self.client.get(f"{self.base}/{Acquisition.objects.get().pk}/visual/1")
        self.assertEqual(Image.open(BytesIO(shown.content)).size, (80, 40))
        self.assertEqual(self.details(b"\x00\x00\x00\x18ftypheic", "damaged.heic").status_code, 400)

    def test_upright_heic_is_turned_once(self):
        found = self.details(UPRIGHT, "upright.heic").json()
        self.assertEqual((found["width"], found["height"]), (40, 80))
        shown = self.client.get(f"{self.base}/{Acquisition.objects.get().pk}/visual/1")
        picture = Image.open(BytesIO(shown.content))
        self.assertEqual(picture.size, (40, 80))
        self.assertGreater(picture.getpixel((20, 10))[0], 200)
        self.assertGreater(picture.getpixel((20, 70))[2], 200)
