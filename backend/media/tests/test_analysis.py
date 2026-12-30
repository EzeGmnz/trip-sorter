import base64
import io
import random
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import cv2
import numpy as np
from django.conf import settings
from PIL import Image

from media import analysis, files, importer, video
from media.models import Group, Media, Source

from . import samples
from .base import SorterTest, picture, write_jpeg, write_nef


class AnalysisTest(SorterTest):
    def test_blur_scores_lower(self):
        sharp, _ = analysis.subject_sharpness(analysis.tile_sharpness(picture(1)), [])
        soft, _ = analysis.subject_sharpness(analysis.tile_sharpness(picture(1, blur=6)), [])
        self.assertLess(soft * 5, sharp)
        self.assertLess(soft, analysis.SOFT)

    def test_a_shaky_hand_shows_although_it_only_blurs_one_way(self):
        for turn in (0, 30, 90, 135):
            along = cv2.warpAffine(np.outer(np.arange(41) == 20, np.hanning(41)).astype(np.float32), cv2.getRotationMatrix2D((20, 20), turn, 1), (41, 41))
            shaken = Image.fromarray(cv2.filter2D(np.asarray(picture(1)), -1, along / along.sum()))
            self.assertLess(analysis.least_sharpness(analysis.tile_sharpness(shaken), []), analysis.SHAKEN, turn)
        for seed in range(4):
            self.assertGreater(analysis.least_sharpness(analysis.tile_sharpness(picture(seed)), []), 5 * analysis.SHAKEN)
        # Nothing to judge by.
        self.assertIsNone(analysis.least_sharpness(analysis.tile_sharpness(Image.new("RGB", (900, 600), "gray")), []))

    def test_a_shaken_photo_is_only_marked_and_keeps_its_number(self):
        for shaken in (False, True):
            im = np.asarray(picture(1))
            im = cv2.filter2D(im, -1, np.hanning(41)[None].astype(np.float32) / 20) if shaken else im
            m = Media(id=1 + shaken, faces=[], focus=[], orientation=1)
            analysis.folder(m.id).mkdir(parents=True, exist_ok=True)
            tiles = analysis.tile_sharpness(Image.fromarray(im))
            np.save(analysis.folder(m.id) / "tiles.npy", tiles)
            analysis.score(m)
            self.assertEqual(m.soft, shaken)
            self.assertEqual(m.sharpness, analysis.subject_sharpness(tiles, [])[0])
            self.assertGreater(m.sharpness, analysis.SOFT)

    def test_photos_from_before_directions_keep_their_hint(self):
        """Their grids only have detail and brightness, and are read again when a photo is turned."""
        for blur in (0, 6):
            m = Media(id=5, faces=[], focus=[], orientation=1)
            analysis.folder(m.id).mkdir(parents=True, exist_ok=True)
            np.save(analysis.folder(m.id) / "tiles.npy", analysis.tile_sharpness(picture(1, blur=blur))[:2])
            analysis.score(m)
            self.assertEqual(m.soft, bool(blur))

    def test_tiny_pictures_have_grids_too(self):
        for size in ((1, 1), (2, 3), (3, 2), (5, 400)):
            tiles = analysis.tile_sharpness(Image.new("RGB", size, "red"))
            self.assertTrue(np.isfinite(tiles).all())

    def test_only_the_subject_has_to_be_sharp(self):
        """Following something with the camera blurs what's behind it on purpose."""
        im, along = np.asarray(picture(1)).copy(), np.hanning(41)[None].astype(np.float32) / 20
        moving = cv2.filter2D(im, -1, along)
        moving[200:400, 300:600] = im[200:400, 300:600]
        tiles = analysis.tile_sharpness(Image.fromarray(moving))
        self.assertGreater(analysis.least_sharpness(tiles, [[1 / 3, 1 / 3, 1 / 3, 1 / 3]]), analysis.SHAKEN)
        self.assertLess(analysis.least_sharpness(tiles, [[0, 0, .25, 1]]), analysis.SHAKEN)

    def test_tiles_are_averaged_the_way_the_limits_were_set(self):
        """The limits for blur were tuned on OpenCV's area resize, so this has to give the same numbers."""
        for shape in ((2000, 3000), (2999, 2003), (240, 24)):
            a = np.random.default_rng(1).random(shape, np.float32) * 255
            same = cv2.resize(a, (analysis.TILES, analysis.TILES), interpolation=cv2.INTER_AREA)
            np.testing.assert_allclose(analysis.tile_means(a), same, rtol=1e-5)

    def test_shrinking_looks_like_it_did(self):
        photo = picture(3, size=(3000, 2000), blur=1)
        for longest in (2048, 520):
            out, same, other = files.shrunk(photo, longest), photo.copy(), photo.copy()
            same.thumbnail((longest, longest), Image.Resampling.LANCZOS)
            other.thumbnail((longest, longest), Image.Resampling.BICUBIC)
            self.assertEqual((out.size, out.mode), (same.size, "RGB"))
            off = [float(np.square(np.asarray(im, np.float32) - np.asarray(same, np.float32)).mean()) for im in (out, other)]
            # Closer to Pillow's Lanczos than its next best is.
            self.assertLess(off[0], off[1])
        self.assertIs(files.shrunk(photo, 3000), photo)
        self.assertEqual(files.shrunk(Image.new("RGB", (900, 2)), 100).size, (100, 1))
        with mock.patch("media.files.ACCELERATE") as broken:
            broken.vImageScale_ARGB8888.return_value = -21771
            self.assertEqual(files.shrunk(photo, 520).size, (520, 347))
        with mock.patch("media.files.ACCELERATE", None):
            self.assertEqual(files.shrunk(photo, 520).size, (520, 347))

    def test_a_photo_is_remembered_by_its_strongest_color(self):
        flat = lambda *rgb: Image.new("RGB", (120, 80), rgb)
        for rgb, hue in (((255, 0, 0), 29), ((0, 160, 0), 142), ((0, 0, 255), 264)):
            self.assertAlmostEqual(analysis.main_color(flat(*rgb))[2], hue, delta=2)
        # More sea than sunset. Their average would be gray.
        both = flat(30, 80, 170)
        both.paste((240, 140, 40), (0, 0, 120, 32))
        _, strength, hue = analysis.main_color(both)
        self.assertGreater(strength, .1)
        self.assertTrue(240 < hue < 275, hue)
        for gray in (0, 128, 255):
            lightness, strength, _ = analysis.main_color(flat(gray, gray, gray))
            self.assertLess(strength, .002)
            self.assertAlmostEqual(lightness, (gray / 255) ** .8, delta=.12)

    def test_photos_from_before_colors_get_theirs_without_being_analyzed_again(self):
        self.photos(3)
        self.bring_in()
        made = list(Media.objects.values_list("id", "color", "version"))
        self.assertTrue(all(len(c) == 3 for _, c, _ in made))
        Media.objects.update(color=None)
        (analysis.folder(made[2][0]) / "thumb.jpg").unlink()
        self.trip.refresh_from_db()
        before = self.trip.revision
        with mock.patch("media.files.open_photo", side_effect=AssertionError("opened an original")), mock.patch("media.helper.stream", side_effect=AssertionError("asked Vision")):
            self.assertFalse(analysis.add_colors())
        for (media_id, color, version), now in zip(made, Media.objects.all()):
            self.assertEqual(now.version, version)
            if media_id == made[2][0]:
                # Without a preview there's nothing to see, and it isn't tried again and again.
                self.assertEqual(now.color, [])
            else:
                self.assertAlmostEqual(now.color[0], color[0], delta=.02)
        self.trip.refresh_from_db()
        self.assertGreater(self.trip.revision, before)
        analysis.add_colors()
        self.trip.refresh_from_db()
        self.assertEqual(self.trip.revision, before + 1)

    def test_a_color_is_not_put_on_a_preview_that_changed_meanwhile(self):
        self.photos(1)
        self.bring_in()
        Media.objects.update(color=None)
        save = analysis.transaction.atomic
        with mock.patch("media.analysis.transaction.atomic", side_effect=lambda: Media.objects.update(version=9) and save()):
            analysis.add_colors()
        self.assertIsNone(Media.objects.get().color)

    def test_boxes_turn_and_return(self):
        b = [.1, .2, .3, .15]
        for o in (1, 3, 6, 8):
            np.testing.assert_allclose(analysis.unturn_box(analysis.turn_box(b, o), o), b, atol=1e-9)

    def test_box_turns_the_same_way_as_the_photo(self):
        im = Image.new("L", (300, 200))
        im.paste(255, (30, 40, 120, 70))
        for o in (3, 6, 8):
            shown = files.rotated(im, o)
            l, t, r, b = shown.getbbox()
            np.testing.assert_allclose(analysis.turn_box([.1, .2, .3, .15], o), [l / shown.width, t / shown.height, (r - l) / shown.width, (b - t) / shown.height], atol=.01)

    def settle(self, rows, gap=timedelta(seconds=5)):
        ms = [SimpleNamespace(orientation=0, orientation_source="", taken_at=datetime(2026, 5, 1, 10) + i * gap) for i in range(len(rows))]
        analysis.settle_orientation([(m, *r) for m, r in zip(ms, rows)])
        return [(m.orientation, m.orientation_source) for m in ms]

    def test_orientation(self):
        face, flat = lambda o: {str(o): [[0, 0, .1, .1, .9]]}, {"1": 1, "8": 1, "6": 1}
        self.assertEqual(self.settle([(face(1), flat, None, None), ({}, flat, None, None), (face(1), flat, None, None)]),
                         [(1, "detected"), (1, "guessed"), (1, "detected")])
        clear = {"1": 1, "8": .3, "6": .3}
        self.assertEqual(self.settle([(face(1), flat, None, None), ({}, clear, None, None), (face(1), flat, None, None)])[1], (1, "likely"))
        misleading = {"1": .1, "8": 1, "6": .1}
        self.assertEqual(self.settle([({}, misleading, None, 1)] * 3)[1], (0, ""))  # Left as the sidecar had it
        self.assertEqual(self.settle([(face(8), flat, None, 1)]), [(8, "guessed")])  # The face wins, but it's worth a check
        self.assertEqual(self.settle([(face(8), flat, 1, None)])[0][0], 0)

    def test_photos_far_apart_do_not_decide_each_other(self):
        flat = {"1": 1, "8": 1, "6": 1}
        rows = [({"1": [[0, 0, .1, .1, .9]]}, flat, None, None), ({}, flat, None, None)]
        self.assertEqual(self.settle(rows)[1][0], 1)
        self.assertEqual(self.settle(rows, timedelta(hours=5))[1], (8, "guessed"))

    def test_rotating_leaves_changes_made_meanwhile(self):
        """Finishing can move a file while its preview is being turned. Losing the new path would lose the photo."""
        write_nef(self.card / "a.NEF")
        self.bring_in()
        m = Media.objects.get()
        Media.objects.update(path="/moved", state=Media.REJECTED)
        analysis.rotate([m], 1)
        m.refresh_from_db()
        self.assertEqual((m.path, m.state, m.orientation), ("/moved", Media.REJECTED, 6))

    def test_a_full_photo_is_never_served_half_written(self):
        write_nef(self.card / "a.NEF")
        self.bring_in()
        m = Media.objects.get()
        with mock.patch("media.analysis.os.replace", side_effect=OSError), self.assertRaises(OSError):
            analysis.full_image(m)
        self.assertEqual(list(analysis.folder(m.id).glob("full-*")), [])
        self.assertTrue(analysis.full_image(m).exists())

    def test_rotating_updates_preview_and_faces(self):
        write_nef(self.card / "a.NEF")
        self.bring_in()
        m = Media.objects.get()
        m.faces = [[.1, .2, .3, .15]]
        analysis.rotate([m], 3)
        with Image.open(settings.CACHE_DIR / str(m.id) / "view.jpg") as im:
            self.assertGreater(im.height, im.width)
        np.testing.assert_allclose(m.faces[0], [.2, .6, .15, .3])
        self.assertEqual(m.version, 1)

    def test_groups(self):
        source = Source.objects.create(trip=self.trip, kind="folder", label="x", location="x")
        base, start = np.zeros(8, np.float32), datetime(2026, 5, 1, 10)
        for i, (seconds, offset) in enumerate([(0, 0), (2, .5), (60, .3), (90, 1.5), (4000, 0)]):
            v = base.copy()
            v[0] = offset
            Media.objects.create(trip=self.trip, source=source, filename=f"{i}.jpg", path=f"{i}", sha256=str(i), analyzed=True,
                                 taken_at=start + timedelta(seconds=seconds), fingerprint=v.tobytes())
        analysis.regroup(self.trip)
        g = Group.objects.get()
        self.assertEqual([m.filename for m in g.media.all()], ["0.jpg", "1.jpg", "2.jpg"])
        Group.objects.update(resolved=True)
        analysis.regroup(self.trip)
        self.assertTrue(Group.objects.get().resolved)
        # One is gone for good. The rest were already chosen between.
        Media.objects.filter(filename="1.jpg").update(state=Media.TRASHED)
        analysis.regroup(self.trip)
        self.assertEqual((Group.objects.get().media.count(), Group.objects.get().resolved), (2, True))
        # One that wasn't there before needs a look.
        Media.objects.filter(filename="1.jpg").update(state=Media.ACTIVE)
        analysis.regroup(self.trip)
        self.assertFalse(Group.objects.get().resolved)

    def test_heic_opens_upright(self):
        from .base import exif_for
        p = self.root / "h/a.heic"
        p.parent.mkdir()
        picture(1).save(p, exif=exif_for(orientation=6))
        self.bring_in(Source.FOLDER, p.parent)
        m = Media.objects.get()
        self.assertEqual((m.orientation, m.width > 0, m.taken_at.year), (1, True, 2026))

    def test_one_bad_file_does_not_stop_the_rest(self):
        self.photos(2)
        (self.card / "DCIM/bad.NEF").write_bytes(b"not a photo")
        self.bring_in(analyze=False)
        with mock.patch("media.helper.stream", return_value=iter([])):
            result = analysis.analyze(self.trip, lambda *a: None)
        self.assertEqual(result, {"analyzed": 2, "unreadable": 1, "live": 0})
        self.assertTrue(Media.objects.get(filename="bad.NEF").error)

    def test_every_way_a_camera_can_tag_a_photo_shows_upright(self):
        """Phones tag photos upside down, and front cameras tag them mirrored."""
        upright = picture(5, (300, 200))
        undo = {2: 0, 3: 3, 4: 1, 5: 5, 6: 2, 7: 6, 8: 4}
        box = [.1, .2, .3, .15]
        for o in range(1, 9):
            with self.subTest(o=o):
                stored = upright.transpose(Image.Transpose(undo[o])) if o in undo else upright
                shown = files.rotated(stored, o)
                np.testing.assert_array_equal(np.asarray(shown), np.asarray(upright))
                self.assertEqual(files.sideways(o), shown.width != stored.width)
                mark = Image.new("L", (300, 200))
                mark.paste(255, (30, 40, 120, 70))
                l, t, r, b = files.rotated(mark, o).getbbox()
                w, h = files.rotated(mark, o).size
                np.testing.assert_allclose(analysis.turn_box(box, o), [l / w, t / h, (r - l) / w, (b - t) / h], atol=.01)
                np.testing.assert_allclose(analysis.unturn_box(analysis.turn_box(box, o), o), box, atol=1e-9)
                right = files.rotated(shown, 6)
                np.testing.assert_array_equal(np.asarray(files.rotated(stored, analysis.turned(o, 1))), np.asarray(right))
                self.assertEqual(analysis.turned(analysis.turned(o, 1), 3), o)

    def test_a_nonsense_rotation_is_ignored(self):
        write_jpeg(self.root / "p/a.jpg", orientation=9)
        self.bring_in(Source.FOLDER, self.root / "p")
        self.assertEqual(Media.objects.get().orientation, 1)

    def test_faces_are_looked_for_the_way_the_camera_says(self):
        write_jpeg(self.root / "p/a.jpg", 1, orientation=3)
        write_nef(self.root / "p/b.NEF", 2)
        self.bring_in(Source.FOLDER, self.root / "p", analyze=False)
        asked = []

        def stream(command, lines=()):
            for line in lines:
                way, path = line.split("\t")
                asked.append(way)
                yield {"path": path, "faces": {"3": [[.1, .1, .2, .2, .9]]} if way == "3" else {}, "scene": {}}
        with mock.patch("media.helper.stream", stream):
            analysis.analyze(self.trip, lambda *a: None)
        self.assertEqual(sorted(asked), ["0", "3"])
        self.assertEqual(Media.objects.get(filename="a.jpg").faces, [[.1, .1, .2, .2]])

    def test_a_file_that_could_not_be_opened_is_tried_again(self):
        """A drive that was unplugged while previews were made shouldn't lose its photos for good."""
        self.photos(1)
        self.bring_in(analyze=False)
        m = Media.objects.get()
        Path(m.path).rename(self.root / "away")
        with mock.patch("media.helper.stream", return_value=iter([])):
            analysis.analyze(self.trip, lambda *a: None)
            m.refresh_from_db()
            self.assertIn("isn't where it was", m.error)
            (self.root / "away").rename(m.path)
            self.assertEqual(analysis.analyze(self.trip, lambda *a: None), {"analyzed": 1, "unreadable": 0, "live": 0})
        m.refresh_from_db()
        self.assertEqual((m.error, m.width), ("", 900))

    def test_a_set_keeps_its_number_until_its_photos_change(self):
        """Someone may be choosing between them while more photos come in."""
        source = Source.objects.create(trip=self.trip, kind="folder", label="x", location="x")

        def shot(name, minute, state=Media.ACTIVE):
            return Media.objects.create(trip=self.trip, source=source, filename=name, path=name, sha256=name, analyzed=True, state=state,
                                        taken_at=datetime(2026, 5, 1, 10, minute), fingerprint=np.zeros(8, np.float32).tobytes())
        for name, minute in (("a", 0), ("b", 0), ("c", 30), ("d", 30)):
            shot(name, minute)
        analysis.regroup(self.trip)
        first, second = [Media.objects.get(filename=n).group_id for n in ("a", "c")]
        Group.objects.filter(id=second).update(resolved=True)
        shot("e", 0)
        analysis.regroup(self.trip)
        self.assertEqual(Media.objects.get(filename="c").group_id, second)
        self.assertTrue(Group.objects.get(id=second).resolved)
        self.assertNotEqual(Media.objects.get(filename="a").group_id, first)
        self.assertEqual(Group.objects.count(), 2)

    def test_a_batch_only_looks_around_its_own_photos(self):
        """An import asks after each batch, so what came before must not make every next one slower. The sets are the same as for the whole trip at once."""
        source, rng = Source.objects.create(trip=self.trip, kind="folder", label="x", location="x"), random.Random(5)
        made, at = [], datetime(2026, 5, 1, 10)
        for i in range(120):
            at += timedelta(seconds=rng.choice([1, 2, 8, 40, 170, 400]))
            made.append(Media(trip=self.trip, source=source, filename=f"{i}.jpg", path=f"{i}", sha256=f"{i}", analyzed=True, taken_at=at, fingerprint=np.array([rng.choice([0, .3, .5, 2])] * 2, np.float32).tobytes()))
        # They come out of order, as from two cameras.
        rng.shuffle(made)

        def sets():
            found = {}
            for i, g in self.trip.media.exclude(group=None).values_list("filename", "group"):
                found.setdefault(g, set()).add(i)
            return sorted(map(sorted, found.values()))
        for n in range(0, 120, 12):
            batch = Media.objects.bulk_create(made[n:n + 12])
            analysis.regroup(self.trip, {m.id for m in batch})
            now, numbers = sets(), set(self.trip.groups.values_list("id", flat=True))
            self.assertEqual(analysis.regroup(self.trip), set())
            self.assertEqual((sets(), set(self.trip.groups.values_list("id", flat=True))), (now, numbers))
            self.trip.groups.all().delete()
            analysis.regroup(self.trip)
            self.assertEqual(sets(), now)
        self.assertGreater(len(now), 10)
        late = Media.objects.create(trip=self.trip, source=source, filename="z", path="z", sha256="z", taken_at=at + timedelta(days=1), fingerprint=made[0].fingerprint)
        with mock.patch("media.analysis.distance") as compared:
            self.assertEqual(analysis.regroup(self.trip, {late.id}), set())
        compared.assert_not_called()

    def test_a_set_with_a_hole_stays_whole(self):
        """The shot in the middle went to the Trash, so the others are far apart now. A batch that comes near one of them can't forget the other."""
        source, prints = Source.objects.create(trip=self.trip, kind="folder", label="x", location="x"), np.zeros(8, np.float32).tobytes()

        def shot(name, second):
            return Media.objects.create(trip=self.trip, source=source, filename=name, path=name, sha256=name, analyzed=True, taken_at=datetime(2026, 5, 1, 10) + timedelta(seconds=second), fingerprint=prints).id
        a, b, _, d, e = [shot(name, second) for name, second in (("a", 0), ("b", 5), ("c", 150), ("d", 300), ("e", 305))]
        analysis.regroup(self.trip)
        self.assertEqual(Group.objects.get().media.count(), 5)
        Media.objects.filter(filename="c").update(state=Media.TRASHED)
        new = shot("f", 306)
        analysis.regroup(self.trip, {new})
        self.assertEqual(sorted(sorted(g.media.values_list("id", flat=True)) for g in Group.objects.all()), [[a, b], [d, e, new]])

    def test_rejects_stay_in_their_set(self):
        """They can still be chosen after finishing, and undoing brings them back."""
        source = Source.objects.create(trip=self.trip, kind="folder", label="x", location="x")
        for name in "ab":
            Media.objects.create(trip=self.trip, source=source, filename=name, path=name, sha256=name, analyzed=True, taken_at=datetime(2026, 5, 1, 10),
                                 fingerprint=np.zeros(8, np.float32).tobytes())
        analysis.regroup(self.trip)
        Group.objects.update(resolved=True)
        Media.objects.filter(filename="b").update(state=Media.REJECTED)
        analysis.regroup(self.trip)
        self.assertEqual((Group.objects.get().media.count(), Group.objects.get().resolved), (2, True))

    def seen(self, asked=None):
        """Stands in for Apple Vision, and notes which photos were already showing at each request."""
        def stream(command, lines=()):
            if asked is not None:
                asked.append(Media.objects.filter(analyzed=True).count())
            for line in lines:
                yield {"path": line.split("\t")[1], "faces": {}, "scene": {}, "print": base64.b64encode(np.zeros(8, np.float32).tobytes()).decode()}
        return mock.patch("media.helper.stream", stream)

    def test_the_first_photos_show_while_the_rest_are_made(self):
        self.photos(7)
        self.bring_in(analyze=False)
        asked, told = [], []
        with mock.patch("media.analysis.FIRST", 2), mock.patch("media.analysis.BATCH", 3), self.seen(asked):
            result = analysis.analyze(self.trip, lambda done, total, name: told.append((done, total)))
        self.assertEqual((result["analyzed"], asked), (7, [0, 2, 5]))
        # In the order they were taken, and counted as photos.
        self.assertEqual(told[-1], (7, 7))
        self.assertEqual(told, sorted(told))

    def test_an_interruption_keeps_the_photos_that_were_ready(self):
        self.photos(5)
        self.bring_in(analyze=False)

        def dies(done, total, name):
            if Media.objects.filter(analyzed=True).exists():
                raise KeyboardInterrupt
        with mock.patch("media.analysis.FIRST", 2), self.seen(), self.assertRaises(KeyboardInterrupt):
            analysis.analyze(self.trip, dies)
        self.assertEqual(list(Media.objects.filter(analyzed=True).values_list("filename", flat=True)), ["DSC_0000.NEF", "DSC_0001.NEF"])
        with self.seen():
            self.assertEqual(analysis.analyze(self.trip, lambda *a: None)["analyzed"], 3)

    def test_a_batch_ends_where_there_was_a_pause(self):
        """Shots close in time help each other with rotation and belong in the same sets."""
        start = datetime(2026, 5, 1, 10)
        ms = [SimpleNamespace(taken_at=start + timedelta(minutes=m)) for m in (0, 1, 2, 60, 61, 62, 63, 64, 65)]
        with mock.patch("media.analysis.FIRST", 4), mock.patch("media.analysis.BATCH", 4):
            self.assertEqual([len(b) for b in analysis.batches(ms)], [3, 4, 2])
            self.assertEqual([len(b) for b in analysis.batches([])], [])

    def test_raw_data_that_looks_like_a_jpeg_is_passed_over(self):
        path = write_nef(self.root / "a.NEF")
        # The start of a JPEG 55777 wide, with a precision and a number of colors no JPEG has.
        path.write_bytes(path.read_bytes() + b"\xff\xd8\xff\xc0\x00\x11\x5b\x07\x79\xd9\xe1\x9f" + bytes(40))
        with files.open_photo(path) as im:
            self.assertEqual(im.size, (900, 600))

    def test_photos_show_while_an_import_brings_in_the_rest(self):
        self.photos(9)
        source = Source.objects.create(trip=self.trip, kind=Source.CARD, location=str(self.card), label="Card")
        asked = []
        with mock.patch("media.analysis.FIRST", 2), mock.patch("media.analysis.BATCH", 3), self.seen(asked), ThreadPoolExecutor(2) as pool:
            early = analysis.Early(self.trip, pool)
            self.assertFalse(early.step())
            with mock.patch("media.importer.Importer.attempt", self.stop_after(6)):
                importer.run(source, lambda *a: None)
            self.assertEqual([early.step() for _ in range(3)], [True, True, False])
            ready = Media.objects.filter(analyzed=True)
            self.assertEqual(list(ready.values_list("filename", flat=True)), [f"DSC_{i:04}.NEF" for i in range(5)])
            self.trip.refresh_from_db()
            self.assertEqual({m.changed > 0 for m in ready}, {True})
            importer.run(source, lambda *a: None)
            analysis.STARTED[self.trip.id] = early
            # The one that's waiting for its batch is being opened. On a busy Mac that may not even have started.
            for _, opening in early.waiting:
                opening.result()
            # The rest go on where it stopped, and nothing is made twice.
            opened = []
            real = analysis.prepare
            with mock.patch("media.analysis.prepare", lambda m: opened.append(m.filename) or real(m)):
                result = analysis.analyze(self.trip, lambda *a: None)
        self.assertEqual((result["analyzed"], sorted(opened)), (9, ["DSC_0006.NEF", "DSC_0007.NEF", "DSC_0008.NEF"]))
        self.assertEqual(analysis.STARTED, {})
        self.assertEqual({m.version for m in Media.objects.all()}, {1})

    def stop_after(self, wanted):
        real, seen = importer.Importer.attempt, []

        def attempt(imp, item):
            seen.append(item)
            if len(seen) <= wanted:
                real(imp, item)
        return attempt

    def test_a_broken_file_and_a_clip_wait_for_the_whole_import(self):
        self.photos(5)
        self.bring_in(analyze=False)
        Path(Media.objects.get(filename="DSC_0001.NEF").path).write_bytes(b"not a photo")
        Media.objects.filter(filename="DSC_0002.NEF").update(kind=Media.VIDEO)
        with mock.patch("media.analysis.FIRST", 2), self.seen(), ThreadPoolExecutor(2) as pool:
            early = analysis.Early(self.trip, pool)
            while early.step():
                pass
        self.assertEqual(list(Media.objects.filter(analyzed=True).values_list("filename", flat=True)), ["DSC_0000.NEF", "DSC_0003.NEF"])
        self.assertEqual(set(Media.objects.values_list("error", flat=True)), {""})
        with self.seen():
            analysis.analyze(self.trip, lambda *a: None)
        self.assertNotEqual(Media.objects.get(filename="DSC_0001.NEF").error, "")

    def test_a_problem_with_previews_never_stops_an_import(self):
        self.photos(3)
        tried = []

        def fails(early):
            tried.append(early)
            raise OSError("The helper stopped")
        with mock.patch("media.analysis.Early.step", fails), self.assertLogs("media.analysis", "ERROR"), analysis.alongside(self.trip):
            self.assertEqual(self.bring_in(analyze=False)["added"], 3)
        self.assertEqual((len(tried), analysis.STARTED), (1, {}))
        with self.seen():
            self.assertEqual(analysis.analyze(self.trip, lambda *a: None)["analyzed"], 3)
        # An import that fails doesn't leave it running either.
        with mock.patch("media.analysis.Early.step", lambda early: False), self.assertRaises(KeyboardInterrupt), analysis.alongside(self.trip):
            raise KeyboardInterrupt
        self.assertFalse([t for t in threading.enumerate() if "work" in t.name])
        analysis.STARTED.clear()

    def test_evidence_only_comes_from_photos_taken_before_or_among_these(self):
        """With several cameras in one import, a batch can be older than the one before it."""
        def at(*minutes):
            return [(SimpleNamespace(taken_at=datetime(2026, 5, 1, 10) + timedelta(minutes=m)), m) for m in minutes]
        with mock.patch("media.analysis.BATCH", 2):
            self.assertEqual([r[1] for r in analysis.nearby(at(50, 60, 1, 2, 3, 12), at(10, 20))], [2, 3, 12])
            self.assertEqual(analysis.nearby(at(50), []), [])

    def test_a_large_photo_is_opened_small(self):
        """Opening every pixel only to shrink it took most of the wait."""
        write_nef(self.card / "a.NEF", size=(6000, 4000))
        self.bring_in(analyze=False)
        m, sizes = Media.objects.get(), []
        real = files.to_srgb
        with mock.patch("media.files.to_srgb", lambda im: sizes.append(im.size) or real(im)):
            analysis.prepare(m)
        self.assertEqual((sizes[0], m.width, m.height), ((3000, 2000), 6000, 4000))


class PhoneViewTest(SorterTest):
    def test_a_smaller_view_is_made_when_asked_for_and_follows_every_turn(self):
        write_nef(self.card / "a.NEF", size=(3000, 2000))
        self.bring_in()
        m = Media.objects.get()
        self.sign_in(self.friend)
        home = settings.CACHE_DIR / str(m.id)
        self.assertEqual(list(home.glob("phone-*")), [])

        def size(version):
            r = self.client.get(f"/files/{m.id}/phone", {"v": version})
            self.assertIn("immutable", r["Cache-Control"])
            with Image.open(io.BytesIO(b"".join(r.streaming_content))) as im:
                self.assertIn("icc_profile", im.info)
                return im.size
        self.assertEqual(size(0), (1440, 960))
        analysis.rotate([m], 1)
        self.assertEqual(size(1), (960, 1440))
        self.assertEqual([p.name for p in home.glob("phone-*")], ["phone-1.jpg"])
        (home / "view.jpg").unlink()
        analysis.phone_view(m).unlink()
        self.assertEqual(self.client.get(f"/files/{m.id}/phone").status_code, 404)

    def test_small_copies_from_before_forget_where_they_were_made(self):
        plain, told = (samples.clip(self.root / name, place=place) for name, place in (("a.mp4", None), ("b.mp4", b"+10.5000-020.2500/")))
        copies = []
        for i, p in enumerate((plain, told)):
            copies.append(settings.CACHE_DIR / str(i) / "play.mp4")
            copies[i].parent.mkdir()
            copies[i].write_bytes(p.read_bytes())
        self.assertIn(b"+10.5000", copies[1].read_bytes())
        for _ in range(2):
            analysis.forget_places()
        self.assertNotIn(b"+10.5000", copies[1].read_bytes())
        for p, copy in zip((plain, told), copies):
            self.assertEqual(copy.stat().st_size, p.stat().st_size)
            before, after = (video.ffmpeg("video", x, copy.parent, 1) for x in (p, copy))
            self.assertEqual({k: after[k] for k in ("duration", "width", "height", "location")}, {**{k: before[k] for k in ("duration", "width", "height")}, "location": ""})
