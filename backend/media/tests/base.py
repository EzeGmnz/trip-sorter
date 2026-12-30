import io
import shutil
import tempfile
from contextlib import nullcontext
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import numpy as np
from django.conf import settings
from django.test import TestCase, override_settings
from PIL import Image, ImageFilter

from media import analysis, auth, importer
from media.models import Person, Source, Trip, Vote


def picture(seed=0, size=(900, 600), blur=0):
    rng = np.random.default_rng(seed)
    im = Image.fromarray(rng.integers(40, 220, (size[1] // 6, size[0] // 6, 3), dtype=np.uint8)).resize(size, Image.Resampling.NEAREST)
    return im.filter(ImageFilter.GaussianBlur(blur)) if blur else im


def exif_for(when=None, orientation=1, gps=False):
    exif = Image.Exif()
    exif[272], exif[274] = "TEST CAM", orientation
    exif.get_ifd(34665)[36867] = (when or datetime(2026, 5, 1, 10)).strftime("%Y:%m:%d %H:%M:%S")
    exif.get_ifd(34665)[34855] = 200
    if gps:
        ifd = exif.get_ifd(34853)
        ifd[1], ifd[2], ifd[3], ifd[4] = "N", (10.0, 30.0, 0.0), "W", (20.0, 15.0, 0.0)
    return exif


def write_jpeg(path, seed=0, **exif):
    path.parent.mkdir(parents=True, exist_ok=True)
    picture(seed).save(path, "JPEG", quality=92, exif=exif_for(**exif))
    return path


def write_nef(path, seed=0, size=(900, 600), **exif):
    """A stand-in RAW: TIFF details followed by a small and a full-size JPEG, like a Nikon file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    out = [exif_for(**exif).tobytes()[6:]]
    for s in ((160, 106), size):
        buf = io.BytesIO()
        picture(seed).resize(s).save(buf, "JPEG", quality=92)
        out.append(buf.getvalue())
    path.write_bytes(b"\0\0".join(out))
    return path


def quiet(*args):
    pass


def without_early_previews(test):
    """For tests that run the worker: its second thread can't use the database in memory that tests have. The app's is a file, where it waits."""
    p = mock.patch("media.analysis.alongside", lambda trip: nullcontext())
    p.start()
    test.addCleanup(p.stop)


class SorterTest(TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        ws = self.root / "ws"
        o = override_settings(WORKSPACE=ws, DATA_DIR=self.root / "data", CACHE_DIR=self.root / "data/cache",
                              PHOTO_TRIPS=ws / "Photos/02 Trips", VIDEO_TRIPS=ws / "Videos/02 Trips")
        o.enable()
        self.addCleanup(o.disable)
        # No test opens the real Photoshop. Those about presets put a stand-in there.
        for name in ("photoshop", "photoshop_runs", "close_photoshop", "edit", "reveal"):
            p = mock.patch(f"media.system.{name}", side_effect=AssertionError("A test asked for Photoshop"))
            p.start()
            self.addCleanup(p.stop)
        for d in (settings.CACHE_DIR, settings.PHOTO_TRIPS, settings.VIDEO_TRIPS):
            d.mkdir(parents=True)
        self.card = self.root / "CARD"
        self.trip = Trip.objects.create(name="Lisbon")
        self.owner = Person.objects.create(name="Owner", role=Person.OWNER)
        self.friend = Person.objects.create(name="Friend")

    def photos(self, n=4, folder=None, maker=write_nef):
        start = datetime(2026, 5, 1, 10)
        return [maker((folder or self.card / "DCIM") / f"DSC_{i:04}.{'NEF' if maker is write_nef else 'JPG'}", i, when=start + timedelta(hours=i)) for i in range(n)]

    def bring_in(self, kind=Source.CARD, location=None, managed=True, analyze=True):
        source, _ = Source.objects.get_or_create(trip=self.trip, kind=kind, location=str(location or self.card), managed=managed, defaults={"label": "Test"})
        result = importer.run(source, quiet)
        if analyze:
            for m in self.trip.media.filter(analyzed=False):
                analysis.prepare(m)
                analysis.score(m)
                analysis.write_views(m)
                m.analyzed = True
                m.save()
        return result

    def vote(self, choices, person=None):
        for m, c in zip(self.trip.media.order_by("taken_at"), choices):
            if c:
                Vote.objects.update_or_create(person=person or self.owner, media=m, defaults={"choice": c})

    def sign_in(self, person=None):
        self.client.cookies[auth.COOKIE] = auth.redeem(auth.new_code(person or self.owner), "test")[1]

    def post(self, url, data=None, method="post"):
        return getattr(self.client, method)(url, data or {}, content_type="application/json")
