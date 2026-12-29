"""Every kind of file phones, cameras and Macs make, and the broken ones. FORMATS.md says what isn't tested here and why."""
import io
import random
import struct
import sys
import zipfile
from datetime import datetime
from pathlib import Path
from unittest import mock, skipUnless

import av
import numpy as np
from django.conf import settings
from django.test import SimpleTestCase
from PIL import Image

from media import analysis, choices, color, ffmpeg, files, finish, formats, helper, importer, video
from media.auth import UserError
from media.models import Media, Source, Vote

from . import samples
from .base import SorterTest, exif_for, quiet, write_jpeg, write_nef
from .samples import CORNERS, corners, seen

MAC = sys.platform == "darwin"
APPLE, APPLE2 = b"com.apple.rec2020.apple-log", b"com.apple.apple-wide-gamut.apple-log"


def near(test, got, wanted, by=6):
    for a, b in zip(np.ravel(got), np.ravel(wanted), strict=True):
        test.assertAlmostEqual(int(a), int(b), delta=by, msg=f"{got} isn't {wanted}")


class NamesTest(SimpleTestCase):
    def test_content_decides_over_the_name(self):
        heads = {b"\xff\xd8\xff\xe0": "photo", b"\x89PNG\r\n\x1a\n": "photo", b"\0\0\0\x18ftypheic\0\0\0\0mif1heic": "photo", b"\0\0\0\x18ftypmif1\0\0\0\0avifmif1": "photo",
                 b"\xff\x0a\x7f": "photo", b"\0\0\0\x14ftypqt  \0\0\0\0": "video", b"\0\0\0\x18ftyp3gp4\0\0\0\0": "video", b"\x1aE\xdf\xa3\x9fB\x86webm": "video", b"RIFF1234AVI LIST": "video",
                 b"\0\0\0\x18ftypcrx \0\0\0\1": "photo", b"\0\0\0\x18ftypmp42\0\0\0\0": "video", (b"G" + bytes(187)) * 4: "video", (b"1234G" + bytes(187)) * 4: "video"}
        for first, kind in heads.items():
            # Google Takeout even saves Pixel clips as .MP, which is no known ending.
            for name in ("a.jpg", "a.mov", "PXL_1.MP", "noending"):
                self.assertEqual(formats.accept(name, first), (kind, ""), (first, name))

    def test_what_isnt_a_photo_says_why(self):
        for name, first, reason in (("a.txt", b"hello", "document"), ("a.THM", b"\xff\xd8\xff\xe0", "small preview"), ("a.AAE", b"<?xml", "Apple's Photos"), ("a.jpg", b"", "0 bytes"),
                                    ("a.xyz", b"hello", ".xyz files"), ("README", b"hello", "no ending"), ("a.mp4", b"\0\0\0\x18ftypM4A \0\0\0\0", "sound")):
            kind, why = formats.accept(name, first)
            self.assertIsNone(kind)
            self.assertIn(reason, why)
        # One that's damaged still comes in under its name, to show as one that couldn't be opened.
        self.assertEqual(formats.accept("a.jpg", bytes(600)), ("photo", ""))

    def test_dates_in_names(self):
        for name, wanted in (("Screenshot_20260501-101112.png", datetime(2026, 5, 1, 10, 11, 12)), ("Screenshot 2026-05-01 at 3.04.05\u202fPM.png", datetime(2026, 5, 1, 15, 4, 5)),
                             ("20260501_101112.mp4", datetime(2026, 5, 1, 10, 11, 12)), ("VID_20260501_101112123.mp4", datetime(2026, 5, 1, 10, 11, 12)), ("IMG-20260501-WA0001.jpg", datetime(2026, 5, 1, 12)),
                             ("IMG_1234.JPG", None), ("20269901_101112.jpg", None), ("120260501.jpg", None)):
            self.assertEqual(formats.named_time(name)[0], wanted, name)

    def test_a_video_from_another_time_zone_keeps_its_local_time(self):
        utc = datetime(2026, 5, 1, 1, 0, 7)
        self.assertEqual(formats.video_time(utc, "20260501_100000.mp4", 7), datetime(2026, 5, 1, 10))
        # A name that isn't about the same moment says nothing.
        for name in ("20260501_100700.mp4", "20250101_100000.mp4", "IMG_1.mp4"):
            self.assertEqual(formats.video_time(utc, name), utc + (utc.astimezone().utcoffset()))

    def test_only_so_much_is_open_at_once(self):
        with self.assertRaisesRegex(formats.Unreadable, "far more than any"), formats.room((40000, 40000)):
            pass
        with formats.room((16000, 15000)):
            self.assertEqual(formats.open_now, 240_000_000)
        self.assertEqual(formats.open_now, 0)


class ColorTest(SimpleTestCase):
    def test_the_curves_are_undone_exactly(self):
        # 100 and 203 nits, and light gray and white in Apple's log, by their published values.
        self.assertAlmostEqual(float(color.decode(np.float64(.5081), formats.PQ)) * color.WHITE, 100, delta=.2)
        self.assertAlmostEqual(float(color.decode(np.float64(.5807), formats.PQ)) * color.WHITE, 203, delta=.5)
        self.assertAlmostEqual(float(color.decode(np.float64(.75), formats.HLG)), .265, delta=.001)
        self.assertAlmostEqual(float(color.decode(np.float64(.488), "apple")), .18, delta=.001)

    def test_gray_stays_gray_and_brighter_stays_brighter(self):
        ramp = np.repeat(np.linspace(0, 65535, 200).astype(np.uint16)[None, :, None], 3, 2)
        for primaries, transfer in ((9, formats.PQ), (12, formats.PQ), (9, formats.HLG), (9, "apple"), ("apple2", "apple2"), (12, 13)):
            out = color.to_normal(ramp, primaries, transfer)[0].astype(int)
            self.assertLessEqual(np.ptp(out, axis=1).max(), 1)
            self.assertTrue((np.diff(out[:, 1]) >= 0).all())
            self.assertGreaterEqual(out[-1, 1], 254)


class OpenTest(SorterTest):
    """What each kind of photo looks like once it's open."""
    def look(self, name, data=None):
        p = self.root / name
        if data is not None:
            p.write_bytes(data)
        with files.open_photo(p) as im:
            return files.to_srgb(im)

    def test_everyday_formats_show_the_same_picture_the_right_way_up(self):
        for name, turned_already in (("a.jpg", False), ("a.png", False), ("a.webp", False), ("a.avif", False), ("a.heic", True), ("a.tif", True)):
            if name == "a.tif":
                (self.root / name).write_bytes(samples.tiff(6))
            else:
                corners().save(self.root / name, exif=exif_for(orientation=6), **({"quality": 95} if name != "a.png" else {}))
            found = files.read_exif(self.root / name)
            self.assertEqual((found["camera"], found["taken_at"], found["iso"]), ("TEST CAM", datetime(2026, 5, 1, 10), 200), name)
            im = files.rotated(self.look(name), found["orientation"])
            # The one place where the pixels themselves aren't turned: a HEIC's own mark for turning wins over its details.
            upright = [CORNERS[2], CORNERS[0], CORNERS[3], CORNERS[1]] if name != "a.heic" else CORNERS
            near(self, seen(im), upright)
            self.assertEqual(found["orientation"], 1 if turned_already else 6)

    def test_rarer_kinds_of_pixels(self):
        gray = np.full((40, 60), 40000, np.uint16)
        Image.fromarray(gray).save(self.root / "g.png")
        Image.fromarray(gray).save(self.root / "g.tif")
        near(self, [self.look("g.png").getpixel((5, 5)), self.look("g.tif").getpixel((5, 5))], [[156] * 3] * 2, 1)
        see_through = corners().convert("RGBA")
        see_through.putalpha(Image.new("L", (600, 400), 0))
        see_through.save(self.root / "t.png")
        self.assertEqual(set(seen(self.look("t.png"))), {(255, 255, 255)})
        for name in ("a.gif", "b.webp", "c.png"):
            corners().save(self.root / name, save_all=True, append_images=[corners().rotate(180)], duration=100, **({"lossless": True} if name == "b.webp" else {}))
            near(self, seen(self.look(name)), CORNERS)

    def test_hdr_photos_get_normal_colors(self):
        for name, transfer, primaries, value, wanted in (("pq.heic", formats.PQ, 9, .5807, 233), ("p3.heic", formats.PQ, 12, .5807, 233), ("hlg.heic", formats.HLG, 9, .75, 155)):
            samples.hdr(self.root / name, transfer, primaries, value)
            near(self, seen(self.look(name)), [[wanted] * 3] * 4, 3)
            self.assertEqual(formats.travels(self.root / name, "photo"), "")
        # The same gray in a PNG that says it's HDR, and in one that doesn't.
        rows = (b"\0" + struct.pack(">3H", *[round(.5807 * 65535)] * 3) * 30) * 20
        near(self, self.look("h.png", samples.png((30, 20), rows, (b"cICP", b"\x09\x10\0\1"), depth=16)).getpixel((3, 3)), [233] * 3, 3)
        near(self, self.look("n.png", samples.png((30, 20), rows, depth=16)).getpixel((3, 3)), [148] * 3, 1)

    def test_wide_colors_without_a_profile(self):
        """Android marks these with a number instead of a profile. Read as normal ones, they'd look dull."""
        a = np.zeros((400, 600, 3), "<u2")
        a[:] = [55000, 20000, 20000]
        import pillow_heif
        pillow_heif.from_bytes("RGB;16", (600, 400), a.tobytes()).save(self.root / "w.heic", quality=95, color_primaries=12, transfer_characteristics=13, matrix_coefficients=1, full_range_flag=1)
        got = self.look("w.heic").getpixel((9, 9))
        self.assertGreater(got[0], 214 + 10)
        self.assertLess(got[1], 78 - 5)

    def test_raw_details_and_pictures(self):
        for name, data in (("a.ORF", samples.other_raw(b"IIRO", 6)), ("a.RW2", samples.other_raw(b"IIU\0", 6)), ("a.CR3", samples.cr3(6)), ("a.RAF", samples.raf(6))):
            near(self, seen(self.look(name, data)), CORNERS)
            found = files.read_exif(self.root / name)
            self.assertEqual((found["orientation"], found["camera"], found["taken_at"], found["iso"]), (6, "TEST CAM", datetime(2026, 5, 1, 10), 200), name)
        self.assertEqual((found := files.read_exif(self.root / "a.CR3"))["latitude"], 10.5)
        self.assertEqual(found["longitude"], -20.25)

    @skipUnless(MAC, "macOS develops these")
    def test_a_raw_without_a_real_picture_inside_is_developed(self):
        for name, preview in (("none.dng", None), ("tiny.dng", (300, 200))):
            im = self.look(name, samples.dng(preview, orientation=6))
            self.assertEqual(im.size, (1200, 800))
            left, right = im.getpixel((300, 400))[1], im.getpixel((900, 400))[1]
            self.assertGreater(left, right + 50)
        # One with a full-size picture uses it, which is far quicker and how the phone meant it.
        with mock.patch("media.helper.run", side_effect=AssertionError):
            near(self, seen(self.look("full.dng", samples.dng((1200, 800)))), CORNERS)

    def test_a_phone_knows_how_it_was_held(self):
        """Some cameras mark every photo as horizontal, so theirs is worked out. That would only turn a phone's the wrong way."""
        for name, make in (("phone.dng", "samsung"), ("camera.dng", "NIKON")):
            (self.card / name).parent.mkdir(exist_ok=True)
            (self.card / name).write_bytes(samples.dng((1200, 800), make=make))
        self.bring_in()
        self.assertEqual({m.filename: m.orientation_source for m in Media.objects.all()}, {"phone.dng": "camera", "camera.dng": ""})

    def test_a_dng_under_another_name_is_still_raw(self):
        p = self.root / "a.tif"
        p.write_bytes(samples.dng((1200, 800)))
        self.assertTrue(formats.is_raw(p))
        self.assertFalse(formats.is_raw(write_jpeg(self.root / "b.nef")))
        with files.open_photo(self.root / "b.nef") as im:
            self.assertEqual(im.size, (900, 600))

    def test_details_that_make_no_sense_dont_spoil_a_photo(self):
        exif = exif_for()
        exif.get_ifd(34665)[36867] = "0000:00:00 00:00:00"
        gps = exif.get_ifd(34853)
        gps[1], gps[2], gps[3], gps[4] = "N", (0.0, 0.0, 0.0), "E", (999.0, 0.0, 0.0)
        corners().save(self.root / "a.jpg", exif=exif)
        found = files.read_exif(self.root / "a.jpg")
        self.assertFalse({"taken_at", "latitude", "longitude"} & set(found))


class BrokenTest(SorterTest):
    """Nothing here may stop the worker, and each file has to say what's wrong with it."""
    def errors(self, folder=None):
        self.bring_in(Source.FOLDER, folder or self.root / "in", analyze=False)
        analysis.analyze(self.trip, quiet)
        return {m.filename: m.error for m in self.trip.media.all()}

    def test_a_photo_that_claims_to_be_enormous(self):
        home = self.root / "in"
        good = write_jpeg(home / "good.jpg", 3)
        (home / "bomb.png").write_bytes(samples.png((60000, 60000), bytes(1000)))
        (home / "big.png").write_bytes(samples.png((20000, 20000), bytes(1000)))
        data = bytearray(good.read_bytes())
        at = data.index(b"\xff\xc0") + 5
        data[at:at + 4] = struct.pack(">HH", 65000, 65000)
        (home / "bomb.jpg").write_bytes(data)
        found = self.errors()
        self.assertEqual(found.pop("good.jpg"), "")
        self.assertEqual(len(found), 3)
        for name, error in found.items():
            self.assertIn("than any phone or camera makes", error, name)
        # What's in the trip is still an exact copy, whatever it is.
        for m in self.trip.media.all():
            self.assertEqual(Path(m.path).read_bytes(), (home / m.filename).read_bytes())

    def test_cut_off_and_damaged_files(self):
        home = self.root / "in"
        home.mkdir()
        for ending in ("jpg", "png", "heic", "webp", "avif", "tif", "gif"):
            out = io.BytesIO()
            Image.fromarray(np.random.default_rng(1).integers(0, 255, (300, 400, 3), np.uint8)).save(out, {"jpg": "JPEG", "heic": "HEIF", "tif": "TIFF"}.get(ending, ending.upper()))
            (home / f"cut.{ending}").write_bytes(out.getvalue()[:len(out.getvalue()) // 2])
        (home / "junk.jpg").write_bytes(b"<html>not a photo</html>" * 30)
        samples.clip(home / "whole.mp4")
        data = (home / "whole.mp4").read_bytes()
        (home / "cut.mp4").write_bytes(data[:len(data) // 2])
        (home / "cut.mkv").write_bytes(b"\x1aE\xdf\xa3" + bytes(900))
        found = self.errors()
        self.assertEqual(found.pop("whole.mp4"), "")
        for name, error in found.items():
            self.assertRegex(error, "cut off|damaged", name)
        self.assertIn("This video is cut off", found["cut.mp4"])

    def test_random_damage_never_escapes(self):
        """A fixed set of random damage. Errors are fine, as long as they're the kind that's reported."""
        rng, home = random.Random(4), self.root / "fuzz"
        home.mkdir()
        makers = {"jpg": samples.jpeg(exif=exif_for(gps=True)), "dng": samples.dng((1200, 800)), "cr3": samples.cr3(), "orf": samples.other_raw(b"IIRO"), "raf": samples.raf()}
        for ending in ("png", "webp", "heic", "avif", "gif"):
            corners((120, 80)).save(home / f"x.{ending}")
            makers[ending] = (home / f"x.{ending}").read_bytes()
        for ending, data in makers.items():
            for n in range(12):
                b = bytearray(data)
                for _ in range(rng.choice((1, 4, 30))):
                    b[rng.randrange(min(len(b), rng.choice((200, 2000, len(b)))))] = rng.randrange(256)
                p = home / f"{n}.{ending}"
                p.write_bytes(b)
                try:
                    files.read_exif(p)
                    with mock.patch("media.helper.run", side_effect=UserError("not here")), files.open_photo(p, 3000) as im:
                        files.to_srgb(im)
                except Exception as e:
                    self.assertTrue(analysis.problem(e), (p.name, e))

    def test_a_reader_that_crashes_or_hangs(self):
        p = samples.clip(self.root / "a.mkv")
        with mock.patch("media.video.PATIENCE", .01), self.assertRaisesRegex(UserError, "too long"):
            video.read(p, self.root, 2)
        with mock.patch("sys.executable", "/usr/bin/false"), self.assertRaisesRegex(UserError, "damaged"):
            video.ffmpeg("video", p, self.root, 2)


class ImportTest(SorterTest):
    def test_everything_thats_left_out_is_listed_with_the_reason(self):
        home = self.root / "in"
        write_jpeg(home / "ok.jpg", 1)
        for name, data in (("notes.txt", b"hi"), ("empty.jpg", b""), ("DCIM/M0001.THM", b"\xff\xd8\xff"), ("Album/old.jpg", b"x"), ("Fotos.photoslibrary/a.jpg", b"x"), (".trashed-1-a.jpg", b"x"),
                           ("alone.AAE", b"x"), (".DS_Store", b"x"), ("._ok.jpg", b"x"), ("Thumbs.db", b"x"), ("weird.xyz", b"x")):
            (home / name).parent.mkdir(parents=True, exist_ok=True)
            (home / name).write_bytes(data)
        result = self.bring_in(Source.FOLDER, home)
        self.assertEqual(result["added"], 1)
        found = {p["file"]: p["problem"] for p in result["problems"]}
        self.assertEqual(set(found), {"notes.txt", "empty.jpg", "M0001.THM", "Album", "Fotos.photoslibrary", ".trashed-1-a.jpg", "alone.AAE", "weird.xyz"})
        self.assertTrue(all(p["left"] and p["problem"] for p in result["problems"]))
        self.assertIn("trash", found[".trashed-1-a.jpg"])
        self.assertEqual(Source.objects.get().skipped, result["problems"])
        # It says so again the next time, because they're still there.
        self.assertEqual(len(self.bring_in(Source.FOLDER, home)["problems"]), 8)

    def test_a_long_list_is_counted_at_the_end(self):
        many = [{"file": f"{i}.txt", "problem": "no", "left": True} for i in range(130)] + [{"file": f"{i}.jpg", "problem": "bad"} for i in range(130)]
        short = importer.shorten(many)
        self.assertEqual(len(short), 100 + 130 + 1)
        self.assertEqual(short[-1], {"file": "30 more", "problem": "no", "left": True, "more": 30})

    def test_wrong_and_unknown_names(self):
        home = self.root / "in"
        write_jpeg(home / "phone.HEIC", 1)
        samples.clip(self.root / "c.mp4").rename(home / "PXL_1.MP")
        samples.clip(self.root / "d.mp4", seconds=2).rename(home / "really.jpg")
        self.assertEqual(self.bring_in(Source.FOLDER, home, analyze=False), {"added": 3, "duplicates": 0, "problems": []})
        self.assertEqual(analysis.analyze(self.trip, quiet)["unreadable"], 0)
        self.assertEqual({m.filename: m.kind for m in Media.objects.all()}, {"phone.HEIC": "photo", "PXL_1.MP": "video", "really.jpg": "video"})
        self.vote(["album"] * 3)
        finish.finish(self.trip, quiet)
        # Google goes by the name, so the copy gets the right one.
        self.assertEqual(sorted(p.name for p in (files.photo_dir(self.trip) / "Album").iterdir()), ["PXL_1.mp4", "phone.jpg", "really.mp4"])

    def test_a_raw_and_another_photo_with_its_name_are_two(self):
        """The rule for Live Photos holds here too: a name is never enough to hide a photo."""
        write_nef(self.card / "A.NEF", 1)
        write_jpeg(self.card / "A.JPG", 2, when=datetime(2026, 5, 9, 8))
        write_nef(self.card / "B.NEF", 3)
        write_jpeg(self.card / "B.JPG", 3)
        write_nef(self.card / "C.NEF", 4)
        corners().save(self.card / "C.JPG")
        self.bring_in()
        self.assertEqual({m.filename: [Path(c).name for c in m.companions] for m in Media.objects.all()}, {"A.NEF": [], "A.JPG": [], "B.NEF": ["B.JPG"], "C.NEF": [], "C.JPG": []})

    def test_edits_travel_with_their_photo(self):
        home = self.root / "in"
        write_jpeg(home / "IMG_1.JPG", 1)
        write_jpeg(home / "IMG_E1.JPG", 2)
        write_nef(home / "D.NEF", 3)
        for name in ("IMG_1.AAE", "D.NEF.xmp"):
            (home / name).write_text("<edit/>")
        self.assertEqual(self.bring_in(Source.FOLDER, home)["problems"], [])
        self.assertEqual({m.filename: [Path(c).name for c in m.companions] for m in Media.objects.all()}, {"IMG_1.JPG": ["IMG_1.AAE"], "IMG_E1.JPG": [], "D.NEF": ["D.xmp"]})

    def test_takeout_lists_what_it_leaves(self):
        z, photo = self.root / "t.zip", write_jpeg(self.root / "a.jpg", 1)
        with zipfile.ZipFile(z, "w") as f:
            f.write(photo, "Takeout/a.jpg")
            f.writestr("Takeout/archive_browser.html", "<html>")
            f.writestr("Takeout/a.jpg.json", "{}")
        result = self.bring_in(Source.TAKEOUT, z)
        self.assertEqual((result["added"], [p["file"] for p in result["problems"]]), (1, ["archive_browser.html"]))

    def test_camera_lists_what_it_leaves(self):
        def stream(command, device, folder, lines=()):
            yield {"total": 1}
            p = Path(folder) / "0"
            p.write_bytes(b"x")
            yield {"key": "DCIM/M1.CTG", "name": "M1.CTG", "size": 1, "path": str(p)}
        with mock.patch("media.helper.stream", stream):
            self.assertEqual([p["file"] for p in self.bring_in(Source.CAMERA, "c")["problems"]], ["M1.CTG"])

    def test_files_without_a_date_use_their_name(self):
        home = self.root / "in"
        home.mkdir()
        corners().save(home / "Screenshot_20260501-101112.png")
        self.bring_in(Source.FOLDER, home, analyze=False)
        analysis.analyze(self.trip, quiet)
        self.assertEqual(Media.objects.get().taken_at, datetime(2026, 5, 1, 10, 11, 12))


class VideoTest(SorterTest):
    def read(self, p):
        out = self.root / "out"
        out.mkdir(exist_ok=True)
        return video.read(p, out, 2)

    def played(self, path=None):
        """The first frame of a video, its codec, and whether it has sound."""
        with av.open(str(path or self.root / "out/play.mp4")) as f:
            frame = next(f.decode(video=0))
            return frame.to_image(), f.streams.video[0].codec_context.name, bool(f.streams.audio), f.duration / 1e6

    def test_what_a_mac_cant_open(self):
        for name, codec, sound in (("a.webm", "libvpx-vp9", "libopus"), ("b.webm", "libvpx", "libopus"), ("c.mkv", "libx264", "aac"), ("d.mp4", "libsvtav1", "aac"), ("e.avi", "mpeg4", None)):
            # VP8 always uses the colors of older video, and an AVI can't say, so players expect them there too.
            found = self.read(samples.clip(self.root / name, codec, sound=sound, color=(1, 1, 5) if name in ("b.webm", "e.avi") else None))
            self.assertEqual((found["width"], found["height"], found["proxy"], len(found["frames"])), (640, 480, True, 2), name)
            self.assertAlmostEqual(found["duration"], 1, delta=.1)
            im, made, heard, seconds = self.played()
            near(self, seen(im), CORNERS, 12)
            self.assertEqual((made, heard), ("h264", bool(sound)))
            self.assertAlmostEqual(seconds, 1, delta=.1)
            with Image.open(found["frames"][0]) as im:
                near(self, seen(files.to_srgb(im)), CORNERS, 12)

    def test_old_phones(self):
        found = self.read(samples.clip(self.root / "a.3gp", "h263", size=(352, 288)))
        self.assertEqual((found["width"], found["proxy"]), (352, True))

    def test_hdr_and_log_look_right_whoever_opens_them(self):
        nits = [0, 20, 100, 203, 600]
        pq = [((3424 / 4096 + 2413 / 128 * (y := (n / 10000) ** (2610 / 16384))) / (1 + 2392 / 128 * y)) ** (2523 / 32) for n in nits]
        light = [0, .02, .18, .9, 5]
        log = [47.28711236 * (v + .05641088) ** 2 if v < .01 else .08550479 * np.log2(v + .00964052) + .69336945 for v in light]
        for name, values, wanted, how in (("a.mov", pq, [0, 88, 186, 233, 255], {"color": (9, 16, 9), "tag": "hvc1"}), ("a.mkv", pq, [0, 88, 186, 233, 255], {"color": (9, 16, 9)}),
                                          ("b.mov", log, [2, 39, 118, 228, 255], {"color": (9, 2, 9), "log": APPLE}), ("c.mov", log, [2, 39, 118, 228, 255], {"color": (9, 2, 9), "log": APPLE2})):
            found = self.read(samples.clip(self.root / name, "libx265", "yuv420p10le", frame=samples.bars(values), **how))
            with Image.open(found["frames"][0]) as im:
                near(self, samples.grays(files.to_srgb(im), 5), wanted, 7)
            near(self, samples.grays(self.played()[0], 5), wanted, 12)

    def test_portrait_is_the_same_both_ways(self):
        p = samples.clip(self.root / "a.mp4", portrait=True)
        turned = [CORNERS[2], CORNERS[0], CORNERS[3], CORNERS[1]]
        ways = [ffmpeg.video(p, self.root, 1)] + ([helper.run("video", p, self.root, 1)[-1]] if MAC else [])
        for found in ways:
            self.assertEqual((found["width"], found["height"]), (480, 640))
            with Image.open(found["frames"][0]) as im:
                near(self, seen(files.to_srgb(im)), turned, 12)
        ffmpeg.video(p, self.root, 1)
        near(self, seen(self.played(self.root / "play.mp4")[0]), turned, 12)

    def test_slow_motion_is_thinned_for_the_preview_only(self):
        p = samples.clip(self.root / "a.mkv", rate=240)
        self.read(p)
        with av.open(str(self.root / "out/play.mp4")) as f:
            self.assertLessEqual(sum(1 for _ in f.decode(video=0)), 62)

    def test_where_and_when_an_android_video_was_made(self):
        home = self.root / "in"
        home.mkdir()
        samples.clip(home / "20260501_100000.mp4", about={"creation_time": "2026-05-01T01:00:01Z"}, place=b"+35.6800+139.7700/")
        samples.clip(home / "b.mkv", about={"creation_time": "2026-05-01T01:00:01Z"})
        samples.clip(home / "20260503_110000.mp4", place=b"+1.5-2.5/")
        self.bring_in(Source.FOLDER, home, analyze=False)
        analysis.analyze(self.trip, quiet)
        first, zero = Media.objects.get(filename="20260501_100000.mp4"), Media.objects.get(filename="20260503_110000.mp4")
        self.assertEqual((first.taken_at, first.latitude, first.longitude), (datetime(2026, 5, 1, 10), 35.68, 139.77))
        self.assertEqual((zero.taken_at, zero.latitude, zero.longitude), (datetime(2026, 5, 3, 11), 1.5, -2.5))
        self.assertEqual(Media.objects.get(filename="b.mkv").taken_at, datetime.fromtimestamp(datetime.fromisoformat("2026-05-01T01:00:01+00:00").timestamp()))

    def test_only_sound(self):
        with av.open(str(self.root / "a.mkv"), "w") as out:
            voice = out.add_stream("aac", rate=48000)
            f = av.AudioFrame.from_ndarray(np.zeros((1, 1024), np.float32), format="fltp", layout="mono")
            f.sample_rate = 48000
            out.mux(voice.encode(f))
            out.mux(voice.encode())
        with self.assertRaisesRegex(UserError, "only sound"):
            self.read(self.root / "a.mkv")


class FinishTest(SorterTest):
    """What Album and Share get, and that no original ever changes."""
    def made(self, choice="album"):
        self.bring_in(Source.FOLDER, self.root / "in", analyze=False)
        self.assertEqual(analysis.analyze(self.trip, quiet)["unreadable"], 0)
        before = {m.path: files.hash_file(m.path) for m in self.trip.media.all()}
        choices.touch(self.trip.id)
        self.vote([choice] * len(before))
        result = finish.finish(self.trip, quiet)
        self.assertEqual(result["problems"], [])
        self.assertEqual({p: files.hash_file(p) for p in before}, before)
        base = files.photo_dir(self.trip)
        return {str(p.relative_to(base)): p for p in base.rglob("*") if p.is_file() and p.parts[-2] not in ("Originals", "Review")}

    def test_album_photos(self):
        home = self.root / "in"
        home.mkdir()
        corners().save(home / "moves.gif", save_all=True, append_images=[corners().rotate(180)], duration=100)
        # A motion photo: a clip after the end of a JPEG.
        clip = samples.clip(self.root / "c.mp4").read_bytes()
        (home / "PXL_1.MP.jpg").write_bytes(samples.jpeg(exif=exif_for(orientation=6)) + clip)
        corners().save(home / "shot.png")
        corners((640, 400)).save(home / "scan.tif")
        corners((660, 400)).save(home / "web.avif", quality=95)
        samples.hdr(home / "sony.HIF", formats.PQ, value=.58)
        found = self.made()
        self.assertEqual(set(found), {"Album/moves.gif", "Album/PXL_1.MP.jpg", "Album/shot.png", "Album/scan.jpg", "Album/web.avif", "Album/sony.jpg"})
        for name in ("moves.gif", "PXL_1.MP.jpg", "shot.png", "web.avif"):
            self.assertEqual(found[f"Album/{name}"].read_bytes(), (home / name).read_bytes())
        with Image.open(found["Album/sony.jpg"]) as im:
            near(self, seen(im), [[232] * 3] * 4, 4)

    def test_shared_photos_are_plain_pictures(self):
        home = self.root / "in"
        home.mkdir()
        (home / "PXL_1.MP.jpg").write_bytes(samples.jpeg() + samples.clip(self.root / "c.mp4").read_bytes())
        shared = {name: p for name, p in self.made("share").items() if name.startswith("Share")}
        self.assertEqual({Path(name).parent.name for name in shared}, {"Feed", "Stories"})
        for p in shared.values():
            self.assertNotIn(b"ftyp", p.read_bytes())
            with Image.open(p) as im:
                self.assertEqual((im.format, getattr(im, "n_frames", 1)), ("JPEG", 1))

    def test_videos(self):
        home = self.root / "in"
        home.mkdir()
        gray = [((3424 / 4096 + 2413 / 128 * (y := .0203 ** (2610 / 16384))) / (1 + 2392 / 128 * y)) ** (2523 / 32)] * 2
        samples.clip(home / "web.webm", "libvpx-vp9", sound="libopus")
        samples.clip(home / "hdr.mov", "libx265", "yuv420p10le", color=(9, 16, 9), tag="hvc1", frame=samples.bars(gray), place=b"+1.5-2.5/")
        samples.clip(home / "log.mov", "prores_ks", "yuv422p10le", color=(9, 2, 9), log=APPLE, frame=samples.bars([.488] * 2))
        samples.clip(home / "edit.mov", "prores_ks", "yuv422p10le", seconds=2)
        samples.clip(home / "plain.mp4", sound="aac")
        found = self.made("share")
        self.assertEqual(set(found), {f"Album/{n}" for n in ("web.mp4", "hdr.mov", "log.mp4", "edit.mp4", "plain.mp4")} | {f"Share/{f}/{n}.mov" for f in ("Reels", "Stories") for n in ("web", "hdr", "log", "edit", "plain")})
        for name in ("hdr.mov", "plain.mp4"):
            self.assertEqual(found[f"Album/{name}"].read_bytes(), (home / name).read_bytes())
        for name, wanted in (("Share/Reels/log.mov", 118), ("Album/log.mp4", 118)):
            with av.open(str(found[name])) as f:
                frame = next(f.decode(video=0))
                self.assertNotIn(int(frame.color_trc), (16, 18))
                near(self, samples.grays(frame.to_image(), 2), [wanted] * 2, 8)
        for name in ("Album/web.mp4", "Album/edit.mp4"):
            with av.open(str(found[name])) as f:
                near(self, seen(next(f.decode(video=0)).to_image()), CORNERS, 14)
                self.assertEqual(bool(f.streams.audio), "edit" not in name)

    def test_a_video_whose_picture_is_in_another_file_isnt_opened(self):
        sent = samples.elsewhere(self.root / "sent.mov", samples.clip(self.root / "private.mov"))
        with self.assertRaises(UserError):
            video.read(sent, self.root, 1)
        with self.assertRaises(UserError):
            video.ffmpeg("video", sent, self.root, 1)

    def test_a_list_of_other_videos_isnt_a_video(self):
        """FFmpeg can open a text file that names videos, and then shows those instead."""
        samples.clip(self.root / "private.mov")
        sent = self.root / "sent.mov"
        sent.write_text("ffconcat version 1.0\nfile private.mov\n")
        for command, last in (("video", 1), ("about", "-")):
            with self.assertRaises(UserError):
                video.ffmpeg(command, sent, self.root, last)

    def test_a_video_that_cant_be_converted_is_reported(self):
        (self.root / "in").mkdir()
        samples.clip(self.root / "in/a.webm", "libvpx-vp9")
        self.bring_in(Source.FOLDER, self.root / "in", analyze=False)
        analysis.analyze(self.trip, quiet)
        self.vote([Vote.ALBUM])
        with mock.patch("media.video.convert", side_effect=UserError("The disk is full")):
            result = finish.finish(self.trip, quiet)
        self.assertEqual(result["problems"], [{"file": "a.webm", "problem": "The disk is full"}])
        self.assertEqual([p for p in (files.photo_dir(self.trip) / "Album").rglob("*")], [])
        self.assertTrue(Path(Media.objects.get().path).exists())
        self.assertFalse(list(settings.CACHE_DIR.glob("still-*")))
