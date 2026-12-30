import json
from pathlib import Path

import numpy as np
from django.test import SimpleTestCase
from PIL import Image

from media import files, finish, looks, tone
from media.auth import UserError
from media.models import Media, Source, Trip

from .base import SorterTest, quiet, write_jpeg
from .test_cube import film, table, text

EXAMPLES = Path(__file__).with_name("tones.json")
LIGHT = {"brightness": 40, "contrast": 0, "curve": ""}


def examples():
    """Made once, and kept in a file that `frontend/tests/tone.test.ts` is tested with too."""
    tones = [{"brightness": b, "contrast": c, "curve": k} for k in tone.CURVES for b, c in ((0, 0), (35, 0), (-100, 60), (100, -100), (0, 100), (-20, -45))]
    return [{"tone": t, "levels": [round(float(v), 5) for v in tone.curve(t)[::17]]} for t in tones]


class CurveTest(SimpleTestCase):
    def test_the_examples_the_page_is_tested_with(self):
        """After changing a curve on purpose: raise `tone.VERSION`, write `examples()` to the file again, and make the page follow."""
        self.assertEqual(json.loads(EXAMPLES.read_text()), examples())

    def test_tones_never_swap_places_or_leave_the_picture(self):
        for curve in tone.CURVES:
            for b in range(-100, 101, 25):
                for c in range(-100, 101, 25):
                    v = tone.curve({"brightness": b, "contrast": c, "curve": curve})
                    self.assertTrue(np.isfinite(v).all() and (np.diff(v) > -1e-9).all() and v.min() > -1e-9 and v.max() < 1 + 1e-9, (b, c, curve))
                    if curve != "faded":
                        np.testing.assert_allclose(v[[0, -1]], [0, 1], atol=1e-9)

    def test_what_can_be_sent(self):
        self.assertEqual(tone.clean(LIGHT), LIGHT)
        self.assertIsNone(tone.clean({"brightness": 0, "contrast": 0, "curve": ""}))
        self.assertIsNone(tone.clean(None))
        for bad in ("soft", {}, {**LIGHT, "x": 1}, {**LIGHT, "curve": "wild"}, {**LIGHT, "curve": None}, {**LIGHT, "brightness": 101}, {**LIGHT, "contrast": True}, {**LIGHT, "contrast": .5}, {**LIGHT, "curve": []}):
            with self.assertRaises(ValueError, msg=bad):
                tone.clean(bad)

    def test_nothing_changes_nothing(self):
        im = Image.fromarray(np.arange(256 * 3, dtype=np.uint32).astype(np.uint8).reshape(16, 16, 3))
        self.assertIs(tone.on_photo(im, None), im)
        np.testing.assert_array_equal(np.asarray(tone.on_photo(im, {"brightness": 0, "contrast": 0, "curve": ""})), np.asarray(im))


class AdjustTest(SorterTest):
    def setUp(self):
        super().setUp()
        self.base = files.photo_dir(self.trip)
        self.photos(3, maker=write_jpeg)
        self.bring_in()
        self.vote(["share", "album", "album"])
        self.ids = list(self.trip.media.order_by("taken_at").values_list("id", flat=True))

    def finish(self):
        self.trip = Trip.objects.get()
        self.assertEqual(finish.finish(self.trip, quiet)["problems"], [])
        return {str(p.relative_to(self.base)): files.hash_file(p) for top in ("Album", "Share") for p in (self.base / top).rglob("*") if p.is_file()}

    def middle(self, name):
        with Image.open(self.base / name) as im:
            return np.asarray(im.convert("RGB"), np.float32).mean()

    def test_only_the_copies_of_that_photo_change_and_it_can_be_taken_off(self):
        originals = {m.path: files.hash_file(m.path) for m in self.trip.media.all()}
        before = self.finish()
        plain = self.middle("Album/DSC_0000.jpg")
        self.assertEqual(looks.adjust(self.trip, LIGHT, self.ids[:1]), 0)
        after = self.finish()
        self.assertEqual({n for n in before if after[n] != before[n]}, {"Album/DSC_0000.jpg", "Share/Feed/DSC_0000.jpg", "Share/Stories/DSC_0000.jpg"})
        self.assertGreater(self.middle("Album/DSC_0000.jpg"), plain + 15)
        with Image.open(self.trip.media.get(id=self.ids[0]).path) as im, Image.open(self.base / "Album/DSC_0000.jpg") as made:
            want = np.asarray(tone.on_photo(im.convert("RGB"), LIGHT), np.float32)
            self.assertLess(np.abs(want - np.asarray(made.convert("RGB"), np.float32)).mean(), 3)
        self.assertEqual({p: files.hash_file(p) for p in originals}, originals)
        looks.adjust(self.trip, {"brightness": 0, "contrast": 0, "curve": ""}, self.ids)
        self.assertEqual(self.finish(), before)

    def test_it_goes_on_after_the_look(self):
        p = self.root / "Hill_Rec709_G24.cube"
        p.write_bytes(text(table(film)))
        lut, m = looks.add(p), self.trip.media.get(id=self.ids[1])
        looks.choose(self.trip, lut, 60, [m.id])
        m = Media.objects.get(id=m.id)
        look, im = looks.key(m), Image.open(m.path).convert("RGB")
        dressed = looks.on_photo(im.copy(), m)
        looks.adjust(self.trip, LIGHT, [m.id])
        m = Media.objects.get(id=m.id)
        self.assertEqual(looks.key(m), f"{look}+tone1:40:0:")
        np.testing.assert_array_equal(np.asarray(looks.on_photo(im.copy(), m)), np.asarray(tone.on_photo(dressed, LIGHT)))

    def test_a_photo_from_google_gets_a_copy_then(self):
        folder = self.root / "takeout"
        self.photos(5, folder, write_jpeg)
        self.bring_in(Source.TAKEOUT, folder)
        m = self.trip.media.get(filename="DSC_0004.JPG")
        self.vote(["share", "album", "album", None, "album"])
        self.assertNotIn("Album/DSC_0004.jpg", self.finish())
        looks.adjust(self.trip, LIGHT, [m.id])
        self.assertIn("Album/DSC_0004.jpg", self.finish())

    def test_videos_cant(self):
        clip = Media.objects.create(trip=self.trip, source=Source.objects.get(), kind=Media.VIDEO, filename="a.mov", path=str(self.root / "a.mov"), sha256="a", analyzed=True)
        with self.assertRaisesRegex(UserError, "Only photos"):
            looks.adjust(self.trip, LIGHT, [clip.id])
        self.assertEqual(looks.adjust(self.trip, LIGHT, [clip.id, self.ids[0]]), 1)
        self.assertIsNone(Media.objects.get(id=clip.id).tone)

    def test_asking_for_it(self):
        self.sign_in()
        self.finish()
        url, since = f"/api/trips/{self.trip.id}/adjust", Trip.objects.get().revision
        self.assertEqual(self.post(url, {"ids": self.ids[:1], "tone": LIGHT}).json(), {"left": 0})
        changed = self.client.get(f"/api/trips/{self.trip.id}/changes?since={since}").json()["media"]
        # The folders are out of date then, as with a look.
        self.assertEqual([(m["id"], m["look"]["tone"], m["look"]["key"], m["made"][3]) for m in changed], [(self.ids[0], LIGHT, "tone1:40:0:", "")])
        self.assertEqual(self.post(url, {"ids": self.ids, "tone": {**LIGHT, "contrast": 500}}).status_code, 400)
        self.sign_in(self.friend)
        self.assertEqual(self.post(url, {"ids": self.ids, "tone": None}).status_code, 403)
        self.assertIsNone(self.client.get(f"/api/trips/{self.trip.id}/media").json()["media"][0]["look"])
