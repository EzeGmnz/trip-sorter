import io
from pathlib import Path

from django.conf import settings
from PIL import Image

from media import analysis, files
from media.models import Media, Source

from .base import SorterTest, write_jpeg, write_nef


class DownloadTest(SorterTest):
    def setUp(self):
        super().setUp()
        self.sign_in(self.friend)

    def get(self, m, **query):
        return self.client.get(f"/files/{m.id}/download", {"v": m.version, **query})

    def opened(self, response):
        im = Image.open(io.BytesIO(b"".join(response.streaming_content)))
        im.load()
        return im

    def test_a_raw_file_is_full_size_upright_and_dated_without_the_place(self):
        write_nef(self.card / "DSC_1.NEF", gps=True)
        self.bring_in()
        m = Media.objects.get()
        self.assertIsNotNone(m.latitude)
        before = files.hash_file(m.path)
        analysis.rotate([m], 1)
        r = self.get(m)
        self.assertEqual(r["Content-Disposition"], 'attachment; filename="DSC_1.jpg"')
        im = self.opened(r)
        self.assertEqual((im.format, im.size), ("JPEG", (600, 900)))
        exif = im.getexif()
        self.assertEqual(exif.get_ifd(34665)[36867], "2026:05:01 10:00:00")
        self.assertEqual((dict(exif.get_ifd(34853)), exif.get(274)), ({}, None))
        self.assertIn("icc_profile", im.info)
        # The picture is exactly the one that's zoomed into.
        with Image.open(analysis.full_image(m)) as full:
            self.assertEqual(full.tobytes(), im.tobytes())
        self.assertEqual((files.hash_file(m.path), before), (m.sha256, before))

    def test_a_photo_that_was_turned_by_its_camera(self):
        write_jpeg(self.root / "phone/IMG 1é.JPG", orientation=6, gps=True)
        self.bring_in(Source.FOLDER, self.root / "phone")
        r = self.get(Media.objects.get(), show=1)
        self.assertTrue(r["Content-Disposition"].startswith("inline"))
        self.assertIn("IMG%201%C3%A9.jpg", r["Content-Disposition"].replace("e%CC%81", "%C3%A9"))
        im = self.opened(r)
        self.assertEqual(im.size, (600, 900))
        self.assertFalse(im.getexif().get_ifd(34853))

    def test_what_cannot_be_downloaded(self):
        write_nef(self.card / "a.NEF")
        self.bring_in()
        m = Media.objects.get()
        Path(m.path).rename(self.root / "away.NEF")
        self.assertEqual(self.get(m).status_code, 404)
        r = self.client.get(f"/api/media/{m.id}/prepare")
        self.assertEqual(r.status_code, 400)
        self.assertIn("isn't available", r.json()["error"])
        self.assertEqual(self.client.get(f"/files/{m.id}/full").status_code, 404)
        (self.root / "away.NEF").rename(m.path)
        self.assertEqual(self.client.get(f"/api/media/{m.id}/prepare").json(), {"ok": True})
        self.assertEqual(self.get(m).status_code, 200)
        Media.objects.update(kind=Media.VIDEO)
        self.assertEqual(self.get(m).status_code, 404)
        self.client.cookies.clear()
        self.assertEqual(self.get(m).status_code, 401)
        self.assertFalse(list(settings.PHOTO_TRIPS.glob("**/*.jpg")))
