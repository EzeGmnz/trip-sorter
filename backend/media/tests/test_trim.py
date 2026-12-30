import io
import json
import math
import random
from pathlib import Path
from unittest import mock

import numpy as np
from django.test import SimpleTestCase
from PIL import Image

from media import analysis, arrange, editors, files, finish, looks, trim, undo
from media.auth import UserError
from media.models import Media, Trip

from .base import SorterTest, quiet, write_jpeg

EXAMPLES = Path(__file__).with_name("trims.json")


def examples():
    """Made once, and kept in a file that `frontend/tests/trim.test.ts` is tested with too."""
    rng, out = random.Random(5), []
    for _ in range(80):
        size = rng.choice(([6000, 4000], [4000, 6000], [4032, 3024], [2000, 2000], [1200, 5000]))
        w, h = rng.uniform(.1, 1), rng.uniform(.1, 1)
        box = [round(v, 4) for v in (rng.uniform(0, 1 - w), rng.uniform(0, 1 - h), w, h)]
        angle = rng.choice((0, round(rng.uniform(-20, 20), 1), round(rng.uniform(-3, 3), 1)))
        out.append({"size": size, "box": box, "angle": angle, "fitted": trim.fitted(box, angle, size)})
    return out


def corners_inside(box, angle, size):
    """Whether no corner shows something that isn't in the photo, worked out in another way than `fitted` does it."""
    (w, h), (left, top, width, height), t = size, box, math.radians(-angle)
    for x, y in ((left, top), (left + width, top), (left, top + height), (left + width, top + height)):
        x, y = (x - .5) * w, (y - .5) * h
        if abs(x * math.cos(t) - y * math.sin(t)) > w / 2 + 1 or abs(x * math.sin(t) + y * math.cos(t)) > h / 2 + 1:
            return False
    return True


def dots(w, h, places):
    a = np.full((h, w, 3), 40, np.uint8)
    for x, y in places:
        a[round(y * h) - 6:round(y * h) + 6, round(x * w) - 6:round(x * w) + 6] = 250
    return Image.fromarray(a)


def bright_at(im):
    y, x = np.nonzero(np.asarray(im.convert("L")) > 170)
    return x.mean() / im.width, y.mean() / im.height


def apart(a, b):
    """How different two pictures are, without the noise that a JPEG adds."""
    a, b = (np.asarray(im.convert("RGB").resize((90, 60), Image.Resampling.BOX), np.float32) for im in (a, b))
    return np.abs(a - b).mean()


class GeometryTest(SimpleTestCase):
    def test_the_examples_the_page_is_tested_with(self):
        """After changing how boxes fit on purpose: write `examples()` to the file again, and make the page follow."""
        self.assertEqual(json.loads(EXAMPLES.read_text()), examples())

    def test_no_corner_is_ever_empty(self):
        for e in examples():
            self.assertTrue(corners_inside(e["fitted"], e["angle"], e["size"]), e)
            x, y, w, h = e["fitted"]
            # It keeps its shape and its middle, and isn't smaller than it has to be.
            if e["box"][2] - w > .001 and corners_inside(e["box"], 0, e["size"]) and abs(x + w / 2 - e["box"][0] - e["box"][2] / 2) < .001:
                self.assertAlmostEqual(w / h, e["box"][2] / e["box"][3], 2)
                more = 1.02
                self.assertFalse(corners_inside([x + w / 2 - w * more / 2, y + h / 2 - h * more / 2, w * more, h * more], e["angle"], [n * 1. for n in e["size"]]), e)

    def test_a_place_is_where_the_picture_shows_it(self):
        for size in ((900, 600), (600, 900)):
            for angle in (0, 7.5, -18):
                for box in ([0, 0, 1, 1], [.2, .3, .5, .45]):
                    cut = {"angle": angle, "box": trim.fitted(box, angle, size)}
                    im = trim.on_photo(dots(*size, [(.52, .47)]), cut)
                    self.assertEqual(im.size, trim.size_of(size, cut))
                    x, y, w, h = trim.inside([.5, .45, .04, .04], cut, size)
                    seen = bright_at(im)
                    self.assertLess(math.hypot((x + w / 2 - seen[0]) * im.width, (y + h / 2 - seen[1]) * im.height), 1.5, (size, angle, box))
        self.assertIsNone(trim.inside([0, 0, .1, .1], {"angle": 0., "box": [.5, .5, .5, .5]}, (900, 600)))

    def test_turning_to_the_right_lowers_the_right_side(self):
        level = dots(900, 600, [(.8, .5)])
        self.assertGreater(bright_at(trim.on_photo(level, {"angle": 5., "box": trim.fitted([0, 0, 1, 1], 5, (900, 600))}))[1], .52)

    def test_what_can_be_sent(self):
        whole = {"angle": 0, "box": [0, 0, 1, 1]}
        self.assertIsNone(trim.clean(None, (900, 600)))
        self.assertIsNone(trim.clean(whole, (900, 600)))
        self.assertEqual(trim.clean({"angle": 0, "box": [.1, .1, .5, .5]}, (900, 600)), {"angle": 0., "box": [.1, .1, .5, .5]})
        self.assertLess(trim.clean({**whole, "angle": 5}, (900, 600))["box"][2], .95)
        for bad in ("x", {}, {**whole, "angle": 21}, {**whole, "angle": float("nan")}, {**whole, "angle": True}, {**whole, "more": 1}, {**whole, "box": [0, 0, 1]}, {**whole, "box": [0, 0, .05, 1]},
                    {**whole, "box": [.5, 0, .6, 1]}, {**whole, "box": [-.1, 0, 1, 1]}, {**whole, "box": [0, 0, "1", 1]}, {**whole, "box": None}):
            with self.assertRaises(ValueError, msg=bad):
                trim.clean(bad, (900, 600))


class CropTest(SorterTest):
    def setUp(self):
        super().setUp()
        self.base = files.photo_dir(self.trip)
        self.photos(3, maker=write_jpeg)
        self.bring_in()
        self.vote(["share", "album", "album"])
        self.m = self.trip.media.order_by("taken_at").first()
        self.sum = files.hash_file(self.m.path)

    def again(self):
        self.m = Media.objects.select_related("trip").get(id=self.m.id)
        return self.m

    def finish(self):
        self.assertEqual(finish.finish(Trip.objects.get(), quiet)["problems"], [])
        return {str(p.relative_to(self.base)): files.hash_file(p) for top in ("Album", "Share") for p in (self.base / top).rglob("*") if p.is_file()}

    def test_previews_and_copies_are_cropped_and_all_of_it_comes_back(self):
        before, size, version = self.finish(), analysis.size_of(self.m), self.m.version
        looks.cut(self.trip, {"angle": 0, "box": [.5, 0, .5, .5]}, self.m.id)
        m = self.again()
        self.assertGreater(m.version, version)
        self.assertEqual(analysis.shown_size(m), (round(size[0] / 2), round(size[1] / 2)))
        for name in ("view.jpg", "thumb.jpg"):
            with Image.open(analysis.folder(m.id) / name) as im:
                self.assertAlmostEqual(im.width / im.height, size[0] / size[1], 1)
        with Image.open(analysis.full_image(m)) as im, Image.open(m.path) as whole:
            self.assertEqual(im.size, analysis.shown_size(m))
            want = whole.convert("RGB").crop((size[0] // 2, 0, size[0], size[1] // 2))
            other = whole.convert("RGB").crop((0, size[1] // 2, size[0] // 2, size[1]))
            self.assertLess(apart(im, want), 5)
            self.assertGreater(apart(im, other), 20)
        with Image.open(analysis.whole_view(m)) as im:
            self.assertAlmostEqual(im.width / im.height, size[0] / size[1], 1)
        after = self.finish()
        self.assertEqual({n for n in before if after[n] != before[n]}, {"Album/DSC_0000.jpg", "Share/Feed/DSC_0000.jpg", "Share/Stories/DSC_0000.jpg"})
        with Image.open(self.base / "Album/DSC_0000.jpg") as im:
            self.assertEqual(im.size, analysis.shown_size(m))
        self.assertEqual(self.finish(), after)
        looks.cut(self.trip, None, m.id)
        self.assertFalse((analysis.folder(m.id) / "whole.jpg").exists())
        self.assertEqual(self.finish(), before)
        self.assertEqual(files.hash_file(m.path), self.sum)

    def test_undoing_a_finish_takes_the_cropped_copy_back(self):
        looks.cut(self.trip, {"angle": 3, "box": [.1, .1, .6, .6]}, self.m.id)
        self.finish()
        self.assertEqual(undo.undo_last(Trip.objects.get())["kept_edited"], [])
        self.assertFalse((self.base / "Album/DSC_0000.jpg").exists())
        self.assertEqual(files.hash_file(self.again().path), self.sum)

    def test_turning_takes_the_crop_along(self):
        looks.cut(self.trip, {"angle": 0, "box": [.5, 0, .5, .5]}, self.m.id)
        with Image.open(analysis.full_image(self.again())) as im:
            before = im.convert("RGB").transpose(Image.Transpose.ROTATE_270)
        analysis.rotate([self.m], 1)
        self.assertEqual(self.again().trim["box"], [.5, .5, .5, .5])
        with Image.open(analysis.full_image(self.m)) as im:
            self.assertEqual(im.size, before.size)
            self.assertLess(apart(im, before), 5)
        analysis.rotate([self.m], 3)
        self.assertEqual(self.again().trim["box"], [.5, 0, .5, .5])

    def test_faces_follow_and_old_crops_for_instagram_go(self):
        Media.objects.filter(id=self.m.id).update(faces=[[.7, .1, .1, .1], [.1, .8, .1, .1]], focus=[])
        arrange.crop(self.trip, self.m.id, "feed", {"x": .1, "y": .5, "z": 1.5, "o": 1})
        looks.cut(self.trip, {"angle": 0, "box": [.5, 0, .5, .5]}, self.m.id)
        m = self.again()
        self.assertEqual(analysis.subjects(m)[0], [[.4, .2, .2, .2]])
        self.assertEqual(m.faces, [[.7, .1, .1, .1], [.1, .8, .1, .1]])
        self.assertEqual(Trip.objects.get().arrangement.crops["feed"], {})

    def test_the_preview_is_made_from_what_there_is_when_the_original_is_gone(self):
        with mock.patch.object(analysis, "open_full", side_effect=OSError):
            looks.cut(self.trip, {"angle": 2, "box": [.2, .2, .6, .6]}, self.m.id)
        with Image.open(analysis.folder(self.m.id) / "view.jpg") as im:
            self.assertAlmostEqual(im.width / im.height, analysis.shown_size(self.again())[0] / analysis.shown_size(self.m)[1], 1)

    def test_what_the_editor_shows_is_all_of_it(self):
        self.sign_in()
        url = f"/api/trips/{self.trip.id}/adjust"
        self.assertEqual(self.post(url, {"ids": [self.m.id], "trim": {"angle": 0, "box": [0, 0, .5, 1]}}).json(), {"left": 0})
        m = self.again()
        for name, shape in (("look-0-whole", analysis.size_of(m)), ("look-0", analysis.shown_size(m)), ("look-0-small", analysis.shown_size(m)), ("view", analysis.shown_size(m)), ("full", analysis.shown_size(m))):
            answer = self.client.get(f"/files/{m.id}/{name}")
            with Image.open(io.BytesIO(answer.getvalue())) as im:
                self.assertAlmostEqual(im.width / im.height, shape[0] / shape[1], 1, name)
        shown = next(x for x in self.client.get(f"/api/trips/{self.trip.id}/media").json()["media"] if x["id"] == m.id)
        self.assertEqual(([shown["w"], shown["h"]], shown["look"]["trim"]), (list(analysis.shown_size(m)), {"angle": 0., "box": [0., 0., .5, 1.]}))
        ids = list(self.trip.media.values_list("id", flat=True))
        for bad in ({"ids": ids, "trim": None}, {"ids": [m.id], "trim": {"angle": 90, "box": [0, 0, 1, 1]}}, {"ids": [99999], "trim": None}):
            self.assertEqual(self.post(url, bad).status_code, 400, bad)
        self.assertIsNotNone(self.again().trim)


class OpenTest(SorterTest):
    def setUp(self):
        super().setUp()
        self.photos(2)
        self.photos(1, self.card / "DCIM" / "B", write_jpeg)
        self.bring_in()
        self.folder = files.photo_dir(self.trip) / "Photos/Edited RAW"
        self.raw, self.jpeg = self.trip.media.get(filename="DSC_0000.NEF"), self.trip.media.get(filename="DSC_0000.JPG")

    def open(self, m, app):
        with mock.patch("media.system.edit") as edit, mock.patch("media.system.reveal") as reveal:
            out = editors.open_in(m, app)
        return out, edit.call_args and edit.call_args.args, reveal.call_args and reveal.call_args.args

    def test_only_a_checked_copy_opens_and_what_was_done_to_it_stays(self):
        for m in (self.raw, self.jpeg):
            copy, asked, _ = self.open(m, "lightroom")
            self.assertEqual((copy, asked), (self.folder / m.filename, ("lightroom", self.folder / m.filename)))
            self.assertEqual(files.hash_file(copy), m.sha256)
            self.assertFalse(copy.samefile(m.path))
            copy.write_bytes(b"edited")
            self.assertEqual(self.open(m, "photoshop")[0].read_bytes(), b"edited")
            self.assertEqual(files.hash_file(m.path), m.sha256)
        self.assertEqual([p.name for p in self.folder.iterdir() if p.name.startswith(".")], [])

    def test_a_raw_opens_the_way_the_app_turned_it(self):
        Media.objects.filter(id=self.raw.id).update(orientation=6)
        self.raw.refresh_from_db()
        copy = self.open(self.raw, "lightroom")[0]
        self.assertEqual(files.sidecar_orientation(copy.with_suffix(".xmp")), 6)
        # A JPEG says it itself, and a note next to it would be read for the RAW.
        note = copy.with_suffix(".xmp").read_bytes()
        self.open(self.jpeg, "lightroom")
        self.assertEqual(copy.with_suffix(".xmp").read_bytes(), note)

    def test_its_own_notes_come_along(self):
        note = self.root / "DSC_0000.xmp"
        note.write_text('<x tiff:Orientation="8"/>')
        Media.objects.filter(id=self.raw.id).update(companions=[str(note)], orientation=6)
        self.raw.refresh_from_db()
        self.assertEqual(self.open(self.raw, "lightroom")[0].with_suffix(".xmp").read_text(), note.read_text())

    def test_two_with_the_same_name_get_copies_of_their_own(self):
        other = Media.objects.create(trip=self.trip, source=self.raw.source, kind=Media.PHOTO, filename="dsc_0000.nef", path=str(self.raw.path), sha256="other", analyzed=True)
        with mock.patch.object(files, "hash_file", return_value="other"):
            self.open(other, "lightroom")
        first, second = self.open(self.raw, "lightroom")[0], self.open(other, "lightroom")[0]
        self.assertEqual((first.name, second.name), ("DSC_0000.NEF", f"dsc_0000-{other.id}.nef"))

    def test_nothing_opens_when_the_original_changed_or_is_gone(self):
        path = Path(self.raw.path)
        path.write_bytes(path.read_bytes() + b"x")
        with self.assertRaisesRegex(UserError, "isn't the file"):
            self.open(self.raw, "lightroom")
        path.unlink()
        for app in ("photoshop", "files"):
            with self.assertRaises(UserError):
                self.open(self.raw, app)
        self.assertEqual(list(self.folder.iterdir()), [])
        self.raw.state = Media.AWAY
        with self.assertRaisesRegex(UserError, "original is"):
            self.open(self.raw, "files")

    def test_the_finder_shows_the_original_and_copies_nothing(self):
        out, asked, shown = self.open(self.raw, "files")
        self.assertEqual((out, asked, shown), (None, None, (self.raw.path,)))
        self.assertFalse(self.folder.exists())

    def test_the_app_never_closes_a_photoshop_that_someone_edits_in(self):
        from media import adobe
        adobe.home().mkdir(parents=True, exist_ok=True)
        (adobe.home() / "opened").write_text("5")
        self.open(self.raw, "photoshop")
        self.assertFalse((adobe.home() / "opened").exists())

    def test_asking_for_it(self):
        self.sign_in()
        url = f"/api/media/{self.raw.id}/open"
        with mock.patch("media.system.edit"):
            self.assertEqual(self.post(url, {"app": "lightroom"}).json(), {"copy": "DSC_0000.NEF", "folder": "Lisbon/Photos/Edited RAW"})
        self.assertEqual(self.post(url, {"app": "Terminal"}).status_code, 400)
        self.sign_in(self.friend)
        self.assertEqual(self.post(url, {"app": "files"}).status_code, 403)

    def test_finishing_and_undoing_leave_it_alone(self):
        copy = self.open(self.raw, "lightroom")[0]
        copy.write_bytes(b"edited")
        self.vote(["reject", "album", "album"])
        finish.finish(Trip.objects.get(), quiet)
        undo.undo_last(Trip.objects.get())
        self.assertEqual(copy.read_bytes(), b"edited")
