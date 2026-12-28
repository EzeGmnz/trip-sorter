from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import mock

import numpy as np
from django.conf import settings
from PIL import Image

from media import analysis, files
from media.models import Group, Media, Source

from .base import SorterTest, picture, write_nef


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

    def settle(self, rows):
        ms = [SimpleNamespace(orientation=0, orientation_source="") for _ in rows]
        analysis.settle_orientation([(m, *r) for m, r in zip(ms, rows)])
        return [(m.orientation, m.orientation_source) for m in ms]

    def test_orientation(self):
        face, flat = lambda o: {str(o): [[0, 0, .1, .1, .9]]}, {"1": 1, "8": 1, "6": 1}
        self.assertEqual(self.settle([(face(1), flat, None, None), ({}, flat, None, None), (face(1), flat, None, None)]),
                         [(1, "detected"), (1, "guessed"), (1, "detected")])
        misleading = {"1": .1, "8": 1, "6": .1}
        self.assertEqual(self.settle([({}, misleading, None, 1)] * 3)[1], (0, ""))  # Left as the sidecar had it
        self.assertEqual(self.settle([(face(8), flat, None, 1)]), [(8, "detected")])
        self.assertEqual(self.settle([(face(8), flat, 1, None)])[0][0], 0)

    def test_rotating_updates_preview_and_faces(self):
        write_nef(self.card / "a.NEF")
        self.bring_in()
        m = Media.objects.get()
        m.faces = [[.1, .2, .3, .15]]
        analysis.rotate(m, 8)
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
        self.assertEqual(result, {"analyzed": 2, "unreadable": 1})
        self.assertTrue(Media.objects.get(filename="bad.NEF").error)
