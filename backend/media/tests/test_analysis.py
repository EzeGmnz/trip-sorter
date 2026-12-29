import base64
import io
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np
from django.conf import settings
from PIL import Image

from media import analysis, files
from media.models import Group, Media, Source

from .base import SorterTest, picture, write_jpeg, write_nef


class AnalysisTest(SorterTest):
    def test_blur_scores_lower(self):
        sharp, _ = analysis.subject_sharpness(analysis.tile_sharpness(picture(1)), [])
        soft, _ = analysis.subject_sharpness(analysis.tile_sharpness(picture(1, blur=6)), [])
        self.assertLess(soft * 5, sharp)
        self.assertLess(soft, analysis.SOFT)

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
