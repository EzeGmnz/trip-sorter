"""Folders written in other capitals are the same ones to the Mac's disk."""
import sys
from datetime import datetime
from pathlib import Path
from unittest import mock, skipUnless

from django.conf import settings

from media import importer, linked

from .base import SorterTest, write_jpeg


@skipUnless(sys.platform == "darwin", "Its disks ignore capitals")
class OtherCapitalsTest(SorterTest):
    def test_folders_of_the_app(self):
        top = settings.PHOTO_TRIPS.resolve() / "Made by hand/Album"
        photo, other = write_jpeg(top / "a.jpg", 1, when=datetime(2026, 5, 2)), lambda p: str(p).replace("02 Trips", "02 trips")
        self.assertTrue(Path(other(top)).samefile(top))
        for folder in (top, other(top), top / "deeper", f"{other(top.parent)}/album"):
            self.assertTrue(importer.made_here(folder), folder)
        for folder in (top.parent, top.parent / "Originals", self.root):
            self.assertFalse(importer.made_here(folder), folder)
        with mock.patch("media.system.on_own_disk", return_value=True), mock.patch("media.linked.in_package", return_value=False):
            for path in (photo, Path(other(photo))):
                self.assertEqual(linked.refusal(path, self.trip, importer.InUse(), {0}, []), "is in a folder of the app")

    def test_folders_of_a_cloud(self):
        home = self.root.resolve() / "home"
        (home / "Library/Mobile Documents/com~apple~CloudDocs/Desktop").mkdir(parents=True)
        for name in ("Desktop/a", "Dropbox (Mine)/b", "Library/CloudStorage/OneDrive-Mine/c", "Pictures"):
            (home / name).mkdir(parents=True)
        with mock.patch("pathlib.Path.home", return_value=home):
            for name, said in (("desktop/a", "iCloud Drive"), ("dropbox (mine)/b", "Dropbox"), ("library/cloudstorage/OneDrive-Mine/c", "OneDrive"), ("Pictures", ""), ("", ""), ("Library/CloudStorage", "")):
                self.assertEqual(linked.synced(home / name), said, name)
