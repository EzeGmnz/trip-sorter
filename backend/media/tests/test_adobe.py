"""Lightroom presets on photos, with a stand-in for Photoshop. What the real one does with the notes was checked by hand (see `preset.py`)."""
import io
import json
import re
import struct
import threading
import time
from pathlib import Path
from unittest import mock
from xml.etree import ElementTree

import numpy as np
from django.conf import settings
from django.test import SimpleTestCase
from PIL import Image

from media import adobe, analysis, files, finish, looks, preset
from media.auth import UserError
from media.models import Lut, Trip
from media.preset import CRS, crs

from .base import SorterTest, quiet, write_jpeg, write_nef
from .test_cube import film, table, text

SUBJECT = '<rdf:li crs:What="Mask/Image" crs:MaskSubType="1" crs:MaskInverted="true" crs:ErrorReason="0"/>'
SKY = SUBJECT.replace('Type="1"', 'Type="2"')
GRADIENT = '<rdf:li crs:What="Mask/Gradient" crs:ZeroX="0.5" crs:ZeroY="0.6" crs:FullX="0.5" crs:FullY="0.1"/>'


def written(name="Mist", settings='crs:Exposure2012="+0.50"', masks=(), head='crs:PresetType="Normal" crs:UUID="A" crs:SupportsAmount="True" crs:Version="19.0" crs:ProcessVersion="15.4"', extra=""):
    parts = "".join(f'<rdf:li><rdf:Description crs:What="Correction" crs:LocalGlow="0.2"><crs:CorrectionMasks><rdf:Seq>{m}</rdf:Seq></crs:CorrectionMasks></rdf:Description></rdf:li>' for m in masks)
    group = f"<crs:MaskGroupBasedCorrections><rdf:Seq>{parts}</rdf:Seq></crs:MaskGroupBasedCorrections>" if masks else ""
    return (f'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description rdf:about="" xmlns:crs="{CRS}" {head} {settings}>'
            f'<crs:Name><rdf:Alt><rdf:li xml:lang="x-default">{name}</rdf:li></rdf:Alt></crs:Name>{extra}{group}</rdf:Description></rdf:RDF></x:xmpmeta>').encode()


class PresetTest(SimpleTestCase):
    def test_reading(self):
        p = preset.read(written(masks=[SUBJECT, GRADIENT], extra="<crs:Texture>+5</crs:Texture>"))
        self.assertEqual((p.name, p.settings, p.finds, p.rest), ("Mist", {"Exposure2012": "+0.50", "Texture": "+5"}, True, True))
        self.assertFalse(preset.read(written(settings='crs:Glow="0" crs:GlowSpread="60"', masks=[SUBJECT])).rest)
        self.assertTrue(preset.read(written(settings='crs:Glow="0"', masks=[SUBJECT, GRADIENT])).rest)
        self.assertTrue(preset.read(written(settings='crs:Glow="9"', masks=[SUBJECT])).rest)

    def test_what_it_cant_use_is_refused_and_not_left_out(self):
        for data, why in (
            (b"hello", "isn't a Lightroom preset"), (b"\xff\xfe\x00", "isn't a Lightroom preset"), (written()[:-30], "damaged"),
            (b'<!DOCTYPE x [<!ENTITY a "b">]>' + written(), "isn't a Lightroom preset"), (written(head=""), "edits of one photo"), (written(head='crs:PresetType="Look"'), "profile"),
            (written(settings=""), "doesn't change anything"), (written(settings='crs:CropTop="0.1"'), "crops"), (written(settings='crs:PerspectiveUpright="1"'), "straightens"),
            (written(head='crs:PresetType="Normal" crs:RequiresRGBTables="True"'), "profile that isn't in the file"), (written(settings='crs:Glow="x"'), "damaged"),
            (written(masks=[SKY]), "find the sky"), (written(masks=['<rdf:li crs:What="Mask/Paint"/>']), "kind of mask"), (written(masks=[GRADIENT.replace("0.6", "up")]), "damaged"),
            (b" " * (preset.MOST_BYTES + 1), "too large")):
            with self.subTest(why), self.assertRaisesRegex(preset.Broken, why):
                preset.read(data)

    def test_gradients_follow_how_the_photo_was_held(self):
        p = preset.read(written(masks=[GRADIENT]))
        for o in range(1, 9):
            # A mark on the sensor where the note puts the end of the gradient has to be at the top once it's turned.
            m = next(m for m in ElementTree.fromstring(preset.notes(p, o)[0]).iter() if m.get(crs("What")) == "Mask/Gradient")
            a = np.zeros((40, 60), np.uint8)
            x, y = float(m.get(crs("FullX"))), float(m.get(crs("FullY")))
            a[max(0, int(y * 40) - 2):int(y * 40) + 3, max(0, int(x * 60) - 2):int(x * 60) + 3] = 255
            im = files.rotated(Image.fromarray(a), o)
            ys, xs = np.nonzero(np.asarray(im))
            self.assertAlmostEqual(xs.mean() / im.width, .5, delta=.04, msg=o)
            self.assertAlmostEqual(ys.mean() / im.height, .1, delta=.04, msg=o)

    def test_the_mask_is_where_the_notes_say(self):
        p, mask = preset.read(written(masks=[SUBJECT, SUBJECT])), np.zeros((20, 30), np.uint8)
        mask[5:9, 7:11] = 255
        xmp, acr = preset.notes(p, 1, mask)
        used = [m for m in ElementTree.fromstring(xmp).iter() if m.get(crs("What")) == "Mask/Image"]
        self.assertEqual({m.get(crs("FullMaskSize")) for m in used}, {"30,20"})
        self.assertEqual({m.get(crs("WholeImageArea")) for m in used}, {f"0/1,0/1,{20 << 15}/32768,{30 << 15}/32768"})
        n, = struct.unpack_from("<I", acr, 12)
        size, at = struct.unpack_from("<QQ", acr, 36)
        self.assertEqual((acr[:4], n, at, at + size), (b"ACR\0", 1, 52, len(acr)))
        self.assertEqual({m.get(crs("MaskDigest")) for m in used}, {acr[20:36].hex().upper()})
        self.assertEqual(acr[20:36], preset.hashlib.md5(acr[at:]).digest())
        with Image.open(io.BytesIO(acr[at + 16:])) as im:
            np.testing.assert_array_equal(np.asarray(im), mask)

    def test_without_a_person_only_the_rest_is_noted(self):
        p = preset.read(written(masks=[SUBJECT, GRADIENT]))
        xmp, acr = preset.notes(p, 1)
        self.assertIsNone(acr)
        self.assertEqual([m.get(crs("What")) for m in ElementTree.fromstring(xmp).iter() if "Mask/" in m.get(crs("What"), "")], ["Mask/Gradient"])
        self.assertEqual(len(p.masks()), 2)


class Photoshop:
    """Turns a photo's green down, and notes what it was given."""

    def __init__(self):
        self.pid, self.given, self.closed, self.answer, self.shape = None, [], 0, "DONE", None

    def run(self, script):
        self.pid = self.pid or 77
        if isinstance(self.answer, Exception):
            raise self.answer
        photo, out = (Path(json.loads(s)) for s in re.findall(r'new File\((".*?")\)', script))
        self.given.append((photo, {p.suffix: p.read_bytes() for p in photo.parent.glob("photo.*")}))
        if self.answer != "DONE":
            return self.answer
        with files.open_photo(photo) as im:
            size = self.shape or (round(im.width * 1.024), round(im.height * 1.024))
            a = np.asarray(im.convert("RGB").resize(size), np.float32) * [1, .5, 1]
        Image.fromarray(a.astype(np.uint8)).save(out, "JPEG", quality=95, icc_profile=files.srgb_profile())
        return "DONE"

    def close(self):
        self.closed += 1
        self.pid = None


class AdobeTest(SorterTest):
    def setUp(self):
        super().setUp()
        self.base, self.shop, self.people = files.photo_dir(self.trip), Photoshop(), True
        for p in (mock.patch("media.system.photoshop", side_effect=self.shop.run), mock.patch("media.system.photoshop_runs", side_effect=lambda: self.shop.pid),
                  mock.patch("media.system.close_photoshop", side_effect=self.shop.close), mock.patch("media.adobe.helper.run", side_effect=self.see)):
            p.start()
            self.addCleanup(p.stop)

    def see(self, command, source, folder):
        """Says a person is on the left of the photo as it's seen, and something else on the right."""
        self.assertEqual(command, "person")
        with Image.open(source) as im:
            a = np.zeros((im.height, im.width), np.uint8)
        b = a.copy()
        a[:, :a.shape[1] // 3], b[:, -a.shape[1] // 3:] = 255, 255
        Image.fromarray(a if self.people else a * 0).resize((64, 48)).save(folder / "people.png")
        for i, one in enumerate((a, b)):
            Image.fromarray(one).save(folder / f"thing{i}.png")
        return [{"things": 2}]

    def add(self, name="Mist.xmp", **how):
        p = settings.WORKSPACE / "Travel Looks" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(written(Path(name).stem, **how))
        return looks.add(p)

    def album(self, votes=("share", "album")):
        self.photos(len(votes))
        self.bring_in()
        self.vote(votes)

    def fresh(self):
        self.trip = Trip.objects.get()
        return self.trip

    def finish(self):
        result = finish.finish(self.fresh(), quiet)
        self.assertEqual(result["problems"], [])
        return result

    def made(self):
        return {str(p.relative_to(self.base)): files.hash_file(p) for top in ("Album", "Share") for p in (self.base / top).rglob("*") if p.is_file()}

    def green(self, path):
        """How green a picture is next to the original, which has 1."""
        with Image.open(path) as im:
            r, g, b = np.asarray(im.convert("RGB"), np.float32).reshape(-1, 3).mean(0)
        return g / (r + b) * 2


class LoadTest(AdobeTest):
    def test_presets_are_found_next_to_cubes_but_not_the_edits_of_photos(self):
        folder = settings.WORKSPACE / "Travel Looks"
        folder.mkdir(parents=True)
        (folder / "Mist v2.xmp").write_bytes(written("Background Mist"))
        (folder / "DSC_1.xmp").write_bytes(written(head=""))
        self.assertEqual([f["file"] for f in looks.nearby()], ["Mist v2.xmp"])
        n, problems = looks.add_all(folder)
        lut = Lut.objects.get()
        self.assertEqual((n, problems, lut.name, lut.takes, lut.size), (1, [], "Background Mist", "adobe", "Lightroom preset"))
        with self.assertRaisesRegex(UserError, "DSC_1.xmp can't be used. It holds the edits of one photo"):
            looks.add(folder / "DSC_1.xmp")
        with self.assertRaisesRegex(UserError, "only goes on RAW"):
            looks.correct(lut, "srgb")
        self.assertEqual([p.name for p in looks.folder().iterdir()], [f"{lut.sha256}.xmp"])

    def test_only_raw_photos_from_a_nikon(self):
        write_nef(self.card / "DCIM/A.NEF", 1)
        write_jpeg(self.card / "DCIM/B.JPG", 2)
        self.bring_in()
        lut = self.add()
        looks.choose(self.trip, lut, 100)
        self.assertEqual({m.filename: bool(looks.used(m)) for m in self.fresh().media.all()}, {"A.NEF": True, "B.JPG": False})
        with self.assertRaisesRegex(UserError, "RAW photos from a Nikon"):
            looks.choose(self.trip, lut, 100, [self.trip.media.get(filename="B.JPG").id])

    def test_one_that_corrects_the_lens_is_all_or_nothing(self):
        self.album()
        lut = self.add(settings='crs:LensProfileEnable="1"')
        self.assertEqual(lut.takes, "adobelens")
        looks.choose(self.trip, lut, 60)
        self.assertEqual(looks.used(self.fresh().media.first())[1], 100)
        looks.choose(self.trip, lut, 0)
        self.assertIsNone(looks.used(self.fresh().media.first()))

    def test_removing_one_takes_its_pictures_along(self):
        self.album()
        lut, other, m = self.add(), self.add("Gold.xmp"), self.trip.media.first()
        for one in (lut, other):
            adobe.develop(m, one, looks.open_look(one))
        looks.remove(lut)
        self.assertEqual(len(list(analysis.folder(m.id).glob("adobe-*"))), 2)
        self.assertEqual([p.name for p in looks.folder().iterdir()], [f"{other.sha256}.xmp"])


class DevelopTest(AdobeTest):
    def test_photoshop_only_ever_sees_a_copy(self):
        self.album()
        m = self.trip.media.first()
        before, home = (files.hash_file(m.path), Path(m.path).stat().st_mtime_ns), sorted(p.name for p in Path(m.path).parent.iterdir())
        said = adobe.develop(m, lut := self.add(masks=[SUBJECT]), looks.open_look(lut))
        (photo, given), = self.shop.given
        self.assertEqual(said, {"person": True, "plain": False})
        self.assertTrue(photo.is_relative_to(settings.DATA_DIR / "adobe"))
        self.assertEqual((given.keys(), files.hashlib.sha256(given[".nef"]).hexdigest()), ({".nef", ".xmp", ".acr"}, m.sha256))
        self.assertFalse(photo.parent.exists())
        self.assertEqual((files.hash_file(m.path), Path(m.path).stat().st_mtime_ns), before)
        self.assertEqual(sorted(p.name for p in Path(m.path).parent.iterdir()), home)
        # The second time it's there already.
        adobe.develop(m, lut, looks.open_look(lut))
        self.assertEqual(len(self.shop.given), 1)

    def test_only_the_person_is_in_the_mask_whatever_way_the_photo_was_held(self):
        self.photos(1)
        self.bring_in()
        m = self.trip.media.get()
        for o in (1, 3, 6, 8):
            m.orientation = o
            analysis.write_views(m)
            (settings.DATA_DIR / "adobe").mkdir(exist_ok=True)
            with adobe.tempfile.TemporaryDirectory(dir=settings.DATA_DIR / "adobe") as d:
                mask = adobe.find_person(m, Path(d))
            self.assertEqual(mask.shape, (1920, 2880))
            seen = np.asarray(files.rotated(Image.fromarray(mask), o))
            third = seen.shape[1] // 3
            self.assertEqual((seen[:, :third - 60].min(), seen[:, third + 60:].max()), (255, 0), o)

    def test_nobody_in_the_photo(self):
        self.album()
        self.people, m = False, self.trip.media.first()
        only, more = self.add(settings='crs:Glow="0"', masks=[SUBJECT]), self.add("More.xmp", masks=[SUBJECT])
        self.assertEqual(adobe.develop(m, only, looks.open_look(only)), {"person": False, "plain": True})
        self.assertEqual(self.shop.given, [])
        self.assertEqual(adobe.develop(m, more, looks.open_look(more)), {"person": False, "plain": False})
        self.assertNotIn(".acr", self.shop.given[0][1])

    def test_when_photoshop_cant(self):
        self.album()
        m, lut = self.trip.media.first(), self.add()
        for answer, shape, why in ((UserError("isn't on this Mac"), None, "isn't on this Mac"), ("BUSY", None, "Save and close it there"), ("What?", None, "doesn't know: What"), ("DONE", (300, 300), "another shape")):
            self.shop.answer, self.shop.shape = answer, shape
            with self.assertRaisesRegex(UserError, why):
                adobe.develop(m, lut, looks.open_look(lut))
            self.assertIsNone(adobe.about(m, lut))
        self.shop.shape = None
        with mock.patch("media.system.photoshop", return_value="DONE"), self.assertRaisesRegex(UserError, "didn't make a picture"):
            adobe.develop(m, lut, looks.open_look(lut))
        Path(m.path).write_bytes(Path(m.path).read_bytes() + b"x")
        with self.assertRaisesRegex(UserError, "isn't the file that was imported"):
            adobe.develop(m, lut, looks.open_look(lut))
        self.assertEqual(list(analysis.folder(m.id).glob("adobe-*")), [])
        self.assertEqual(list((settings.DATA_DIR / "adobe").glob("photo-*")), [])

    def test_two_at_once_take_turns(self):
        self.album()
        lut, media, at_once, most = self.add(), list(self.trip.media.all()), [], []
        look = looks.open_look(lut)

        def slow(script):
            at_once.append(1)
            most.append(len(at_once))
            time.sleep(.05)
            at_once.pop()
            return self.shop.run(script)
        with mock.patch("media.system.photoshop", side_effect=slow):
            threads = [threading.Thread(target=adobe.develop, args=(m, lut, look)) for m in media * 2]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(most, [1, 1])

    def test_it_closes_only_what_it_opened(self):
        self.album()
        lut, (a, b) = self.add(), self.trip.media.all()
        look, mark = looks.open_look(lut), settings.DATA_DIR / "adobe/opened"
        self.shop.pid = 5
        adobe.develop(a, lut, look)
        self.assertFalse(mark.exists())
        self.shop.pid = None
        adobe.develop(b, lut, look)
        adobe.rest()
        self.assertEqual(self.shop.closed, 0)
        old = time.time() - adobe.REST - 1
        files.os.utime(mark, (old, old))
        adobe.rest()
        self.assertEqual((self.shop.closed, mark.exists()), (1, False))
        # Closed by the owner meanwhile, and opened again for something else.
        mark.write_text("77")
        files.os.utime(mark, (old, old))
        self.shop.pid = 80
        adobe.rest()
        self.assertEqual((self.shop.closed, mark.exists()), (1, False))


class FinishTest(AdobeTest):
    def test_the_copies_get_the_preset_at_their_own_size(self):
        self.album()
        originals = {m.path: files.hash_file(m.path) for m in self.trip.media.all()}
        self.finish()
        plain = self.green(self.base / "Album/DSC_0000.jpg")
        looks.choose(self.trip, self.add(), 100)
        self.assertEqual(self.finish()["nobody"], [])
        for name in ("Album/DSC_0000.jpg", "Album/DSC_0001.jpg", "Share/Feed/DSC_0000.jpg"):
            self.assertAlmostEqual(self.green(self.base / name) / plain, .5, delta=.03, msg=name)
        with Image.open(self.base / "Album/DSC_0000.jpg") as im:
            self.assertEqual(im.size, (900, 600))
            self.assertEqual(im.getexif()[272], "TEST CAM")
        self.assertEqual(len(self.shop.given), 2)
        self.assertEqual({p: files.hash_file(p) for p in originals}, originals)
        self.assertEqual(list(settings.CACHE_DIR.glob("*/adobe-*-full.jpg")), [])
        # Half of it is half way.
        looks.choose(self.trip, Lut.objects.get(), 50)
        self.finish()
        self.assertAlmostEqual(self.green(self.base / "Album/DSC_0001.jpg") / plain, .75, delta=.03)

    def test_it_can_be_seen_as_large_as_the_photo_without_it(self):
        write_nef(self.card / "DCIM/A.NEF", 1, (2400, 1600))
        self.bring_in()
        p = settings.WORKSPACE / "Travel Looks/Hill_Rec709_G24.cube"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text(table(film)))
        m, lut, sharp = self.trip.media.get(), self.add(), looks.add(p)
        adobe.develop(m, lut, looks.open_look(lut))
        for one in (lut, sharp):
            sizes = []
            for size in ("small", "", "large"):
                with Image.open(io.BytesIO(looks.try_on(m, one, size))) as im:
                    sizes.append(im.width)
            self.assertEqual(sizes, [looks.SMALL, analysis.PHONE, analysis.LARGE])

    def test_photos_that_were_held_upright_get_it_too(self):
        """Photoshop gives a picture back the way the sensor lies, so its shape is that of the file and not of what's seen."""
        self.album(("share", "album", "album", "album"))
        for m, o in zip(self.trip.media.all(), (6, 8, 3, 1)):
            m.orientation = o
            m.save()
            analysis.write_views(m)
        self.finish()

        def seen():
            out = {}
            for p in sorted((self.base / "Album").glob("*.jpg")):
                with Image.open(p) as im:
                    out[p.name] = im.size, np.asarray(im.convert("RGB").resize((60, 60), Image.Resampling.BOX), np.float32)
            return out
        plain = seen()
        self.assertEqual([size for size, _ in plain.values()], [(600, 900), (600, 900), (900, 600), (900, 600)])
        looks.choose(self.trip, self.add(), 100)
        self.finish()
        for name, (size, a) in seen().items():
            was, b = plain[name]
            self.assertEqual(size, was)
            # The same picture the same way up, with half of the green.
            self.assertLess(np.abs(a - b * [1, .5, 1]).mean(), 3, name)
            self.assertGreater(np.abs(a - b[::-1, ::-1] * [1, .5, 1]).mean(), 8, name)

    def test_only_what_changed_is_asked_for_again(self):
        self.album(("share", "album", "album"))
        lut = self.add()
        looks.choose(self.trip, lut, 100)
        self.finish()
        before = self.made()
        self.finish()
        self.assertEqual((len(self.shop.given), self.made()), (3, before))
        self.vote(("share", "share", "album"))
        self.finish()
        self.assertEqual(len(self.shop.given), 4)
        self.assertIn("Share/Feed/DSC_0001.jpg", self.made())
        # An edited file stays.
        Image.new("RGB", (30, 20), "red").save(edited := self.base / "Share/Feed/DSC_0000.jpg")
        mine = files.hash_file(edited)
        self.finish()
        self.assertEqual((len(self.shop.given), files.hash_file(edited)), (4, mine))

    def test_nothing_changes_when_photoshop_isnt_there(self):
        self.album()
        self.finish()
        before = self.made()
        looks.choose(self.trip, self.add(), 100)
        for answer in (UserError("Lightroom presets need Photoshop, and it isn't on this Mac."), "BUSY"):
            self.shop.answer = answer
            with self.assertRaisesRegex(UserError, "Photoshop"):
                finish.finish(self.fresh(), quiet)
            self.assertEqual(self.made(), before)
            self.assertTrue(self.fresh().finished_at)
        self.shop.answer = "DONE"
        self.finish()
        self.assertNotEqual(self.made(), before)

    def test_it_goes_on_where_it_was_interrupted(self):
        self.album(("album",) * 3)
        looks.choose(self.trip, self.add(), 100)
        one = self.shop.run

        def closed(script):
            if len(self.shop.given) == 2:
                raise UserError("Photoshop was closed. Try again.")
            return one(script)
        with mock.patch("media.system.photoshop", side_effect=closed), self.assertRaisesRegex(UserError, "was closed"):
            finish.finish(self.fresh(), quiet)
        self.assertFalse((self.base / "Album").exists())
        self.finish()
        self.assertEqual(len(self.shop.given), 3)

    def test_nobody_is_said_and_the_photo_stays_as_it_is(self):
        self.album()
        self.finish()
        before = self.made()
        self.people = False
        looks.choose(self.trip, self.add(settings='crs:Glow="0"', masks=[SUBJECT]), 100)
        self.assertEqual(self.finish()["nobody"], ["DSC_0000.NEF", "DSC_0001.NEF"])
        self.assertEqual((self.shop.given, self.made()), ([], before))

    def test_a_preset_picked_while_the_folders_are_made(self):
        self.album()
        lut, first = self.add(), self.trip.media.first()

        def late(*args):
            looks.choose(self.trip, lut, 100, [first.id])
            return real(*args)
        real = finish.undo.workshop
        with mock.patch("media.finish.undo.workshop", side_effect=late):
            self.finish()
        self.assertAlmostEqual(self.green(self.base / "Album/DSC_0000.jpg") / self.green(analysis.folder(first.id) / "view.jpg"), .5, delta=.05)

    def test_a_story_with_several_photos(self):
        self.album(("share", "share"))
        a, b = self.trip.media.values_list("id", flat=True)
        from media.models import Arrangement
        Arrangement.objects.create(trip=self.trip, posts=[], stories=[{"photos": [a, b], "layout": "rows-1-1", "lines": None, "gap": 0}], crops={})
        looks.choose(self.trip, self.add(), 100)
        self.finish()
        before = self.made()
        self.assertEqual(len([n for n in before if n.startswith("Share/Stories")]), 1)
        self.finish()
        self.assertEqual((len(self.shop.given), self.made()), (2, before))


class ApiTest(AdobeTest):
    def test_trying_one_on(self):
        self.album()
        lut, m = self.add(masks=[SUBJECT]), self.trip.media.first()
        self.sign_in()
        url = f"/files/{m.id}/look-{lut.id}"
        # Never the plain photo as if it had the preset.
        r = self.client.get(url)
        self.assertEqual((r.status_code, r.headers["Cache-Control"]), (404, "no-store"))
        self.shop.answer = "BUSY"
        r = self.post(f"/api/media/{m.id}/develop", {"look": lut.id})
        self.assertEqual(r.status_code, 400)
        self.assertIn("Save and close it there", r.json()["error"])
        self.shop.answer = "DONE"
        self.assertEqual(self.post(f"/api/media/{m.id}/develop", {"look": lut.id}).json(), {"person": True, "plain": False})
        sizes = {}
        for small in ("", "-small"):
            plain, made = (self.client.get(f"/files/{m.id}/look-{i}{small}") for i in (0, lut.id))
            greens = [self.green(files.io.BytesIO(x.content)) for x in (plain, made)]
            self.assertAlmostEqual(greens[1] / greens[0], .5, delta=.05)
            with Image.open(files.io.BytesIO(plain.content)) as a, Image.open(files.io.BytesIO(made.content)) as b:
                self.assertEqual(a.size, b.size)
                sizes[small] = a.size
        self.assertNotEqual(sizes[""], sizes["-small"])
        self.assertEqual(self.post(f"/api/media/{m.id}/develop", {"look": 999}).status_code, 404)
        self.sign_in(self.friend)
        self.assertEqual(self.post(f"/api/media/{m.id}/develop", {"look": lut.id}).status_code, 403)


class MacTest(SimpleTestCase):
    def test_what_the_mac_says_in_words_that_help(self):
        from media.system import mac
        for said, why in (("execution error: Not authorised to send Apple events to Adobe Photoshop. (-1743)", "Automation"), ("execution error: No se puede obtener. (-1728)", "isn't on this Mac"),
                          ("execution error: AppleEvent timed out. (-1712)", "may be asking something"), ("execution error: got an error: Connection is invalid. (-609)", "was closed"),
                          ("execution error: General Photoshop error occurred.\nLine: 1\n->   (8800)\n", "couldn't do it. It says: ")):
            with mock.patch("media.system.mac.subprocess.run", return_value=mock.Mock(returncode=1, stderr=said)), self.assertRaisesRegex(UserError, why):
                mac.photoshop("x")
        with mock.patch("media.system.mac.subprocess.run", side_effect=mac.subprocess.TimeoutExpired("osascript", 1)), self.assertRaisesRegex(UserError, "may be asking something"):
            mac.photoshop("x")
        for line, found in (("  77 /Applications/Adobe Photoshop (Beta)/Adobe Photoshop (Beta).app/Contents/MacOS/Adobe Photoshop (Beta)", 77), ("  78 /Applications/Adobe Photoshop 2026/Helper/Contents/MacOS/Adobe Photoshop Helper/x", None)):
            with mock.patch("media.system.mac.subprocess.run", return_value=mock.Mock(stdout=line)):
                self.assertEqual(mac.photoshop_runs(), found)

    def test_a_server_says_it_cant(self):
        from media.system import linux
        with self.assertRaisesRegex(UserError, "only runs on a Mac"):
            linux.photoshop("x")
