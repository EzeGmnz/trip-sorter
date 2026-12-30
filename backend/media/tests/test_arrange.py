"""Arranging what's in Share: crops, layouts and the order, and that the files come out as the preview shows them."""
import json
import random
from datetime import timedelta
from pathlib import Path
from unittest import mock

import numpy as np
from django.test import SimpleTestCase
from PIL import Image

from media import analysis, arrange, choices, export, files, finish, folders, instagram, looks, making, platforms, undo
from media.auth import UserError
from media.models import Arrangement, Decision, Media, Trip, Vote

from .base import SorterTest, quiet, write_jpeg
from .test_ahead import DrawTest as Drawing
from .test_looks import LooksTest

EXAMPLES = Path(__file__).with_name("crops.json")


def examples():
    """Made once, and kept in a file that `frontend/tests/share.test.ts` is tested with too."""
    rng, crops, places = random.Random(3), [], []
    for _ in range(60):
        size = [rng.choice((6000, 4000, 4032, 3024, 1200, 2000)), rng.choice((4000, 6000, 3024, 4032, 900, 2000))]
        target = rng.choice(([4, 5], [9, 16], [9, 8], [9, 5], [27, 64], [16, 9]))
        subject = rng.choice((None, [round(rng.uniform(0, .7), 3), round(rng.uniform(0, .7), 3), round(rng.uniform(.02, .3), 3), round(rng.uniform(.02, .3), 3)]))
        crop = rng.choice((None, {"x": round(rng.random(), 3), "y": round(rng.random(), 3), "z": round(rng.uniform(1, 5), 2)}))
        box, cut = instagram.crop_place(*size, target, [subject] if subject else [], crop)
        crops.append({"size": size, "target": target, "subject": subject, "crop": crop, "box": [round(v, 3) for v in box], "cut": cut})
    for layout in instagram.LAYOUTS:
        for size, gap in (([1080, 1920], True), ([1440, 2560], False), ([333, 592], True)):
            lines = instagram.usual_lines(layout)
            if gap and size[0] == 333:
                lines = {"bands": moved(lines["bands"]), "cells": [moved(c) for c in lines["cells"]]}
            places.append({"layout": layout, "size": size, "gap": gap, "lines": lines, "frames": instagram.frames(layout, size, lines, gap)})
    return {"space": instagram.SPACE, "crops": crops, "frames": places}


def moved(shares):
    return [round(shares[0] - .05, 4), *shares[1:-1], round(shares[-1] + .05, 4)] if len(shares) > 1 else shares


class PlacesTest(SimpleTestCase):
    def test_the_examples_the_page_is_tested_with(self):
        """After changing how pictures are placed on purpose: write `examples()` to the file again, and make the page follow."""
        self.assertEqual(json.loads(EXAMPLES.read_text()), json.loads(json.dumps(examples())))

    def test_layouts_fill_the_frame_and_nothing_overlaps(self):
        for layout in instagram.LAYOUTS:
            for size in ((1080, 1920), (1439, 2559)):
                for gap in (True, False):
                    seen = np.zeros(size[::-1], int)
                    for left, top, right, bottom in instagram.frames(layout, size, gap=gap):
                        seen[top:bottom, left:right] += 1
                    self.assertEqual((seen.max(), seen.min()), (1, 0 if gap else 1), layout)
                    self.assertTrue(seen[[0, 0, -1, -1], [0, -1, 0, -1]].all(), layout)

    def test_lines_that_make_no_sense(self):
        for sent in ({"bands": [.5], "cells": [[1], [1]]}, {"bands": [.95, .05], "cells": [[1], [1]]}, {"bands": [.5, float("nan")], "cells": [[1], [1]]}, {"bands": [.5, .5], "cells": [[1]]}):
            with self.assertRaises(ValueError):
                instagram.read_lines("rows-1-1", sent)
        self.assertEqual(instagram.read_lines("rows-1-1", {"bands": [1, 3], "cells": [[1], [2]]}), {"bands": [.25, .75], "cells": [[1.0], [1.0]]})

    def test_the_color_around_a_photo(self):
        for color in (None, [], [.5, .3, 20], [.9, .3, 110], [.2, .01, 250], [.6, .2, 145]):
            self.assertRegex(instagram.around(color), "^#[0-9a-f]{6}$")
        self.assertEqual(len(set(instagram.around([.5, .001, 90])[i:i + 2] for i in (1, 3, 5))), 1)


class ArrangeTest(SorterTest):
    def setUp(self):
        super().setUp()
        self.base = files.photo_dir(self.trip)

    def share(self, n, *choices_):
        self.photos(n)
        self.bring_in()
        self.vote(choices_ or ["share"] * n)
        self.all = list(self.trip.media.order_by("taken_at"))
        self.ids = [m.id for m in self.all]

    def names(self, folder):
        return sorted(p.name for p in (self.base / "Share" / folder).iterdir()) if (self.base / "Share" / folder).exists() else []

    def finish(self):
        self.trip = Trip.objects.get(id=self.trip.id)
        result = finish.finish(self.trip, quiet)
        self.assertEqual(result["problems"], [])
        self.assertFalse(arrange.changed(self.trip))
        return result

    def order(self, posts=None, stories=None):
        found = Arrangement.objects.filter(trip=self.trip).first()
        arrange.order(self.trip, found.revision if found else 0, posts=posts, stories=stories)

    def story(self, *photos, layout="", lines=None, gap=True):
        return {"photos": [self.ids[n] for n in photos], "layout": layout, "lines": lines or (instagram.usual_lines(layout) if layout else None), "gap": gap}

    def places(self):
        """What the stories are made of, as (which photos, layout)."""
        return [([self.ids.index(m.id) for m in s.photos], s.layout) for s in arrange.plan(self.trip).stories]


class PlanTest(ArrangeTest):
    def test_without_anything_arranged_its_in_the_order_it_was_taken(self):
        self.share(4, "share", "album", "share", "share")
        self.assertEqual(self.places(), [([0], ""), ([2], ""), ([3], "")])
        self.finish()
        self.assertEqual((self.names("Feed"), self.names("Stories")), (["DSC_0000.jpg", "DSC_0002.jpg", "DSC_0003.jpg"],) * 2)

    def test_photos_that_join_and_leave(self):
        self.share(6, "share", None, "share", "share", None, "share")
        self.order([[self.ids[5], self.ids[0]], [self.ids[3]], [self.ids[2]]], [self.story(5), self.story(0, 2, 3, layout="rows-1-2")])
        self.vote([None, "share", None, "reject", "share"])
        plan = arrange.plan(self.trip)
        self.assertEqual([[self.ids.index(m.id) for m in post] for post in plan.posts], [[5, 0], [1], [2], [4]])
        # The layout goes on with two, and what's saved brings it back as it was.
        self.assertEqual(self.places(), [([5], ""), ([0, 2], "rows-1-1"), ([1], ""), ([4], "")])
        self.vote([None, "album", None, "share", None])
        Vote.objects.filter(media=self.ids[4]).delete()
        self.assertEqual(self.places(), [([5], ""), ([0, 2, 3], "rows-1-2")])

    def test_a_layout_of_six_that_loses_one_at_a_time(self):
        self.share(6)
        self.order(None, [self.story(*range(6), layout="rows-3-3")])
        seen = []
        for n in range(5, -1, -1):
            seen.append([len(photos) for photos, _ in self.places()])
            Vote.objects.filter(media=self.ids[n]).update(choice="reject")
        self.assertEqual(seen, [[6], [4, 1], [4], [3], [2], [1]])
        self.assertEqual(self.places(), [])

    def test_a_crop_follows_the_photo_when_its_turned(self):
        for o in (1, 2, 5, 6, 8):
            for turns in range(4):
                box = [.6, .2, .1, .3]
                m = Media(id=1, orientation=o)
                plan = arrange.Plan([], [], {"feed": {"1": {"x": .65, "y": .35, "z": 2, "o": o}}})
                m.orientation = analysis.turned(o, turns)
                x, y, w, h = analysis.turn_box(analysis.unturn_box(box, o), m.orientation)
                found = plan.crop(m, "feed")
                np.testing.assert_allclose((found["x"], found["y"], found["z"]), (x + w / 2, y + h / 2, 2), atol=1e-4)

    def test_what_cant_be_saved(self):
        self.share(3)
        a, b, c = self.ids
        bad = ([[a, a]], None), ([[a], [a]], None), ([[]], None), ([[a, 999]], None), ([["1"]], None), (None, [self.story(0, 1, layout="rows-1-2")]), (None, [{**self.story(0, 1, 2, layout="rows-1-2"), "layout": "rows-3"}]), \
            (None, [{**self.story(0, 1, layout="rows-1-1"), "lines": {"bands": [.99, .01], "cells": [[1], [1]]}}])
        for posts, stories in bad:
            with self.assertRaises((UserError, ValueError)):
                self.order(posts, stories)
        for crop in ({"x": 2, "y": 0, "z": 1, "o": 1}, {"x": .5, "y": .5, "z": 0, "o": 1}, {"x": .5, "y": .5, "z": 1, "o": 9}, {"x": float("inf"), "y": .5, "z": 1, "o": 1}):
            with self.assertRaises(ValueError):
                arrange.crop(self.trip, a, "feed", crop)
        with self.assertRaises(UserError):
            arrange.crop(self.trip, a, "album", None)
        with mock.patch("media.platforms.MOST_IN_POST", 2), self.assertRaisesMessage(UserError, "up to 2"):
            self.order([[a, b, c]], None)
        self.assertFalse(any(x.posts or x.stories for x in Arrangement.objects.all()))
        self.order([[c], [a, b]], None)
        with self.assertRaisesMessage(UserError, "another device"):
            arrange.order(self.trip, 0, posts=[[a]])

    def test_the_owner_chooses_what_goes_where(self):
        self.share(5, "share", "share", "share", "share", "album")
        a, b, c, d, other = self.ids
        self.order([[a, b], [c], [d]], [self.story(0, 1, 2, layout="rows-1-1-1"), self.story(3)])
        arrange.pick(self.trip, "feed", 1, [d, b])
        arrange.pick(self.trip, "story", 2, [c, a])
        plan = arrange.plan(self.trip)
        self.assertEqual([[m.id for m in post] for post in plan.posts], [[b], [d]])
        # Two are left of a story of three, so it has a layout for two.
        self.assertEqual([([m.id for m in s.photos], sum(instagram.counts(s.layout))) for s in plan.stories], [([a, c], 2)])
        told = arrange.as_json(self.trip)
        self.assertEqual((told["shared"], told["chosen"], sorted(told["about"])), ([a, b, c, d], {"feed": True, "story": True}, [a, b, c, d]))
        # What becomes Share later waits to be picked, and what isn't Share anymore is out.
        self.vote(["share", "album", "share", "share", "share"])
        self.assertEqual([[m.id for m in post] for post in arrange.plan(self.trip).posts], [[d]])
        self.assertIn(other, arrange.as_json(self.trip)["shared"])
        # All of it again, and what belonged together still does.
        self.vote(["share"] * 5)
        arrange.pick(self.trip, "feed", 3, None)
        self.assertEqual([[m.id for m in post] for post in arrange.plan(self.trip).posts], [[a, b], [c], [d], [other]])
        self.assertEqual(arrange.as_json(self.trip)["chosen"], {"feed": False, "story": True})
        for ids, seen, problem in (([a, a], 4, "twice"), ([999999], 4, "aren't in this trip"), ([a], 0, "another device")):
            with self.assertRaisesMessage(UserError, problem):
                arrange.pick(self.trip, "feed", seen, ids)
        with self.assertRaisesMessage(UserError, "Unknown place"):
            arrange.pick(self.trip, "album", 4, [a])

    def test_videos_are_reels_and_stories_and_stay_out_of_layouts_and_posts(self):
        self.share(3)
        a, b, c = self.ids
        Media.objects.filter(id=b).update(kind=Media.VIDEO, width=1920, height=1080)
        plan = arrange.plan(self.trip)
        self.assertEqual(([[m.id for m in p] for p in plan.posts], [[m.id for m in s.photos] for s in plan.stories]), ([[a], [b], [c]],) * 2)
        self.assertEqual({making.share_frames(plan)[b][what][0] for what in ("feed_file", "story_file")}, {instagram.STORY})
        with self.assertRaisesMessage(UserError, "Videos can't"):
            self.order(None, [self.story(0, 1, layout="rows-1-1")])
        with self.assertRaisesMessage(UserError, "as a reel"):
            self.order([[a, b], [c]], None)
        # Something else could have saved one.
        self.order([[a], [b], [c]], None)
        Arrangement.objects.update(posts=[[c, b, a]])
        self.assertEqual([[m.id for m in p] for p in arrange.plan(self.trip).posts], [[c, a], [b]])
        arrange.crop(self.trip, b, "feed", {"x": .2, "y": .5, "z": 1.5, "o": 1})
        self.assertIn(str(b), arrange.plan(self.trip).says()["crops"]["feed"])

    def test_picking_another_frame_goes_back_to_automatic(self):
        self.share(2)
        a, b = self.all
        for m in (a, b):
            for where in arrange.WHERE:
                arrange.crop(self.trip, m.id, where, {"x": .3, "y": .6, "z": 2, "o": m.orientation})
        self.sign_in()

        def pick(m, seconds):
            Media.objects.filter(id=m.id).update(frame=seconds)
        with mock.patch("media.views.live_photo", side_effect=lambda i: Media.objects.get(id=i)), mock.patch("media.analysis.pick_frame", side_effect=pick):
            # The same one again changes nothing.
            self.assertEqual(self.post(f"/api/media/{a.id}/frame", {"seconds": None}).status_code, 200)
            self.assertTrue(arrange.plan(self.trip).crop(a, "feed"))
            self.assertEqual(self.post(f"/api/media/{a.id}/frame", {"seconds": .5}).status_code, 200)
        plan = arrange.plan(self.trip)
        self.assertEqual([[bool(plan.crop(m, where)) for where in arrange.WHERE] for m in (a, b)], [[False, False], [True, True]])


class MadeTest(ArrangeTest):
    """The files against what the preview shows, worked out here from the photo by hand."""

    def setUp(self):
        super().setUp()
        # Smooth, so a difference is one of place and not of how edges are drawn.
        p = mock.patch("media.tests.base.picture", lambda seed=0: Image.fromarray(np.random.default_rng(seed).integers(20, 235, (6, 9, 3), dtype=np.uint8)).resize((900, 600), Image.Resampling.BICUBIC))
        p.start()
        self.addCleanup(p.stop)

    def pixels(self, path):
        with Image.open(self.base / "Share" / path) as im:
            return np.asarray(im.convert("RGB"), np.float32)

    def shown(self, m, size, box, exact=False):
        """A part of the upright photo at this size, or its own when that's less, the way a browser would draw it."""
        im = making.upright(Media.objects.get(id=m.id))
        (w, h), (x, y, z), ratio = im.size, box, size[0] / size[1]
        cw, ch = (w, w / ratio) if w / h < ratio else (h * ratio, h)
        cw, ch = cw / z, ch / z
        left, top = min(max(x * w - cw / 2, 0), w - cw), min(max(y * h - ch / 2, 0), h - ch)
        size = size if exact else platforms.fit(size, cw, ch)
        return np.asarray(im.resize(size, Image.Resampling.BICUBIC, box=(left, top, left + cw, top + ch)), np.float32)

    def close(self, a, b):
        self.assertEqual(a.shape, b.shape)
        self.assertLess(np.abs(a - b).mean(), 1)

    def test_a_crop_thats_a_little_off_is_noticed(self):
        self.share(1)
        a = self.shown(self.all[0], instagram.FEED, (.5, .5, 2))
        self.assertGreater(np.abs(a - self.shown(self.all[0], instagram.FEED, (.51, .5, 2))).mean(), 1)

    def test_crops_turned_photos_and_the_whole_one(self):
        self.share(3)
        a, b, c = self.all
        arrange.crop(self.trip, a.id, "feed", {"x": .3, "y": .6, "z": 2, "o": a.orientation})
        arrange.crop(self.trip, a.id, "story", {"x": .7, "y": .4, "z": 1.3, "o": a.orientation})
        arrange.crop(self.trip, b.id, "feed", {"x": .25, "y": .4, "z": 1.5, "o": b.orientation})
        analysis.rotate([Media.objects.get(id=b.id)], 1)
        Media.objects.filter(id=c.id).update(color=[.5, .2, 30])
        arrange.crop(self.trip, c.id, "story", {"whole": True})
        self.finish()
        self.close(self.pixels("Feed/DSC_0000.jpg"), self.shown(a, instagram.FEED, (.3, .6, 2)))
        self.close(self.pixels("Stories/DSC_0000.jpg"), self.shown(a, instagram.STORY, (.7, .4, 1.3)))
        self.close(self.pixels("Feed/DSC_0001.jpg"), self.shown(b, instagram.FEED, (.6, .25, 1.5)))
        whole = self.pixels("Stories/DSC_0002.jpg")
        # As large as the photo is, and not larger.
        self.assertEqual(whole.shape, (1600, 900, 3))
        want = tuple(bytes.fromhex(instagram.around([.5, .2, 30])[1:]))
        np.testing.assert_allclose(whole[20, 20], want, atol=3)
        left, top, right, bottom = instagram.whole_box(900, 600, (900, 1600))
        self.close(whole[top:bottom, left:right], np.asarray(making.upright(c).resize((right - left, bottom - top), Image.Resampling.BICUBIC), np.float32))

    def test_a_mirrored_photo_and_another_frame(self):
        self.photos(1, self.root / "phone", lambda path, i, when: write_jpeg(path, i, when=when, orientation=5))
        self.bring_in(location=self.root / "phone")
        self.vote(["share"])
        m = self.trip.media.get()
        self.assertEqual(m.orientation, 5)
        arrange.crop(self.trip, m.id, "feed", {"x": .3, "y": .7, "z": 1.8, "o": 5})
        self.finish()
        self.close(self.pixels("Feed/DSC_0000.jpg"), self.shown(m, instagram.FEED, (.3, .7, 1.8)))
        # A frame of its clip has another size. The crop is a share, so it's the same spot.
        frame = files.unrotated(making.upright(m).resize((400, 600), Image.Resampling.BICUBIC), 5)
        frame.save(self.root / "frame.png")
        clip = Media.objects.create(trip=self.trip, source=m.source, kind=Media.VIDEO, filename="a.mov", path=m.path, sha256="c" * 64, still=m, analyzed=True)
        Media.objects.filter(id=m.id).update(frame=.5, width=frame.width, height=frame.height)
        self.assertTrue(clip.still_id)
        with mock.patch("media.analysis.frame_path", return_value=self.root / "frame.png"):
            self.finish()
            made = self.pixels("Feed/DSC_0000.jpg")
            self.close(made, self.shown(m, made.shape[1::-1], (.3, .7, 1.8), exact=True))

    def test_every_layout_comes_out_as_its_drawn(self):
        self.share(6)
        lines = {"bands": [.3, .7], "cells": [[1.0], [.6, .4]]}
        for layout, where, gap in [*((k, None, True) for k in instagram.LAYOUTS), ("rows-1-2", lines, False)]:
            with self.subTest(layout, gap=gap):
                n = sum(instagram.counts(layout))
                used = list(range(n))[::-1]
                self.order(None, [self.story(*used, layout=layout, lines=where, gap=gap)])
                arrange.crop(self.trip, self.ids[used[0]], "story", {"x": .4, "y": .5, "z": 1.4, "o": self.all[0].orientation})
                self.finish()
                made = self.pixels(f"Stories/01 DSC_{used[0]:04} +{n - 1}.jpg")
                rest = np.ones(made.shape[:2], bool)
                for k, (i, (left, top, right, bottom)) in enumerate(zip(used, instagram.frames(layout, instagram.STORY, where, gap))):
                    self.close(made[top:bottom, left:right], self.shown(self.all[i], (right - left, bottom - top), (.4, .5, 1.4) if not k else (.5, .5, 1), exact=True))
                    rest[top:bottom, left:right] = False
                self.assertEqual(rest.any(), gap)
                if gap:
                    self.assertGreater(made[rest].mean(), 235)
                arrange.crop(self.trip, self.ids[used[0]], "story", None)

    def test_the_order_by_name(self):
        self.share(4)
        a, b, c, d = self.ids
        self.order([[d], [c, a], [b]], [self.story(1), self.story(3, 0, layout="rows-1-1"), self.story(2)])
        self.finish()
        self.assertEqual(self.names("Feed"), ["01 DSC_0003.jpg", "02-1 DSC_0002.jpg", "02-2 DSC_0000.jpg", "03 DSC_0001.jpg"])
        self.assertEqual(self.names("Stories"), ["01 DSC_0001.jpg", "02 DSC_0003 +1.jpg", "03 DSC_0002.jpg"])
        listed = {p["file"]: Path(p["story_file"]).name for p in json.loads((self.base / "Review/To edit.json").read_text())["photos"]}
        self.assertEqual((listed["DSC_0000.NEF"], listed["DSC_0003.NEF"]), ("02 DSC_0003 +1.jpg",) * 2)
        # The order of one of them leaves the other as it is.
        arrange.order(self.trip, Arrangement.objects.get().revision, posts=[[a], [b], [c], [d]])
        self.finish()
        self.assertEqual((self.names("Feed")[0], self.names("Stories")[1]), ("DSC_0000.jpg", "02 DSC_0003 +1.jpg"))
        # Names that aren't in the order they were taken stay as they are until someone puts them in order.
        Media.objects.filter(id=a).update(taken_at=Media.objects.get(id=d).taken_at + timedelta(hours=1))
        self.order(None, None)
        self.finish()
        self.assertEqual(self.names("Feed"), [f"DSC_000{n}.jpg" for n in range(4)])
        self.order([[b], [c], [d], [a]], None)
        self.finish()
        self.assertEqual(self.names("Feed")[-1], "04 DSC_0000.jpg")
        # Back to how they were taken.
        self.order(None, None)
        self.assertTrue(arrange.changed(self.trip))
        self.finish()
        self.assertEqual(self.names("Feed"), [f"DSC_000{n}.jpg" for n in range(4)])

    def test_a_face_that_doesnt_fit_is_said_for_the_crop_thats_used(self):
        self.share(3)
        Media.objects.update(faces=[[.02, .3, .1, .1], [.88, .3, .1, .1]])
        self.order(None, [self.story(0, 1, layout="rows-1-1"), self.story(2)])
        self.assertEqual(self.finish()["check_crop"], 3)
        # Of a landscape something is nearly always cut off, so only faces are said.
        found = Media.objects.get(id=self.ids[0]).faces
        Media.objects.update(faces=[], focus=[.02, .3, .96, .1])
        self.assertEqual(self.finish()["check_crop"], 0)
        Media.objects.update(faces=found, focus=[])
        for i in self.ids:
            for where in arrange.WHERE:
                arrange.crop(self.trip, i, where, {"whole": True})
        self.assertEqual(self.finish()["check_crop"], 0)
        arrange.crop(self.trip, self.ids[0], "story", None)
        notes = {}
        for _ in range(2):
            # Also when nothing is made again.
            self.assertEqual(self.finish()["check_crop"], 1)
            notes = {p["file"]: p["note"] for p in json.loads((self.base / "Review/To edit.json").read_text())["photos"]}
            self.assertEqual(notes, {"DSC_0000.NEF": "check story crop", "DSC_0001.NEF": "", "DSC_0002.NEF": ""})


class AgainTest(ArrangeTest):
    """Finishing again, undoing, and files that were edited."""

    def made(self):
        return {str(p.relative_to(self.base)): (p.stat().st_ino, files.hash_file(p)) for p in (self.base / "Share").rglob("*.jpg")}

    def drawn(self):
        with mock.patch("media.making.upright", side_effect=making.upright) as opened:
            self.finish()
        return sorted(self.ids.index(c.args[0].id) for c in opened.call_args_list)

    def test_only_what_changed_is_made_again(self):
        self.share(5)
        self.order(None, [self.story(0), self.story(1, 2, 3, layout="rows-1-2"), self.story(4)])
        self.assertEqual(self.drawn(), [0, 1, 2, 3, 4])
        before = self.made()
        self.assertEqual(self.drawn(), [])
        self.assertEqual(self.made(), before)
        # Another order only gives names.
        self.order(None, [self.story(4), self.story(1, 2, 3, layout="rows-1-2"), self.story(0)])
        self.assertTrue(arrange.changed(self.trip))
        self.assertEqual(self.drawn(), [])
        self.assertEqual(sorted(self.made().values()), sorted(before.values()))
        self.assertEqual(self.names("Stories"), ["01 DSC_0004.jpg", "02 DSC_0001 +2.jpg", "03 DSC_0000.jpg"])
        # A crop in the layout only draws what's in it.
        arrange.crop(self.trip, self.ids[2], "story", {"x": .3, "y": .5, "z": 2, "o": self.all[2].orientation})
        self.assertEqual(self.drawn(), [1, 2, 3])
        arrange.crop(self.trip, self.ids[0], "feed", {"whole": True})
        self.assertEqual(self.drawn(), [0])
        # Turning one that's in it too.
        analysis.rotate([Media.objects.get(id=self.ids[3])], 1)
        self.assertEqual(self.drawn(), [1, 2, 3])
        arrange.order(self.trip, Arrangement.objects.get().revision, stories=[self.story(4), self.story(3, 2, 1, layout="rows-1-2"), self.story(0)])
        self.assertEqual(self.drawn(), [1, 2, 3])

    def test_only_what_was_chosen_is_made(self):
        self.share(4)
        self.finish()
        self.assertEqual((len(self.names("Feed")), len(self.names("Stories"))), (4, 4))
        was = {p.name: p.stat().st_mtime_ns for p in (self.base / "Share/Feed").iterdir()}
        edited = self.base / "Share/Feed" / self.names("Feed")[3]
        write_jpeg(edited, 77)
        kept = edited.read_bytes()
        arrange.pick(self.trip, "feed", 0, self.ids[1:2])
        arrange.pick(self.trip, "story", 1, self.ids[:1])
        self.assertTrue(arrange.changed(self.trip))
        self.assertEqual({k: finish.for_instagram(self.trip)[k] for k in ("counts", "photos", "changed")}, {"counts": {"feed": 1, "reels": 0, "stories": 1}, "photos": 2, "changed": 4})
        self.finish()
        # All four stay in Album. What was edited stays where it is.
        self.assertEqual(len(list((self.base / "Album").glob("*.jpg"))), 4)
        self.assertEqual((self.names("Feed"), self.names("Stories")), ([f"{Path(self.all[1].filename).stem}.jpg", edited.name], [f"{Path(self.all[0].filename).stem}.jpg"]))
        self.assertEqual(edited.read_bytes(), kept)
        self.assertEqual((self.base / "Share/Feed" / self.names("Feed")[0]).stat().st_mtime_ns, was[self.names("Feed")[0]])
        self.assertEqual(finish.for_instagram(self.trip)["changed"], 0)
        arrange.pick(self.trip, "feed", 2, None)
        arrange.pick(self.trip, "story", 3, None)
        self.finish()
        self.assertEqual((len(self.names("Feed")), len(self.names("Stories"))), (4, 4))
        self.assertEqual(edited.read_bytes(), kept)
        undo.undo_last(self.trip)

    def test_nothing_at_all_for_the_feed(self):
        self.share(2)
        arrange.pick(self.trip, "feed", 0, [])
        self.finish()
        self.assertEqual((self.names("Feed"), len(self.names("Stories"))), ([], 2))

    def test_taking_one_of_them_back_to_no(self):
        self.share(4)
        self.order(None, [self.story(0, 1, 2, layout="columns-1-1-1"), self.story(3)])
        self.finish()
        Vote.objects.filter(media=self.ids[1]).update(choice="reject")
        self.assertTrue(arrange.changed(self.trip))
        self.finish()
        self.assertEqual((self.names("Stories"), self.names("Feed")), (["01 DSC_0000 +1.jpg", "02 DSC_0003.jpg"], ["DSC_0000.jpg", "DSC_0002.jpg", "DSC_0003.jpg"]))
        self.assertEqual([p.name for p in (self.base / "Rejects").iterdir()], ["DSC_0001.NEF"])
        self.assertEqual(undo.undo_last(self.trip), {"kept_edited": []})
        self.assertEqual((self.names("Stories"), self.names("Feed")), ([], []))
        self.assertTrue(all(Path(m.path).exists() for m in Media.objects.all()))

    def test_edited_files_move_along_and_are_never_replaced(self):
        self.share(5)
        a, b, c, d, e = self.ids
        self.finish()
        (self.base / "Share/Feed/DSC_0001.jpg").write_bytes(b"edited")
        # In a new order, its edited version has the new number and isn't made next to it.
        self.order([[b], [a], [c], [d], [e]], [self.story(4), self.story(0, 1, layout="rows-1-1"), self.story(2, 3, layout="rows-1-1")])
        self.finish()
        self.assertEqual((self.base / "Share/Feed/01 DSC_0001.jpg").read_bytes(), b"edited")
        self.assertEqual(len(self.names("Feed")), 5)
        (self.base / "Share/Stories/02 DSC_0000 +1.jpg").write_bytes(b"together")
        # The same photos in another layout and place are still that story.
        self.order([[a], [b], [c], [d], [e]], [self.story(1, 0, layout="columns-1-1"), self.story(4), self.story(2, 3, layout="rows-1-1")])
        self.finish()
        self.assertEqual((self.base / "Share/Stories/01 DSC_0001 +1.jpg").read_bytes(), b"together")
        self.assertEqual((self.base / "Share/Feed/DSC_0001.jpg").read_bytes(), b"edited")
        self.assertEqual((len(self.names("Feed")), len(self.names("Stories"))), (5, 3))
        # With other photos it's another story, which never passes for the edited one.
        self.order(None, [self.story(1, 2, layout="columns-1-1"), self.story(0), self.story(3), self.story(4)])
        self.finish()
        self.assertEqual((self.base / "Share/Stories/01 DSC_0001 +1.jpg").read_bytes(), b"together")
        self.assertIn("01 DSC_0001 +1-2.jpg", self.names("Stories"))
        self.finish()
        self.assertEqual(len(self.names("Stories")), 5)
        self.assertEqual(undo.undo_last(self.trip)["kept_edited"], [])
        self.assertEqual((self.names("Feed"), self.names("Stories")), (["DSC_0001.jpg"], ["01 DSC_0001 +1.jpg"]))

    def test_one_thats_edited_while_the_folders_are_made_follows_its_post(self):
        self.share(3)
        a, b, c = self.ids
        self.order([[a], [c], [b]], None)
        self.finish()
        real = undo.undo_last

        def saved_meanwhile(trip, aside, work):
            out = real(trip, aside, work)
            # An editor that had the first one open saves it where it is now.
            next(Path(f["path"]) for f in aside.values() if f.get("share") == f"feed:{a}").write_bytes(b"edited")
            return out
        self.order([[b], [a], [c]], None)
        with mock.patch("media.undo.undo_last", saved_meanwhile):
            self.finish()
        self.assertEqual((self.base / "Share/Feed/02 DSC_0000.jpg").read_bytes(), b"edited")
        self.order([[b], [c], [a]], None)
        self.finish()
        self.assertEqual((self.base / "Share/Feed/03 DSC_0000.jpg").read_bytes(), b"edited")
        self.assertEqual(len(self.names("Feed")), 3)

    def test_a_file_that_another_trip_uses_keeps_its_name(self):
        self.share(3)
        a, b, c = self.ids
        self.finish()
        used, claimed = self.base / "Share/Feed/DSC_0001.jpg", self.base / "Share/Feed/03 DSC_0002.jpg"
        used.write_bytes(b"edited")
        (self.base / "Share/Feed/DSC_0002.jpg").write_bytes(b"edited too")
        other = Trip.objects.create(name="Other")
        source = other.sources.create(label="Folder", location=str(used.parent))
        # One is read where it is, and the other had the name that the third photo gets, but is gone for now.
        for i, path in enumerate((used, claimed)):
            Media.objects.create(trip=other, source=source, path=str(path), filename=path.name, sha256=f"{i}" * 64, size=6, kind=Media.PHOTO, managed=False)
        self.order([[b], [a], [c]], None)
        found = finish.finish(self.trip, quiet)
        self.assertEqual((used.read_bytes(), claimed.exists()), (b"edited", False))
        self.assertEqual(self.names("Feed"), ["02 DSC_0000.jpg", "03 DSC_0002-2.jpg", "DSC_0001.jpg"])
        self.assertEqual((self.base / "Share/Feed/03 DSC_0002-2.jpg").read_bytes(), b"edited too")
        self.assertEqual([(p["file"], p["problem"][:20]) for p in found["problems"]], [("DSC_0001.jpg", "Other uses this file")])

    def test_folders_from_before_there_was_anything_to_arrange(self):
        self.share(3)
        self.finish()
        action = folders.finishes(self.trip).first()
        del action.details["share"]
        for c in action.details["created"]:
            c.pop("share", None)
        action.save()
        self.assertFalse(arrange.changed(self.trip))
        edited = self.base / "Share/Stories/DSC_0002.jpg"
        edited.write_bytes(b"edited")
        self.order(None, [self.story(2), self.story(1), self.story(0)])
        self.assertTrue(arrange.changed(self.trip))
        # Only the edited one, before it turns out there's an edited version.
        self.assertEqual(self.drawn(), [2])
        self.assertEqual((self.base / "Share/Stories/01 DSC_0002.jpg").read_bytes(), b"edited")
        self.assertEqual(len(self.names("Stories")), 3)

    def test_a_photo_that_cant_be_drawn_leaves_the_rest(self):
        self.share(4)
        self.order(None, [self.story(0, 1, layout="rows-1-1"), self.story(2), self.story(3)])
        Path(self.all[1].path).write_bytes(b"damaged since")
        result = finish.finish(self.trip, quiet)
        self.assertEqual([p["file"] for p in result["problems"]], ["DSC_0001.NEF", "Story 01 DSC_0000 +1"])
        self.assertEqual(self.names("Stories"), ["02 DSC_0002.jpg", "03 DSC_0003.jpg"])


class StoppedTest(Drawing):
    """Everything the tests of drawing check, for a trip with a layout and another order."""

    def trip_of(self, choices_):
        super().trip_of(choices_)
        shared = [m.id for m, c in zip(self.trip.media.order_by("taken_at"), choices_) if c == "share"]
        if len(shared) > 1:
            arrange.order(self.trip, 0, posts=[shared[::-1]], stories=[{"photos": shared[:2], "layout": "rows-1-1", "lines": instagram.usual_lines("rows-1-1"), "gap": True}, *({"photos": [i]} | {"layout": ""} for i in shared[:1:-1])])

    def test_one_that_fails_leaves_the_others_as_they_are(self):
        self.skipTest("Counts stories with one photo each")

    def test_stopping_while_files_move_to_their_new_number(self):
        self.trip_of(["share", "share", "share"])
        self.finish()
        ids = [m.id for m in self.trip.media.order_by("taken_at")]
        (self.base / "Share/Feed" / self.names("Share/Feed")[0]).write_bytes(b"edited")
        arrange.order(self.trip, Arrangement.objects.get().revision, posts=[[i] for i in ids[1:] + ids[:1]])
        step = 1
        while self.stop_at(step):
            left = [p for p in (self.base / "Share/Feed").iterdir() if p.read_bytes() == b"edited"]
            self.assertEqual(len(left), 1, step)
            step += 1
        self.finish()
        self.assertEqual(len(self.names("Share/Feed")), 3)
        self.assertEqual(sum(p.read_bytes() == b"edited" for p in (self.base / "Share/Feed").iterdir()), 1)


class LookTest(LooksTest):
    def test_a_layout_has_the_looks_of_its_photos(self):
        self.photos(2)
        self.bring_in()
        self.vote(["share"] * 2)
        a, b = self.trip.media.order_by("taken_at")
        looks.choose(self.trip, looks.add(self.cube()), 100, [a.id])
        arrange.order(self.trip, 0, stories=[{"photos": [a.id, b.id], "layout": "rows-1-1", "lines": instagram.usual_lines("rows-1-1"), "gap": False}])
        finish.finish(self.trip, quiet)
        [made] = (files.photo_dir(self.trip) / "Share/Stories").iterdir()
        with Image.open(made) as im:
            got = np.asarray(im.convert("RGB"), np.float32)
        for m, (left, top, right, bottom) in zip((a, b), instagram.frames("rows-1-1", instagram.STORY, gap=False)):
            m = Media.objects.select_related("trip", "lut").get(id=m.id)
            want = looks.on_photo(making.upright(m), m)
            want = np.asarray(export.resized(want, instagram.crop_box(*want.size, (right - left, bottom - top), [])[0], (right - left, bottom - top)), np.float32)
            self.assertLess(np.abs(got[top:bottom, left:right] - want).mean(), 3)


class ApiTest(ArrangeTest):
    def url(self):
        return f"/api/trips/{self.trip.id}/share"

    def test_the_owner_arranges(self):
        self.share(3)
        self.sign_in()
        got = self.client.get(self.url()).json()
        self.assertEqual((got["posts"], [s["photos"] for s in got["stories"]], got["revision"]), ([[i] for i in self.ids], [[i] for i in self.ids], 0))
        got = self.post(self.url(), {"action": "crop", "id": self.ids[0], "where": "feed", "crop": {"x": .2, "y": .4, "z": 2, "o": 1}}).json()
        self.assertEqual(got["crops"], {"feed": {str(self.ids[0]): {"x": .2, "y": .4, "z": 2}}, "story": {}})
        got = self.post(self.url(), {"action": "order", "posts": None, "stories": [self.story(2, 1, layout="columns-1-1"), self.story(0)], "seen": got["revision"]}).json()
        self.assertEqual([s["layout"] for s in got["stories"]], ["columns-1-1", ""])
        self.assertEqual(self.post(self.url(), {"action": "order", "posts": None, "stories": None, "seen": 0}).status_code, 400)
        self.assertEqual(self.post(self.url(), {"action": "pick", "where": "feed", "ids": self.ids[:1], "seen": got["revision"]}).json()["posts"], [[self.ids[0]]])
        self.assertEqual(self.post(self.url(), {"action": "pick", "where": "feed", "ids": None, "seen": got["revision"] + 1}).json()["chosen"], {"feed": False, "story": False})
        self.assertEqual(self.post(self.url(), {"action": "crop", "id": self.ids[0], "where": "feed", "crop": {"x": "a"}}).status_code, 400)
        self.finish()
        self.assertFalse(self.client.get(f"/api/trips/{self.trip.id}").json()["share_changed"])
        self.post(self.url(), {"action": "crop", "id": self.ids[0], "where": "feed", "crop": None})
        self.assertTrue(self.client.get(f"/api/trips/{self.trip.id}").json()["share_changed"])

    def test_others_look_only_when_they_may_know_the_choices(self):
        self.share(3, "share", "share", "album")
        self.sign_in(self.friend)
        self.assertEqual(self.client.get(self.url()).json(), {"wait": True})
        self.vote(["reject", "album"], self.friend)
        # Not even that something they didn't choose for is in it or not.
        self.assertEqual(self.client.get(self.url()).json(), {"wait": True})
        self.vote(["reject", "album", "maybe"], self.friend)
        self.assertEqual(len(self.client.get(self.url()).json()["posts"]), 2)
        self.assertFalse(self.client.get(f"/api/trips/{self.trip.id}").json()["share_changed"])
        r = self.post(self.url(), {"action": "crop", "id": self.ids[0], "where": "feed", "crop": None})
        self.assertIn(b"Only the trip owner", r.content)
        self.assertFalse(Arrangement.objects.exists())

    def test_a_split_deck_shares_its_decisions(self):
        self.share(2, "share", "album")
        choices.switch(self.trip, Trip.SPLIT)
        self.assertEqual(Decision.objects.count(), 2)
        self.sign_in(self.friend)
        self.assertEqual(self.client.get(self.url()).json()["posts"], [[self.ids[0]]])


del Drawing, LooksTest
