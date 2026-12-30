"""Pictures that a feed or its stories are matched to: keeping them, showing them on photos, and what finishing makes of it."""
import errno
import io
import json
import os
import shutil
import signal
import time
from pathlib import Path
from subprocess import Popen as popen
from unittest import mock

import numpy as np
from django.conf import settings
from PIL import Image

from media import adobe, analysis, arrange, ffmpeg, files, finish, looks, making, match, platforms, reference, undo
from media.auth import UserError
from media.models import Arrangement, Lut, Media, Source, Trip, Vote

from . import samples
from .base import SorterTest, exif_for, quiet
from .test_arrange import ArrangeTest
from .test_cube import film, table, text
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
        reference.TRYING.clear()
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
        # Unless it's said which ones stay as they are now. One that isn't in the trip can't.
        how = {"ref": self.ref, "strength": 80, "glow": 10, "grain": 5}
        answer = self.post(t, {"action": "match", "where": "feed", "seen": 3, "match": {**how, "out": [self.ids[1], self.ids[1], 999999]}}).json()
        self.assertEqual(answer["match"]["feed"]["out"], [self.ids[1]])
        for bad in ("1", [True], ["1"], None):
            self.assertEqual(self.post(t, {"action": "match", "where": "feed", "seen": 4, "match": {**how, "out": bad}}).status_code, 400)
        self.assertIsNone(self.post(t, {"action": "match", "where": "feed", "seen": 4, "match": None}).json()["match"]["feed"])
        for bad in ({"ref": self.ref}, {"ref": self.ref, "strength": 101, "glow": 0, "grain": 0}, {"ref": self.ref, "strength": True, "glow": 0, "grain": 0}, {"ref": "0" * 24, "strength": 1, "glow": 0, "grain": 0}, []):
            self.assertEqual(self.post(t, {"action": "match", "where": "feed", "seen": 5, "match": bad}).status_code, 400)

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

    def test_other_amounts_only_mix_it_again(self):
        self.share(2)
        self.sign_in()
        ways = [{"strength": 80}, {"strength": 30}, {"strength": 30, "glow": 40}, {"strength": 30, "glow": 40, "grain": 60}, {"strength": 0, "grain": 60}]

        def made(forget):
            out = []
            for how in ways:
                if forget:
                    reference.TRYING.clear()
                out.append(self.picture(self.all[0], **how).content)
            return out
        apart = made(forget=True)
        reference.TRYING.clear()
        with mock.patch("media.match.all_of_it", side_effect=match.all_of_it) as worked:
            self.assertEqual(made(forget=False), apart)
            # Once for the photo, and once for the small one that glow is worked out from, for each that has any.
            self.assertEqual(worked.call_count, 1 + 2)
            # Another photo, another size and a photo that was turned have their own.
            self.picture(self.all[1])
            self.picture(self.all[0], small=1)
            Media.objects.filter(id=self.all[0].id).update(version=self.all[0].version + 1)
            self.picture(self.all[0])
            self.assertEqual(worked.call_count, 6)

    def test_what_was_tried_is_only_kept_for_a_moment_and_up_to_a_limit(self):
        self.share(3)
        self.sign_in()
        reference.TRYING.clear()
        with mock.patch("media.reference.later") as later:
            self.picture(self.all[0])
            most = next(iter(reference.TRYING.values())).size
            kept = lambda: [name[0] for name in reference.TRYING]
            with mock.patch("media.reference.ROOM", 2 * most):
                # A page with one too many. The first ones stay, or none would be there the next time.
                for m in self.all[:3] * 2:
                    self.picture(m)
                self.assertEqual(kept(), [m.id for m in self.all[:2]])
                for one in reference.TRYING.values():
                    one.asked -= reference.STAYS + 1
                self.picture(self.all[2])
                self.assertEqual(kept(), [m.id for m in self.all[1:3]])
            later.assert_called_once_with(reference.REST)
            reference.empty()
            self.assertEqual((len(kept()), later.call_count), (2, 2))
            for one in reference.TRYING.values():
                one.asked -= reference.REST
            reference.empty()
            self.assertEqual((kept(), later.call_count), ([], 2))

    def test_nothing_is_made_once_nobody_waits(self):
        self.share(1)
        self.sign_in()
        address = f"/files/{self.all[0].id}/match-{self.ref}?strength=100&glow=0&grain=0"
        reference.TRYING.clear()
        with mock.patch("media.match.finished", side_effect=match.finished) as made:
            answer = self.client.get(address, **{"waitress.client_disconnected": lambda: True})
            self.assertEqual((answer.status_code, answer["Cache-Control"], made.call_count), (404, "no-store", 0))
            # Or while it was made.
            answer = self.client.get(address, **{"waitress.client_disconnected": mock.Mock(side_effect=[False, True])})
            self.assertEqual((answer.status_code, made.call_count), (404, 0))
            self.assertEqual(self.client.get(address, **{"waitress.client_disconnected": lambda: False}).status_code, 200)
        # The server only looks if it's told to.
        for path in ("start.command", "backend/Dockerfile"):
            self.assertIn("--channel-request-lookahead=1", (settings.BASE_DIR.parent / path).read_text())

    def test_a_size_between_a_thumbnail_and_a_phone(self):
        self.share(1)
        Image.new("RGB", (2048, 1365), "teal").save(analysis.folder(self.all[0].id) / "view.jpg")
        self.sign_in()
        self.assertEqual(Image.open(io.BytesIO(self.picture(self.all[0], mid=1).content)).size, (960, 640))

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
        reference.TRYING.clear()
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

    def test_one_picked_later_gets_it(self):
        self.share(3)
        arrange.pick(self.trip, "feed", 0, self.ids[:1])
        self.match()
        arrange.pick(self.trip, "feed", self.seen(), self.ids[:2])
        plan = arrange.plan(self.trip)
        self.assertTrue(plan.match(self.all[1], "feed"))
        self.assertIsNone(plan.match(self.all[1], "story"))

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


def values(im):
    return np.asarray(im.convert("RGB"), np.float32)


def middles(a):
    """The mean color of each part of a picture, without its edges, so it doesn't matter how it was compressed."""
    h, w = a.shape[:2]
    return np.array([[a[int(h * (y + .3) / 6):int(h * (y + .7) / 6), int(w * (x + .3) / 6):int(w * (x + .7) / 6)].mean((0, 1)) for x in range(6)] for y in range(6)])


HDR = {"codec": "libx265", "pixels": "yuv420p10le", "color": (9, 18, 9), "tag": "hvc1"}


class ClipTest(SorterTest):
    """Videos that are made to look like a picture, only in Share."""
    def setUp(self):
        super().setUp()
        reference.measured.cache_clear()
        reference.KNOWN.clear()
        reference.TRYING.clear()
        self.base, self.ref = files.photo_dir(self.trip), reference.from_file(sent(WANTED["warm"]))

    def bring(self, *names, **how):
        for name in names:
            (self.root / "in").mkdir(exist_ok=True)
            # As narrow as a story, so nothing is cropped.
            frame = np.asarray(scene(size=(360, 640), warm=.02 * len(name) + .05 * (name[0] == "b")).convert("RGB")).astype(np.uint16) * 257
            samples.clip(self.root / "in" / name, **{"seconds": 1, "size": (360, 640), "frame": frame, **how})
        self.bring_in(Source.FOLDER, self.root / "in", analyze=False)
        analysis.analyze(self.trip, quiet)
        self.vote(["share"] * self.trip.media.count())

    def match(self, where="feed", strength=100, glow=0, grain=0):
        reference.save(self.trip, where, self.seen(), {"ref": self.ref, "strength": strength, "glow": glow, "grain": grain})

    def seen(self):
        found = Arrangement.objects.filter(trip=self.trip).first()
        return found.revision if found else 0

    def finish(self):
        """Makes the folders and says which videos were made for it, by the match they got."""
        with mock.patch("media.making.video.share", side_effect=making.video.share) as shared:
            self.assertEqual(finish.finish(Trip.objects.get(), quiet)["problems"], [])
        return [bool(call.args[2]["match"]) for call in shared.call_args_list]

    def pictures(self, path, *at):
        """Frames of a finished video from 0 to 255, read in 16 bits. FFmpeg's quick way to 8 is more than a level too dark."""
        ffmpeg.frame(self.base / path, self.root / "frames.npy", at)
        return np.load(self.root / "frames.npy").astype(np.float32) / 257

    def picture(self, path):
        return self.pictures(path, .4)[0]

    def curve(self, path):
        return ffmpeg.Video(self.base / path).transfer

    def test_only_copies_in_share_get_it_and_they_look_like_the_page(self):
        self.bring("a.mov")
        self.finish()
        before, album = self.picture("Share/Reels/a.mov"), (self.base / "Album/a.mov").read_bytes()
        self.match(glow=60, grain=60)
        self.assertEqual(self.finish(), [True])
        after, m = self.picture("Share/Reels/a.mov"), self.trip.media.get()
        self.assertGreater(np.abs(middles(after) - middles(before)).mean(), 6)
        shown = values(Image.open(io.BytesIO(reference.preview(m, {"ref": self.ref, "strength": 100, "glow": 60, "grain": 60}))))
        self.assertLess(np.abs(middles(after) - middles(shown)).max(), 3)
        # The stories aren't matched, and neither is the album.
        np.testing.assert_allclose(middles(self.picture("Share/Stories/a.mov")), middles(before), atol=2)
        self.assertEqual((self.base / "Album/a.mov").read_bytes(), album)

    def test_it_stays_the_same_from_start_to_end_and_in_every_piece(self):
        self.bring("a.mov", seconds=4)
        self.match("story")
        with mock.patch.object(platforms.LIMITS["story"], "longest", 2):
            self.assertEqual(self.finish(), [False, True, True])
        found = [middles(f) for name in ("a-1", "a-2") for f in self.pictures(f"Share/Stories/{name}.mov", 0, .5, .95)]
        for other in found[1:]:
            np.testing.assert_allclose(other, found[0], atol=1.5)

    def test_hdr_and_log_look_like_the_page_and_have_normal_colors(self):
        self.bring("hdr.mov", **HDR)
        self.bring("log.mov", **{**HDR, "color": (9, 2, 9), "log": b"com.apple.log"})
        self.match(strength=70)
        self.assertEqual(self.finish(), [True, False, True, False])
        self.assertEqual(self.trip.media.get(filename="log.mov").facts["log"], "apple")
        for name in ("hdr.mov", "log.mov"):
            with self.subTest(name):
                m, made = self.trip.media.get(filename=name), self.picture(f"Share/Reels/{name}")
                self.assertEqual(self.curve(f"Share/Reels/{name}"), 1)
                shown = values(Image.open(io.BytesIO(reference.preview(m, {"ref": self.ref, "strength": 70, "glow": 0, "grain": 0}))))
                self.assertLess(np.abs(middles(made) - middles(shown)).max(), 3)

    def test_hdr_is_only_offered_where_a_copy_can_have_it(self):
        self.bring("a.mov", **HDR)

        def said():
            plan = finish.for_instagram(Trip.objects.get())
            return [(c["hdr"], c["can_hdr"]) for c in plan["clips"]]
        self.assertEqual(said(), [(True, True)])
        self.match("story")
        self.assertEqual(said(), [(True, True)])
        self.match("feed")
        self.assertEqual(said(), [(False, False)])
        # Leaving it out gives it back.
        reference.leave_out(self.trip, "feed", self.seen(), self.trip.media.get().id, True)
        self.assertEqual(said(), [(True, True)])
        self.assertEqual(self.finish(), [False, True])
        self.assertEqual(self.curve("Share/Reels/a.mov"), 18)

    def test_with_a_look_it_comes_after_that(self):
        self.bring("a.mov")
        p = self.root / "Film_Rec709_G24.cube"
        p.write_bytes(text(table(film)))
        self.trip.lut, self.trip.lut_strength = looks.add(p), 100
        self.trip.save()
        self.match()
        self.assertEqual(self.finish(), [True, False])
        m = self.trip.media.get()
        m.trip = self.trip
        shown = values(Image.open(io.BytesIO(reference.preview(m, {"ref": self.ref, "strength": 100, "glow": 0, "grain": 0}))))
        self.assertLess(np.abs(middles(self.picture("Share/Reels/a.mov")) - middles(shown)).max(), 3)

    def test_only_what_changes_is_made_again_and_edits_stay(self):
        self.bring("a.mov", "b.mov")
        self.assertEqual(self.finish(), [False, False])
        self.match("feed")
        self.match("story")
        self.assertEqual(finish.for_instagram(Trip.objects.get())["changed"], 2)
        # One for both places, because they're the same.
        self.assertEqual(self.finish(), [True, True])
        self.assertEqual(finish.for_instagram(Trip.objects.get())["changed"], 0)
        self.match("feed", glow=40, grain=40)
        self.assertEqual(self.finish(), [])
        self.match("feed", strength=50)
        self.assertEqual(self.finish(), [True, True])
        edited = self.base / "Share/Reels/b.mov"
        edited.write_bytes(b"graded in Resolve")
        reference.leave_out(self.trip, "feed", self.seen(), self.trip.media.get(filename="a.mov").id, True)
        self.assertEqual(self.finish(), [False])
        reference.save(self.trip, "feed", self.seen(), None)
        self.finish()
        self.assertEqual(edited.read_bytes(), b"graded in Resolve")

    def test_a_picture_thats_gone_stops_before_anything_changes(self):
        self.bring("a.mov")
        self.finish()
        self.match()
        before = {p: p.read_bytes() for p in self.base.rglob("*.mov")}
        reference.path(self.ref).unlink()
        with self.assertRaisesMessage(UserError, "Pick it again"):
            finish.finish(Trip.objects.get(), quiet)
        self.assertEqual({p: p.read_bytes() for p in self.base.rglob("*.mov")}, before)

    def test_a_full_disk_while_its_made_leaves_nothing_half(self):
        self.bring("a.mov")
        self.match()
        with mock.patch("media.reference.cube.write", side_effect=OSError(errno.ENOSPC, "No space left on device")):
            problems = finish.finish(Trip.objects.get(), quiet)["problems"]
        self.assertTrue(problems)
        self.assertEqual([p.name for p in (self.base / "Share").rglob("*") if p.is_file()], [])
        self.finish()
        self.assertTrue((self.base / "Share/Reels/a.mov").exists())

    def test_what_the_page_plays(self):
        self.sign_in()
        self.bring("a.mov")
        m = self.trip.media.get()
        address = f"/files/{m.id}/match-{self.ref}?strength=100&glow=0&grain=0"
        self.assertEqual(self.client.get(address)["Content-Type"], "image/jpeg")
        with mock.patch("media.making.video.share", side_effect=making.video.share) as shared:
            for glow in (0, 30):
                answer = self.client.get(address.replace("glow=0", f"glow={glow}") + "&play=1", headers={"Range": "bytes=0-0"})
                self.assertEqual((answer.status_code, answer["Content-Type"]), (206, "video/mp4"))
            # Glow isn't in a video, so it's the same one.
            self.assertEqual(shared.call_count, 1)
        # It's made ahead, so pictures on the screen go first.
        self.assertTrue(shared.call_args.args[2]["gives_way"])
        clip = next(analysis.folder(m.id).glob("matched-*.mov"))
        self.assertLess(np.abs(middles(self.picture(clip)) - middles(values(Image.open(io.BytesIO(self.client.get(address).content))))).max(), 3)
        self.assertEqual(self.client.get(address.replace("strength=100", "strength=0") + "&play=1").status_code, 404)
        clip.unlink()
        # It can't be read now, so there's nothing to play and no half a file.
        Path(m.path).write_bytes(b"damaged")
        with self.assertLogs("media.making", "ERROR"):
            answer = self.client.get(address + "&play=1")
        self.assertEqual((answer.status_code, answer["Cache-Control"], list(analysis.folder(m.id).glob("*matched*"))), (404, "no-store", []))

    def test_a_clip_nobody_waits_for_stops(self):
        self.sign_in()
        self.bring("a.mov", seconds=6)
        m = self.trip.media.get()
        address = f"/files/{m.id}/match-{self.ref}?strength=100&glow=0&grain=0&play=1"
        started = []
        with mock.patch("media.video.subprocess.Popen", side_effect=lambda *args, **how: started.append(popen(*args, **how)) or started[-1]):
            answer = self.client.get(address, **{"waitress.client_disconnected": lambda: any("share" in p.args for p in started)})
        self.assertEqual((answer.status_code, answer["Cache-Control"], started[-1].returncode), (404, "no-store", -signal.SIGKILL))
        self.assertEqual(list(analysis.folder(m.id).glob("*matched*")), [])
        self.assertEqual(self.client.get(address, headers={"Range": "bytes=0-0"}).status_code, 206)

    def test_a_photo_has_nothing_to_play(self):
        self.sign_in()
        self.photos(1)
        self.bring_in()
        self.assertEqual(self.client.get(f"/files/{self.trip.media.get().id}/match-{self.ref}?strength=100&glow=0&grain=0&play=1").status_code, 404)

    def test_without_its_previews_its_still_made(self):
        self.bring("a.mov")
        self.match()
        for p in analysis.folder(self.trip.media.get().id).glob("frame*.jpg"):
            p.unlink()
        self.assertEqual(self.finish(), [True, False])

    def test_a_frame_kept_from_before_can_still_be_used(self):
        self.bring("a.mov")
        m = self.trip.media.get()
        (frame,), shot = looks.stored_frames(m)
        out = analysis.folder(m.id) / "tryon.npz"
        with np.load(out) as kept:
            old = dict(kept)
        np.savez(out, **{**old, "frame": frame})
        np.testing.assert_array_equal(looks.stored_frames(m)[0][0], frame)
