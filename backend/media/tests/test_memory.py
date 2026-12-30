"""macOS answers from memory for a file it read before, so a disk that's failing would look fine. Each test damages the disk behind its back."""
import os
import shutil
from pathlib import Path
from unittest import mock

from media import archive, away, camera, choices, drives, files, finish, system, undo
from media.models import Media, Source

from .base import quiet, write_jpeg
from .images import FORMATS
from .test_away import HOME, AwayCase


def remember(path):
    """What `shasum -c` does, as the list on the drive says to."""
    return Path(path).read_bytes()


class MemoryTest(AwayCase):
    def test_every_format(self):
        for kind in FORMATS:
            with self.subTest(kind=kind):
                disk = self.drive(f"BAD {kind}".upper(), kind)
                p, data = disk.at / "a.NEF", os.urandom(900_001)
                p.write_bytes(data)
                os.sync()
                disk.pull_out()
                disk.plug_in()
                remember(p)
                with open(p, "rb") as f:
                    self.assertTrue(system.past_cache(f))
                good = drives.hash_there(p)
                remember(p)
                disk.damage(data)
                self.assertEqual(files.hash_file(p), good, "This Mac doesn't remember it, so this shows nothing")
                self.assertNotEqual(drives.hash_there(p), good)

    def test_an_edit_that_isnt_on_the_disk_yet_is_never_lost(self):
        for kind in FORMATS:
            with self.subTest(kind=kind):
                p = self.drive(f"NEW {kind}".upper(), kind).at / "a.psd"
                with open(p, "wb") as f:
                    f.write(b"a" * 700_000)
                    f.flush()
                    self.assertEqual(drives.hash_there(p), files.hashlib.sha256(b"a" * 700_000).hexdigest())
                    f.write(b"b")
                self.assertEqual(p.read_bytes(), b"a" * 700_000 + b"b")

    def damaged(self):
        """An archive that was checked and looked at, and then one of its copies went bad."""
        a, home, m = self.archive(), self.disk.at / HOME, self.trip.media.get(filename="DSC_0001.NEF")
        _, keys = self.check(a)
        remember(home / "Originals" / m.filename)
        self.disk.damage(Path(m.path).read_bytes())
        return a, keys, m

    def test_a_damaged_copy_keeps_the_photo_here(self):
        a, keys, m = self.damaged()
        before = Path(m.path).read_bytes()
        out = away.remove(self.trip, quiet, a, keys)
        self.assertIn("missing or different", self.why(out, m.filename))
        self.assertEqual((Path(m.path).read_bytes(), m.path in self.trashed), (before, False))
        # Checking sees it too.
        self.assertIn(f"Originals/{m.filename}", [p["file"] for p in archive.check(self.trip, quiet, a)["problems"]])

    def test_the_last_good_copy_of_an_original_that_went_bad_stays(self):
        p = write_jpeg(self.disk.at / "pictures" / "a.jpg", 50)
        data = p.read_bytes()
        self.bring_in(Source.FOLDER, p.parent, managed=False)
        choices.save(self.owner, {self.trip.media.get(filename="a.jpg").id: choices.read_change({"choice": "album"})})
        self.trip.refresh_from_db()
        finish.finish(self.trip, quiet)
        self.trip.refresh_from_db()
        os.sync()
        self.disk.pull_out()
        self.disk.plug_in()
        remember(p)
        self.disk.damage(data)
        self.assertEqual(p.read_bytes(), data, "This Mac doesn't remember it, so this shows nothing")
        self.assertEqual(undo.undo_last(self.trip)["last_copies"], 1)
        self.assertEqual((files.photo_dir(self.trip) / "Album/a.jpg").read_bytes(), data)

    def test_what_cant_be_read_from_the_disk_stays(self):
        a = self.archive()
        _, keys = self.check(a)
        here = self.here()
        with mock.patch("media.system.past_cache", return_value=False):
            out = away.remove(self.trip, quiet, a, keys)
            self.assertIn("only from this Mac's memory", archive.check(self.trip, quiet, a)["problems"][0]["problem"])
        self.assertEqual((out["removed"], self.here(), self.trashed), (0, here, []))
        self.assertIn("only from this Mac's memory", out["problems"][0]["problem"])

    def test_a_card_is_read_from_the_card(self):
        """Also its copy here, before the card's goes."""
        card, there = self.drive("CARD"), self.root / "one"
        self.photos(1, there)
        shutil.copytree(there, card.at / "DCIM")
        os.sync()
        p = next((card.at / "DCIM").iterdir())
        m = Media(filename=p.name, origin=str(p), path=str(files.originals_dir(self.trip, "photo") / "card.NEF"), sha256=files.hash_file(p), size=p.stat().st_size, trip=self.trip)
        shutil.copy2(p, m.path)
        f = camera.OnCard(m, "", str(p), m.path, m.sha256, m.size)
        self.assertTrue(camera.same_as_mac(f, card.at))
        remember(p)
        with mock.patch("media.system.past_cache", return_value=False):
            self.assertFalse(camera.same_as_mac(f, card.at))
            with self.assertRaisesRegex(OSError, "only from this Mac's memory"):
                camera.remove_from_card(f, card.at, p.stat().st_dev)
        card.damage(p.read_bytes())
        self.assertEqual(files.hash_file(p), m.sha256)
        self.assertFalse(camera.same_as_mac(f, card.at))
        self.assertIn("Didn't match", camera.remove_from_card(f, card.at, p.stat().st_dev))
        self.assertTrue(p.exists())

    def test_the_last_name_survives_a_power_cut(self):
        self.archive()
        cut = self.disk.file.with_name("cut" + self.disk.file.suffix)
        shutil.copyfile(self.disk.file, cut)
        had, real = set(self.disk.files()), self.disk.file
        self.disk.pull_out()
        self.disk.file = cut
        try:
            now = set(self.disk.plug_in().files())
        finally:
            self.disk.pull_out()
            self.disk.file = real
            self.disk.plug_in()
            cut.unlink()
            self.asked_again()
        self.assertEqual(had - now, set())
