import io
import json
import shutil
from pathlib import Path
from unittest import mock

import av
import cv2
import numpy as np
from django.conf import settings
from django.test import override_settings
from PIL import Image

from media import analysis, cube, files, finish, folders, looks, making, undo
from media.auth import UserError
from media.models import Lut, Media, Source, Trip
from media.system import linux

from . import samples
from .base import SorterTest, quiet, write_jpeg
from .test_cube import film, table, text
from .test_formats import APPLE as APPLE_LOG
from .test_formats import APPLE2 as APPLE_LOG_2


def apart(a, b):
    """How far two pictures are apart on average, in blocks, because JPEG moves single pixels of made-up noise around."""
    return np.abs(cv2.resize(np.float32(a) - np.float32(b), None, fx=1 / 16, fy=1 / 16, interpolation=cv2.INTER_AREA)).mean()


class LooksTest(SorterTest):
    def setUp(self):
        super().setUp()
        looks.table_of.cache_clear()
        looks.every_color.cache_clear()
        self.base = files.photo_dir(self.trip)

    def cube(self, name="01_Hill_Rec709_G24_v2.cube", c=None, *head, folder="Videos/Lab"):
        p = settings.WORKSPACE / folder / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text(c or table(film), *head))
        return p

    def album(self, n=3, maker=write_jpeg):
        self.photos(n, maker=maker)
        self.bring_in()
        self.vote(["album"] * n)

    def fresh(self):
        self.trip = Trip.objects.get()
        return self.trip

    def made(self):
        """{file: its sum} of everything in Album and Share."""
        return {str(p.relative_to(self.base)): files.hash_file(p) for top in ("Album", "Share") for p in (self.base / top).rglob("*") if p.is_file()}


class LoadTest(LooksTest):
    def test_loading_keeps_a_copy_and_leaves_the_file_alone(self):
        p = self.cube()
        before = p.read_bytes(), p.stat().st_mtime_ns
        lut = looks.add(p)
        self.assertEqual((lut.name, lut.takes, lut.size), ("Hill v2", "rec709", "33 points, 3D"))
        self.assertIn("Rec709 G24", lut.said)
        self.assertEqual(looks.add(p), lut)
        shutil.rmtree(p.parent)
        looks.open_look(lut)
        p = self.cube()
        looks.remove(lut)
        self.assertEqual(p.read_bytes(), before[0])
        self.assertEqual((Lut.objects.count(), list(looks.folder().iterdir())), (0, []))

    def test_the_most_used_come_first(self):
        """By how many photos and videos have each now, whether it's their own look or the trip's. The others go by name."""
        self.album(4)
        a, b, c, d = (looks.add(self.cube(f"{name}_Rec709_G24.cube", table(lambda c, i=i: film(c) * (1 - i / 50)))) for i, name in enumerate(("A", "B", "C", "D")))
        ids = list(self.trip.media.order_by("id").values_list("id", flat=True))

        def order():
            return "".join(x["name"] for x in looks.listed())
        self.assertEqual(order(), "ABCD")
        looks.choose(self.trip, d, 100, ids[:1])
        looks.choose(self.trip, c, 100, ids[1:3])
        self.assertEqual(order(), "CDAB")
        # All that follow the trip count, and not only the trip. There are two that don't: one has none and one has another.
        looks.choose(self.trip, b, 100)
        looks.choose(self.trip, None, 100, ids[:1], follow=True)
        self.assertEqual(order(), "BCAD")
        looks.choose(self.trip, a, 0, ids)
        self.assertEqual(order(), "ABCD")
        # Photos that are gone, and a trip whose photos can't get it, don't count.
        looks.choose(self.trip, c, 100, ids[:2])
        looks.choose(self.trip, d, 100, ids[2:3])
        self.trip.media.filter(id__in=ids[:2]).update(state=Media.TRASHED)
        Lut.objects.filter(id=b.id).update(takes="applelog")
        self.trip.media.filter(id=ids[3]).update(lut_own=False)
        self.assertEqual(order(), "DABC")

    def test_what_cant_be_loaded(self):
        for name, data, problem in (("a.cube", b"hello", "a.cube can't be used. It doesn't say"), ("b.txt", b"LUT_3D_SIZE 2", "isn't a .cube"), ("c.cube", b"LUT_3D_SIZE 2\n0 0 0", "cut off or damaged")):
            p = self.root / name
            p.write_bytes(data)
            with self.assertRaisesRegex(UserError, problem):
                looks.add(p)
        with self.assertRaisesRegex(UserError, "can't be read"):
            looks.add(self.root / "gone.cube")
        self.assertEqual((Lut.objects.count(), looks.folder().exists()), (0, False))

    def test_a_damaged_copy_is_noticed_and_loading_again_repairs_it(self):
        p = self.cube()
        lut = looks.add(p)
        kept = looks.folder() / f"{lut.sha256}.cube"
        kept.write_bytes(kept.read_bytes().replace(b"0.5", b"0.6", 1))
        with self.assertRaisesRegex(UserError, "missing or damaged"):
            looks.open_look(lut)
        looks.add(p)
        looks.open_look(lut)
        self.assertEqual([f.name for f in looks.folder().iterdir()], [kept.name])

    def test_nearby_looks_are_offered_but_not_from_trips_or_the_apps_own(self):
        self.cube("Old.cube", folder="Videos/90 Archive/Looks")
        self.cube("New.cube")
        self.cube("Trip.cube", folder="Videos/02 Trips/Lisbon")
        self.cube(".Hidden.cube")
        self.cube("New.cube", folder="Videos/Spare")
        self.assertEqual({(f["file"], f["folder"]) for f in looks.nearby()}, {("Old.cube", "Videos/90 Archive/Looks"), ("New.cube", "Videos/Spare")})
        looks.add(settings.WORKSPACE / "Videos/Lab/New.cube")
        self.assertEqual([f["file"] for f in looks.nearby()], ["Old.cube"])

    def test_a_folder_with_one_bad_file(self):
        self.cube("Good.cube")
        (settings.WORKSPACE / "Videos/Lab/Bad.cube").write_bytes(b"nothing")
        n, problems = looks.add_all(settings.WORKSPACE / "Videos/Lab")
        self.assertEqual((n, [p["file"] for p in problems]), (1, ["Bad.cube"]))
        with self.assertRaisesRegex(UserError, "no .cube files"):
            looks.add_all(self.root / "data")


class ChooseTest(LooksTest):
    def test_the_trips_look_and_a_photos_own(self):
        self.album(3)
        hill, sun = looks.add(self.cube()), looks.add(self.cube("Sun_Rec709_G24.cube", table(lambda v: v ** 1.1)))
        a, b, c = [m.id for m in self.trip.media.all()]
        looks.choose(self.trip, hill, 70)
        looks.choose(self.trip, sun, 100, [b])
        looks.choose(self.trip, None, 100, [c])
        self.assertEqual([looks.in_words(m) for m in self.fresh().media.all()], ["Hill v2, 70%", "Sun, 100%", ""])
        looks.choose(self.trip, None, 100, [b, c], follow=True)
        self.assertEqual([looks.in_words(m) for m in self.fresh().media.all()], ["Hill v2, 70%"] * 3)
        looks.choose(self.trip, hill, 0)
        self.assertEqual([looks.used(m) for m in self.fresh().media.all()], [None] * 3)

    def test_a_look_the_file_says_nothing_about_waits_for_the_owner(self):
        self.album(1)
        lut = looks.add(self.cube("Warm.cube"))
        self.assertEqual((lut.takes, lut.said), ("", ""))
        with self.assertRaisesRegex(UserError, "Say what this look is made for"):
            looks.choose(self.trip, lut, 100)
        looks.correct(lut, "srgb")
        looks.choose(self.trip, Lut.objects.get(), 100)
        before = looks.key(self.fresh().media.get())
        # Another answer gives other colors, so the folders are out of date.
        looks.correct(lut, "rec709")
        self.assertNotEqual(looks.key(self.fresh().media.get()), before)

    def test_a_look_for_apple_log_only_goes_on_apple_log(self):
        self.album(1)
        lut = looks.add(self.cube("AppleLog_Haze.cube"))
        videos = [Media.objects.create(trip=self.trip, source=Source.objects.get(), kind=Media.VIDEO, filename=f"{n}.mov", path=str(self.root / n), sha256=n, log=log, analyzed=True)
                  for n, log in (("1", "apple"), ("2", "apple2"), ("3", ""), ("4", None))]
        looks.choose(self.trip, lut, 100)
        self.assertEqual([looks.used(m) is not None for m in self.fresh().media.order_by("id")], [False, True, False, False, False])
        with self.assertRaisesRegex(UserError, "only works on Apple Log video"):
            looks.choose(self.trip, lut, 100, [self.trip.media.get(kind=Media.PHOTO).id, videos[1].id])
        self.assertEqual(looks.choose(self.trip, lut, 70, [v.id for v in videos]), 3)
        self.assertEqual(list(self.trip.media.filter(lut_own=True).values_list("filename", flat=True)), ["1.mov"])

    def test_removing_a_look_leaves_what_used_it_without_one(self):
        self.album(2)
        hill, sun = looks.add(self.cube()), looks.add(self.cube("Sun_Rec709_G24.cube", table(lambda v: v ** 1.1)))
        first = self.trip.media.first().id
        looks.choose(self.trip, hill, 100)
        looks.choose(self.trip, sun, 100, [first])
        before = self.fresh().revision
        looks.remove(sun)
        self.assertEqual([looks.in_words(m) for m in self.fresh().media.all()], ["", "Hill v2, 100%"])
        self.assertGreater(self.trip.revision, before)


class FinishTest(LooksTest):
    def finish(self):
        result = finish.finish(self.fresh(), quiet)
        self.assertEqual(result["problems"], [])
        return self.made()

    def stale(self):
        """How many photos the app says are out of date in the folders."""
        self.sign_in()
        found = self.client.get(f"/api/trips/{self.trip.id}/media").json()["media"]
        return [m["file"] for m in found if m["look"]["key"] != m["made"][3]]

    def test_the_copies_get_the_look_and_nothing_else_does(self):
        self.album(2)
        self.vote(["share", "album"])
        originals = {m.path: files.hash_file(m.path) for m in self.trip.media.all()}
        lut = looks.add(self.cube())
        looks.choose(self.trip, lut, 70, [self.trip.media.first().id])
        made = self.finish()
        self.assertEqual({p: files.hash_file(p) for p in originals}, originals)
        first, second = self.trip.media.all()
        self.assertEqual(made["Album/DSC_0001.jpg"], second.sha256)
        self.assertEqual(set(made), {"Album/DSC_0000.jpg", "Album/DSC_0001.jpg", "Share/Feed/DSC_0000.jpg", "Share/Stories/DSC_0000.jpg"})
        with Image.open(first.path) as before, Image.open(self.base / "Album/DSC_0000.jpg") as after:
            want = cube.Look(table(film), "rec709", 70).on_photo(np.asarray(before.convert("RGB"), np.float32) / 255) * 255
            self.assertLess(apart(np.asarray(after.convert("RGB")), want), 1)
            self.assertEqual(after.getexif().get_ifd(34665)[36867], "2026:05:01 10:00:00")
            self.assertEqual(after.getexif()[272], "TEST CAM")
        listed = json.loads((self.base / "Review/To edit.json").read_text())["photos"]
        self.assertEqual([p["look"] for p in listed], ["Hill v2, 70%"])

    def test_the_folders_are_out_of_date_and_only_those_files_are_made_again(self):
        self.album(3)
        self.vote(["share", "album", "album"])
        before = self.finish()
        self.assertEqual(self.stale(), [])
        times = {n: (self.base / n).stat().st_ino for n in before}
        lut, second = looks.add(self.cube()), self.trip.media.all()[1]
        looks.choose(self.trip, lut, 100, [second.id])
        self.assertEqual(self.stale(), ["DSC_0001.JPG"])
        with mock.patch("media.making.upright", side_effect=making.upright) as opened:
            after = self.finish()
        # The rest were put back: they're the very same files, not new ones like them.
        self.assertEqual([c.args[0].id for c in opened.call_args_list], [second.id])
        self.assertEqual({n for n in before if after.get(n) != before[n]}, {"Album/DSC_0001.jpg"})
        self.assertEqual({n for n in times if n in after and (self.base / n).stat().st_ino != times[n]}, {"Album/DSC_0001.jpg"})
        self.assertEqual(self.stale(), [])
        looks.choose(self.trip, lut, 70, [second.id])
        self.assertEqual(self.stale(), ["DSC_0001.JPG"])
        looks.choose(self.trip, None, 100, [second.id])
        self.assertEqual(self.finish(), before)
        self.assertFalse(list(self.base.glob(".*")))

    def test_the_warning_about_a_crop_stays_when_its_file_does(self):
        self.album(1)
        self.vote(["share"])
        self.trip.media.update(faces=[[.0, .3, .1, .1], [.9, .3, .1, .1]])
        notes = []
        for _ in range(2):
            notes.append(finish.finish(self.fresh(), quiet)["check_crop"])
        self.assertEqual(notes, [1, 1])

    def test_files_edited_by_hand_stay(self):
        self.album(2)
        lut = looks.add(self.cube())
        looks.choose(self.trip, lut, 100)
        self.finish()
        edited = self.base / "Album/DSC_0000.jpg"
        Image.new("RGB", (30, 20), "red").save(edited)
        mine = files.hash_file(edited)
        looks.choose(self.trip, lut, 70)
        self.assertEqual(self.finish()["Album/DSC_0000.jpg"], mine)
        undo.undo_last(self.fresh())
        self.assertEqual(self.made(), {"Album/DSC_0000.jpg": mine})

    def test_an_interruption_while_files_are_aside_loses_nothing(self):
        self.album(3)
        before = self.finish()
        originals = [m.path for m in self.trip.media.all()]
        looks.choose(self.trip, looks.add(self.cube()), 100, [self.trip.media.first().id])
        with mock.patch("media.making.save_jpeg", side_effect=KeyboardInterrupt), mock.patch("media.undo.clear", return_value=([], [])), self.assertRaises(KeyboardInterrupt):
            finish.finish(self.fresh(), quiet)
        self.assertTrue(list(self.base.glob(f"{undo.MAKING}*/*")))
        looks.choose(self.trip, None, 100, [self.trip.media.first().id])
        self.assertEqual(self.finish(), before)
        self.assertTrue(all(Path(p).exists() for p in originals))
        self.assertEqual(list(self.base.glob(".*")), [])

    def test_a_missing_look_stops_it_before_anything_changes(self):
        self.album(2)
        lut = looks.add(self.cube())
        looks.choose(self.trip, lut, 100)
        before = self.finish()
        shutil.rmtree(looks.folder())
        looks.table_of.cache_clear()
        with self.assertRaisesRegex(UserError, "Hill v2 is missing or damaged"):
            finish.finish(self.fresh(), quiet)
        self.assertEqual(self.made(), before)
        self.assertTrue(self.fresh().finished_at)

    def test_photos_from_google_get_a_copy_once_they_have_a_look(self):
        folder = self.root / "takeout"
        self.photos(2, folder, write_jpeg)
        self.bring_in(Source.TAKEOUT, folder)
        self.vote(["album", "album"])
        looks.choose(self.trip, looks.add(self.cube()), 100, [self.trip.media.first().id])
        result = finish.finish(self.fresh(), quiet)
        self.assertEqual((result["in_google"], list(self.made())), (["DSC_0001.JPG"], ["Album/DSC_0000.jpg"]))

    def test_finishes_from_before_there_were_looks_are_up_to_date(self):
        self.album(1)
        self.finish()
        action = folders.finishes(self.trip).first()
        action.details["used"] = {k: v[:3] for k, v in action.details["used"].items()}
        for c in action.details["created"]:
            c.pop("of", None)
        action.save()
        self.assertEqual(self.stale(), [])
        self.assertEqual(len(self.finish()), 1)

    def test_an_hdr_photo_is_a_normal_one_with_the_look(self):
        home = self.root / "in"
        home.mkdir()
        samples.hdr(home / "a.HIF", 16, value=.58)
        self.bring_in(Source.FOLDER, home)
        self.vote(["album"])
        with files.open_photo(home / "a.HIF") as im:
            plain = np.float32(im.getpixel((50, 50))) / 255
        looks.choose(self.trip, looks.add(self.cube()), 100)
        self.finish()
        with Image.open(self.base / "Album/a.jpg") as im:
            np.testing.assert_allclose(im.getpixel((50, 50)), cube.Look(table(film), "rec709").on_photo(plain[None])[0] * 255, atol=2)

    def test_videos(self):
        home, gray = self.root / "in", samples.bars([.488] * 2) * np.array([1, .9, .8])
        home.mkdir()
        color = np.float32([[.488, .488 * .9, .488 * .8]])
        samples.clip(home / "plain.mp4", sound="aac", frame=gray.astype(np.uint16), place=b"+1.5-2.5/")
        samples.clip(home / "log.mov", "prores_ks", "yuv422p10le", color=(9, 2, 9), log=APPLE_LOG, frame=gray.astype(np.uint16))
        samples.clip(home / "log2.mov", "prores_ks", "yuv422p10le", color=(9, 2, 9), log=APPLE_LOG_2, frame=gray.astype(np.uint16), seconds=2)
        self.bring_in(Source.FOLDER, home, analyze=False)
        analysis.analyze(self.trip, quiet)
        self.assertEqual({m.filename: m.log for m in self.trip.media.all()}, {"plain.mp4": "", "log.mov": "apple", "log2.mov": "apple2"})
        self.vote(["share"] * 3)
        originals = {m.path: files.hash_file(m.path) for m in self.trip.media.all()}
        hill, haze = looks.add(self.cube()), looks.add(self.cube("AppleLog_Haze.cube", table(lambda v: np.clip(film(v) * .9, 0, 1))))
        looks.choose(self.trip, hill, 100)
        looks.choose(self.trip, haze, 100, [self.trip.media.get(filename="log.mov").id])
        shots = {"plain": (hill, cube.Shot()), "log": (haze, cube.Shot(2, 9, "apple")), "log2": (hill, cube.Shot(2, 9, "apple2"))}
        with mock.patch("media.making.video.convert", side_effect=making.video.convert) as converted:
            made = self.finish()
        # Album's own. Those for Instagram are made apart, from the original.
        self.assertEqual(converted.call_count, 3)
        self.assertEqual(set(made), {f"{f}/{n}.mov" for n in shots for f in ("Album", "Share/Reels", "Share/Stories")})
        for name, (lut, shot) in shots.items():
            want = looks.open_look(lut).on_frame(color, shot)[0] * 255
            for folder, codec in (("Album", "h264"), ("Share/Reels", "hevc")):
                with av.open(str(self.base / folder / f"{name}.mov")) as f:
                    self.assertEqual((f.streams.video[0].codec_context.name, bool(f.streams.audio)), (codec, name == "plain"))
                    got = next(f.decode(video=0)).to_image().getpixel((100, 100))
                np.testing.assert_allclose(got, want, atol=4, err_msg=f"{folder}/{name}")
        self.assertIn(b"+01.5000-002.5000", (self.base / "Album/plain.mov").read_bytes())
        self.assertNotIn(b"+01.5", (self.base / "Share/Reels/plain.mov").read_bytes())
        self.assertEqual({p: files.hash_file(p) for p in originals}, originals)
        # What the owner tried on is what came out.
        for m in self.trip.media.all():
            lut, shot = shots[Path(m.filename).stem]
            for picked, want in ((lut, looks.open_look(lut).on_frame(color, shot)), (None, None)):
                with Image.open(io.BytesIO(looks.try_on(m, picked, "" if picked else "small"))) as im:
                    if want is not None:
                        np.testing.assert_allclose(im.getpixel((100, 100)), want[0] * 255, atol=3)


class LinuxTest(LooksTest):
    def test_a_server_does_the_same(self):
        inbox = self.root / "inbox"
        write_jpeg(inbox / "a.jpg")
        samples.clip(inbox / "b.mp4", frame=samples.bars([.488] * 2))
        (inbox / "Hill_Rec709_G24.cube").write_bytes(text(table(film)))
        (inbox / "Way out.cube").symlink_to(self.cube("Sun_Rec709_G24.cube"))
        on_linux = [mock.patch("media.system.MAC", False), mock.patch("media.system.may_import", linux.may_import), mock.patch("media.system.choose", linux.choose), override_settings(INBOX=inbox)]
        self.bring_in(Source.FOLDER, inbox, analyze=False)
        analysis.analyze(self.trip, quiet)
        self.vote(["album"] * 2)
        for p in on_linux:
            p.__enter__()
            self.addCleanup(p.__exit__, None, None, None)
        self.sign_in()
        # The only folder it may read. A way out of it isn't followed.
        answer = self.post("/api/looks", {"action": "pick"}).json()
        self.assertEqual(([x["name"] for x in answer["looks"]], [p["file"] for p in answer["problems"]]), (["Hill"], ["Way out.cube"]))
        looks.choose(self.trip, Lut.objects.get(), 100)
        self.assertEqual(finish.finish(self.fresh(), quiet)["problems"], [])
        self.assertEqual(set(self.made()), {"Album/a.jpg", "Album/b.mov"})


class ApiTest(LooksTest):
    def test_only_the_owner(self):
        self.album(1)
        lut, m = looks.add(self.cube()), self.trip.media.get()
        looks.choose(self.trip, lut, 100)
        self.sign_in(self.friend)
        self.assertEqual(self.client.get("/api/looks").status_code, 403)
        self.assertEqual(self.post(f"/api/trips/{self.trip.id}/look", {"look": lut.id}).status_code, 403)
        self.assertEqual(self.client.get(f"/files/{m.id}/look-{lut.id}").status_code, 404)
        self.assertIsNone(self.client.get(f"/api/trips/{self.trip.id}").json()["look"])
        self.assertIsNone(self.client.get(f"/api/trips/{self.trip.id}/media").json()["media"][0]["look"])

    def test_loading_choosing_and_removing(self):
        self.album(2)
        self.cube()
        self.sign_in()
        found = self.client.get("/api/looks").json()
        self.assertEqual((found["looks"], [n["file"] for n in found["nearby"]]), ([], ["01_Hill_Rec709_G24_v2.cube"]))
        answer = self.post("/api/looks", {"action": "add", "path": found["nearby"][0]["path"]}).json()
        lut = answer["looks"][0]
        self.assertEqual((answer["added"], answer["nearby"], lut["name"]), (lut["id"], [], "Hill v2"))
        ids = [m.id for m in self.trip.media.all()]
        self.assertEqual(self.post(f"/api/trips/{self.trip.id}/look", {"look": lut["id"], "strength": 70}).json(), {"left": 0})
        self.assertEqual(self.client.get(f"/api/trips/{self.trip.id}").json()["look"], {"id": lut["id"], "strength": 70})
        since = self.fresh().revision
        self.post(f"/api/trips/{self.trip.id}/look", {"look": None, "ids": ids[:1]})
        changed = self.client.get(f"/api/trips/{self.trip.id}/changes?since={since}").json()["media"]
        self.assertEqual([(m["id"], m["look"]["own"], m["look"]["key"]) for m in changed], [(ids[0], True, "")])
        for body in ({"look": lut["id"], "strength": 101}, {"look": lut["id"], "strength": True}, {"look": lut["id"], "strength": "70"}):
            self.assertEqual(self.post(f"/api/trips/{self.trip.id}/look", body).status_code, 400)
        self.post("/api/looks", {"action": "name", "id": lut["id"], "name": "  Green   hill "})
        self.assertEqual(self.post("/api/looks", {"action": "takes", "id": lut["id"], "takes": "nonsense"}).status_code, 400)
        answer = self.post("/api/looks", {"action": "takes", "id": lut["id"], "takes": "srgb"}).json()["looks"][0]
        self.assertEqual((answer["name"], answer["takes"], answer["trips"], answer["photos"]), ("Green hill", "srgb", 1, 0))
        self.assertEqual(self.post("/api/looks", {"action": "remove", "id": lut["id"]}).json()["looks"], [])
        self.assertEqual(self.client.get(f"/api/trips/{self.trip.id}").json()["look"], {"id": None, "strength": 70})

    def test_trying_one_on(self):
        self.album(1)
        lut, haze, m = looks.add(self.cube()), looks.add(self.cube("AppleLog_Haze.cube", table(lambda v: v * .9))), self.trip.media.get()
        self.sign_in()
        seen = {}
        for name in ("look-0", f"look-{lut.id}", "look-0-small", f"look-{lut.id}-small"):
            r = self.client.get(f"/files/{m.id}/{name}?v=1")
            self.assertEqual(r.status_code, 200)
            with Image.open(io.BytesIO(r.content)) as im:
                seen[name] = np.asarray(im.convert("RGB"), np.float32)
        want = looks.open_look(lut).on_photo(seen["look-0"] / 255) * 255
        self.assertLess(apart(seen[f"look-{lut.id}"], want), 1)
        self.assertEqual(max(seen["look-0-small"].shape), looks.SMALL)
        for gone in (f"look-{haze.id}", "look-999"):
            self.assertEqual(self.client.get(f"/files/{m.id}/{gone}?v=1").status_code, 404)
        self.assertEqual(list(analysis.folder(m.id).glob("*look*")), [])

    def test_picking_files_on_the_mac(self):
        p = self.cube("Good.cube")
        (p.parent / "Bad.cube").write_bytes(b"nothing")
        self.sign_in()
        with mock.patch("media.system.choose", side_effect=[str(p), "", str(p.parent)]) as asked:
            self.assertEqual(len(self.post("/api/looks", {"action": "pick"}).json()["looks"]), 1)
            self.assertIsNone(self.post("/api/looks", {"action": "pick"}).json()["added"])
            self.assertEqual([x["file"] for x in self.post("/api/looks", {"action": "folder"}).json()["problems"]], ["Bad.cube"])
        self.assertEqual([c.args for c in asked.call_args_list], [("look",), ("look",), ("looks",)])
