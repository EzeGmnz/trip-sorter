import io
from pathlib import Path

from PIL import Image

from media import analysis
from media.models import Media

from .base import SorterTest, write_jpeg, write_nef


class LoupeTest(SorterTest):
    def setUp(self):
        super().setUp()
        write_nef(self.card / "DSC_1.NEF")
        self.bring_in()
        self.m = Media.objects.get()
        self.sign_in(self.friend)

    def spot(self, x, y, m=None):
        m = m or self.m
        return self.client.get(f"/files/{m.id}/spot-{x}-{y}", {"v": m.version})

    def test_a_spot_is_cut_from_the_full_size_photo(self):
        full = Image.open(analysis.full_image(self.m))
        side = round(analysis.SPOT * max(full.size))
        r = self.spot(500, 500)
        self.assertEqual((r.status_code, r["Content-Type"]), (200, "image/jpeg"))
        self.assertIn("private", r["Cache-Control"])
        im = Image.open(io.BytesIO(r.content))
        self.assertEqual(im.size, (side, side))
        # It says nothing about when or where, because it's only for looking.
        self.assertEqual(dict(im.getexif()), {})

    def test_a_spot_at_the_edge_moves_inside(self):
        sizes = {Image.open(io.BytesIO(self.spot(x, y).content)).size for x, y in ((0, 0), (1000, 1000), (9999, 0))}
        self.assertEqual(len(sizes), 1)
        im = analysis.spot(self.m, 0, 0)
        whole = Image.open(analysis.full_image(self.m)).convert("RGB")
        self.assertEqual(im.getpixel((0, 0)), whole.getpixel((0, 0)))

    def test_a_missing_original_or_an_odd_address_is_not_found(self):
        for name in ("spot-1", "spot-1-2-3", "spot--5-5", "spot-12345-0"):
            self.assertEqual(self.client.get(f"/files/{self.m.id}/{name}", {"v": 1}).status_code, 404, name)
        Path(self.m.path).unlink()
        for made in analysis.folder(self.m.id).glob("full-*"):
            made.unlink()
        self.assertEqual(self.spot(500, 500).status_code, 404)

    def test_someone_who_is_not_signed_in_sees_nothing(self):
        self.client.cookies.clear()
        self.assertEqual(self.spot(500, 500).status_code, 401)
