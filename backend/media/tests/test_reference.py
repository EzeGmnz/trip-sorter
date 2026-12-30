"""Pictures that a feed or its stories are matched to: keeping them, showing them on photos, and what finishing makes of it."""
import errno
import io
import json
import os
import shutil
import time
from pathlib import Path
from unittest import mock

import numpy as np
from django.conf import settings
from PIL import Image

from media import adobe, analysis, arrange, files, finish, looks, making, reference, undo
from media.auth import UserError
from media.models import Arrangement, Lut, Media, Trip, Vote

from .base import exif_for, quiet
from .test_arrange import ArrangeTest
from .test_match import WANTED, scene


def sent(im, kind="JPEG", **more):
    out = io.BytesIO()
    im.save(out, kind, **more)
    return out.getvalue()


def levels(path):
    with Image.open(path) as im:
        return np.asarray(im.convert("RGB"), np.float32)


class ReferenceTest(ArrangeTest):
    def setUp(self):
        super().setUp()
        reference.measured.cache_clear()
        reference.KNOWN.clear()
        self.ref = reference.from_file(sent(WANTED["warm"]))

    def seen(self):
        found = Arrangement.objects.filter(trip=self.trip).first()
        return found.revision if found else 0

    def match(self, where="feed", ref=None, strength=100, glow=0, grain=0):
        reference.save(self.trip, where, self.seen(), {"ref": ref or self.ref, "strength": strength, "glow": glow, "grain": grain})

    def leave(self, n, out=True, where="feed"):
        reference.leave_out(self.trip, where, self.seen(), self.ids[n], out)

    def files_in(self, folder):
        return {p.name: p.read_bytes() for p in sorted((self.base / folder).rglob("*")) if p.is_file()}

    def changed_since(self, before, folder):
        now = self.files_in(folder)
        self.assertEqual(before.keys(), now.keys())
        return [n for n, name in enumerate(sorted(now)) if before[name] != now[name]]


class KeepTest(ReferenceTest):
    def test_its_a_small_upright_copy_without_details(self):
        im = WANTED["warm"].resize((3000, 2000))
        exif = exif_for(orientation=6, gps=True)
        ref = reference.from_file(sent(im, exif=exif))
        with Image.open(reference.path(ref)) as kept:
            self.assertEqual(kept.size, (1365, 2048))
            self.assertEqual(len(kept.getexif()), 0)
        self.assertEqual(list(reference.folder().glob(".*")), [])
        # The same one is there once.
        self.assertEqual(reference.from_file(sent(im, exif=exif)), ref)
        self.assertEqual(len(list(reference.folder().iterdir())), 2)

    def test_what_cant_be_a_reference(self):
        whole = sent(scene())
        for data in (b"", b"not a picture", whole[:len(whole) // 2], sent(Image.new("RGB", (20, 20))), b"x" * (reference.MOST_BYTES + 1)):
            with self.assertRaises(UserError):
                reference.from_file(data)
        self.assertEqual([p.stem for p in reference.folder().iterdir()], [self.ref])
        for name in ("../../secret", "a" * 24 + "/..", "", None, "A" * 24):
            with self.assertRaises(UserError):
                reference.path(name)

    def test_a_full_disk_keeps_nothing_half(self):
        def full(*args, **more):
            raise OSError(errno.ENOSPC, "No space left on device")
        self.sign_in()
        for what in ("media.reference.files.save_stream", "pathlib.Path.write_bytes"):
            with mock.patch(what, full):
                r = self.client.put("/api/references/new", sent(WANTED["cold"]), content_type="application/octet-stream")
            self.assertEqual((r.status_code, "disk may be full" in r.json()["error"]), (400, True))
        self.assertEqual([p.stem for p in reference.folder().iterdir()], [self.ref])

    def test_a_photo_is_kept_the_way_it_looks_now(self):
        self.share(2)
        plain = reference.from_photo(self.all[0])
        looks.adjust(self.trip, {"brightness": 60, "contrast": 0, "curve": ""}, self.ids[:1])
        m = Media.objects.get(id=self.ids[0])
        bright = reference.from_photo(m)
        self.assertGreater(levels(reference.path(bright)).mean(), levels(reference.path(plain)).mean() + 20)
        looks.cut(self.trip, {"angle": 0, "box": [0, 0, .5, 1]}, m.id)
        with Image.open(reference.path(reference.from_photo(Media.objects.get(id=m.id)))) as im:
            self.assertEqual(im.size, (450, 600))
        # Whatever happens to it later.
        self.match(ref=bright)
        m.delete()
        self.assertFalse(reference.of_trip(self.trip)["feed"]["gone"])

    def test_old_ones_go_only_when_nothing_uses_them(self):
        self.share(1)
        other = reference.from_file(sent(WANTED["cold"]))
        self.match()
        for ref in (self.ref, other):
            os.utime(reference.path(ref), (time.time() - reference.KEPT - 10,) * 2)
        new = reference.from_file(sent(WANTED["dark"]))
        self.assertEqual({p.stem for p in reference.folder().iterdir()}, {self.ref, new})
        self.assertEqual([r["ref"] for r in reference.offered()], [new, self.ref])


class ShowTest(ReferenceTest):
    def picture(self, m, **more):
        return self.client.get(f"/files/{m.id}/match-{self.ref}", {"strength": 100, "glow": 0, "grain": 0, **more})

    def test_what_the_page_asks(self):
        self.share(2)
        self.sign_in()
        t = f"/api/trips/{self.trip.id}/share"
        r = self.client.put("/api/references/new", sent(WANTED["cold"]), content_type="application/octet-stream").json()
        self.assertEqual({"ref", "glow", "grain", "gone", "made"}, set(r))
        answer = self.post(t, {"action": "match", "where": "feed", "seen": 0, "match": {"ref": r["ref"], "strength": 80, "glow": 10, "grain": 5}}).json()
        self.assertEqual(answer["match"]["story"], None)
        self.assertEqual({k: answer["match"]["feed"][k] for k in ("ref", "strength", "glow", "grain", "out", "gone")}, {"ref": r["ref"], "strength": 80, "glow": 10, "grain": 5, "out": [], "gone": False})
        answer = self.post(t, {"action": "leave", "where": "feed", "seen": 1, "id": self.ids[0], "out": True}).json()
        self.assertEqual(answer["match"]["feed"]["out"], self.ids[:1])
        # Another picture leaves that one as it is too.
        answer = self.post(t, {"action": "match", "where": "feed", "seen": 2, "match": {"ref": self.ref, "strength": 80, "glow": 10, "grain": 5}}).json()
        self.assertEqual(answer["match"]["feed"]["out"], self.ids[:1])
        self.assertIsNone(self.post(t, {"action": "match", "where": "feed", "seen": 3, "match": None}).json()["match"]["feed"])
        for bad in ({"ref": self.ref}, {"ref": self.ref, "strength": 101, "glow": 0, "grain": 0}, {"ref": self.ref, "strength": True, "glow": 0, "grain": 0}, {"ref": "0" * 24, "strength": 1, "glow": 0, "grain": 0}, []):
            self.assertEqual(self.post(t, {"action": "match", "where": "feed", "seen": 4, "match": bad}).status_code, 400)

    def test_two_devices(self):
        self.share(2)
        self.match()
        seen = self.seen()
        self.leave(0)
        with self.assertRaisesMessage(UserError, "another device"):
            reference.save(self.trip, "feed", seen, None)
        with self.assertRaisesMessage(UserError, "another device"):
            reference.leave_out(self.trip, "feed", seen, self.ids[1], True)
        self.assertEqual(reference.of_trip(self.trip)["feed"]["out"], self.ids[:1])

    def test_only_the_owner_sees_it(self):
        self.share(1)
        self.match()
        for m in self.all:
            Vote.objects.create(person=self.friend, media=m, choice="album")
        self.sign_in(self.friend)
        self.assertEqual(self.client.get(f"/api/trips/{self.trip.id}/share").json()["match"], {"feed": None, "story": None})

    def test_a_preview_is_what_the_copy_gets(self):
        self.share(1)
        looks.adjust(self.trip, {"brightness": 30, "contrast": 20, "curve": "soft"}, self.ids)
        arrange.crop(self.trip, self.ids[0], "story", {"whole": True})
        self.sign_in()

        def apart(**how):
            """How far the copy is from what the page showed, in levels, on what's left of both at 90 x 60."""
            self.match("story", **how)
            self.finish()
            copy = levels(next((self.base / "Share/Stories").iterdir()))
            top = (copy.shape[0] - 600 * copy.shape[1] / 900) / 2
            r = self.picture(self.all[0], **how)
            self.assertEqual(r["Content-Type"], "image/jpeg")
            shown = np.asarray(Image.open(io.BytesIO(r.content)).convert("RGB"), np.float32)
            a, b = (np.asarray(Image.fromarray(v.astype(np.uint8)).resize((90, 60), Image.Resampling.BOX), np.float32) for v in (copy[round(top):round(copy.shape[0] - top)], shown))
            return np.abs(a - b).mean()
        plain = apart(strength=0)
        for how in ({"strength": 80}, {"strength": 80, "glow": 40}, {"strength": 100, "grain": 60}):
            self.assertLess(apart(**how), plain + .5)
        small = Image.open(io.BytesIO(self.picture(self.all[0], small=1).content))
        self.assertLessEqual(max(small.size), 520)
        view, large = (Image.open(io.BytesIO(b"".join(self.client.get(at)))).size for at in (f"/files/{self.all[0].id}/view", f"/files/{self.all[0].id}/match-{self.ref}?strength=100&glow=0&grain=0&large=1"))
        self.assertEqual(view, large)

    def test_a_preset_that_isnt_on_yet_has_no_picture(self):
        self.share(1)
        self.sign_in()
        with mock.patch("media.reference.adobe.on_photo", side_effect=adobe.NotYet("Not yet")), mock.patch("media.looks.by_adobe", return_value=True), mock.patch("media.looks.used", return_value=(Lut(), 100)), mock.patch("media.looks.key", return_value="x"):
            r = self.picture(self.all[0])
        self.assertEqual((r.status_code, r["Cache-Control"]), (404, "no-store"))


class FinishTest(ReferenceTest):
    def test_only_copies_in_share_change_and_only_those_that_have_to(self):
        self.share(4, "share", "share", "share", "album")
        self.finish()
        album, feed, stories = (self.files_in(f) for f in ("Album", "Share/Feed", "Share/Stories"))
        originals = [files.hash_file(m.path) for m in self.all]
        self.match(grain=30)
        self.assertTrue(arrange.changed(self.trip))
        self.assertEqual(finish.for_instagram(self.trip)["changed"], 3)
        self.finish()
        self.assertEqual(self.changed_since(feed, "Share/Feed"), [0, 1, 2])
        self.assertEqual((self.changed_since(album, "Album"), self.changed_since(stories, "Share/Stories")), ([], []))
        self.assertEqual([files.hash_file(m.path) for m in Media.objects.order_by("taken_at")], originals)
        # Leaving one out only makes that one again, and as it was.
        matched = self.files_in("Share/Feed")
        self.leave(1)
        self.assertTrue(arrange.changed(self.trip))
        with mock.patch("media.making.draw", side_effect=making.draw) as draw:
            self.finish()
        self.assertEqual({c.args[0].id for c in draw.call_args_list}, {self.ids[1]})
        self.assertEqual(self.changed_since(matched, "Share/Feed"), [1])
        self.assertEqual(self.changed_since(feed, "Share/Feed"), [0, 2])
        # And without a picture everything is as before.
        reference.save(self.trip, "feed", self.seen(), None)
        self.finish()
        self.assertEqual(self.changed_since(feed, "Share/Feed"), [])

    def test_making_one_again_gives_the_same_file(self):
        self.share(1)
        self.match(glow=50, grain=50)
        self.finish()
        first = self.files_in("Share")
        undo.undo_last(self.trip)
        self.assertEqual(self.files_in("Share"), {})
        reference.KNOWN.clear()
        self.finish()
        self.assertEqual(self.files_in("Share"), first)

    def test_what_makes_no_difference_doesnt_ask_to_finish_again(self):
        self.share(2, "share", "album")
        self.finish()
        self.match(strength=0)
        self.assertFalse(arrange.changed(self.trip))
        self.match()
        self.leave(0)
        self.assertFalse(arrange.changed(self.trip))

    def test_one_picked_later_gets_it_and_a_video_never(self):
        self.share(3)
        arrange.pick(self.trip, "feed", 0, self.ids[:1])
        self.match()
        arrange.pick(self.trip, "feed", self.seen(), self.ids[:2])
        plan = arrange.plan(self.trip)
        self.assertTrue(plan.match(self.all[1], "feed"))
        self.assertIsNone(plan.match(self.all[1], "story"))
        self.all[1].kind = Media.VIDEO
        self.assertIsNone(plan.match(self.all[1], "feed"))

    def test_a_story_of_several(self):
        self.share(2)
        self.order(stories=[self.story(0, 1, layout="rows-1-1")])
        self.finish()
        before = levels(next((self.base / "Share/Stories").iterdir()))
        self.match("story")
        self.leave(1, where="story")
        self.finish()
        after = levels(next((self.base / "Share/Stories").iterdir()))
        middle = before.shape[0] // 2
        self.assertGreater(np.abs(after - before)[:middle - 40].mean(), 3)
        self.assertLess(np.abs(after - before)[middle + 40:].mean(), .5)

    def test_one_thats_gone_stops_before_anything_changes(self):
        self.share(2)
        self.finish()
        before = self.files_in("")
        self.match()
        for harm in (lambda p: p.write_bytes(p.read_bytes()[:-20]), Path.unlink):
            harm(reference.path(self.ref))
            with self.assertRaisesMessage(UserError, "Pick it again"):
                finish.finish(Trip.objects.get(id=self.trip.id), quiet)
            self.assertEqual(self.files_in(""), before)
            reference.measured.cache_clear()
            self.assertTrue(reference.of_trip(self.trip)["feed"]["gone"])
        # Nothing in the feed needs it then.
        self.leave(0)
        self.leave(1)
        self.finish()

    def test_a_full_disk_while_the_copies_are_made(self):
        self.share(3)
        self.finish()
        self.match()
        real, calls = making.save_jpeg, []

        def full(im, m, out, *args, **more):
            calls.append(m.id)
            if m.id == self.ids[1]:
                raise OSError(errno.ENOSPC, "No space left on device")
            return real(im, m, out, *args, **more)
        with mock.patch("media.making.save_jpeg", full):
            result = finish.finish(Trip.objects.get(id=self.trip.id), quiet)
        self.assertEqual({p["file"] for p in result["problems"]}, {self.all[1].filename})
        self.assertEqual(len(self.names("Feed")), 2)
        self.finish()
        self.assertEqual(len(self.names("Feed")), 3)

    def test_an_edited_copy_stays(self):
        self.share(2)
        self.finish()
        mine = self.base / "Share/Feed" / self.names("Feed")[0]
        Image.new("RGB", (50, 50), "red").save(mine)
        edited = mine.read_bytes()
        self.match()
        self.finish()
        self.assertEqual(mine.read_bytes(), edited)
        self.assertEqual(len(self.names("Feed")), 2)

    def test_without_its_preview_a_photo_is_still_made(self):
        self.share(1)
        self.match()
        shutil.rmtree(analysis.folder(self.ids[0]))
        self.finish()
        self.assertEqual(len(self.names("Feed")), 1)

    def test_folders_from_before_still_match(self):
        self.share(1)
        self.finish()
        action = self.trip.actions.get()
        self.assertNotIn("match", action.details["share"])
        json.dumps(arrange.plan(self.trip).says())
        self.assertTrue(settings.DATA_DIR in reference.folder().parents)
