"""The app's copies of its own database."""
import errno
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from collections import namedtuple
from contextlib import closing
from datetime import datetime
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core.management import call_command
from django.db import connection
from PIL import Image, ImageChops, ImageStat

from media import analysis, copies
from media.management.commands import worker
from media.models import Job, Source

from .base import SorterTest, without_early_previews

Room = namedtuple("Room", "free")


def manage(root, *args):
    env = {**os.environ, "SORTER_DATA": str(root / "data"), "SORTER_WORKSPACE": str(root / "ws")}
    return subprocess.run([sys.executable, "manage.py", *args], cwd=settings.BASE_DIR, env=env, capture_output=True, text=True)


class CopiesTest(SorterTest):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.made = Path(tempfile.mkdtemp())
        cls.addClassCleanup(shutil.rmtree, cls.made, ignore_errors=True)
        assert manage(cls.made, "migrate", "-v", "0").returncode == 0

    def setUp(self):
        super().setUp()
        self.db, self.folder = settings.DATA_DIR / "sorter.sqlite3", settings.DATA_DIR / "copies"
        shutil.copy(self.made / "data/sorter.sqlite3", self.db)
        self.day = 1
        for what, value in (("media.copies.database", lambda: self.db), ("media.copies.datetime", mock.Mock(now=lambda: datetime(2026, 12, self.day, 9, 30)))):
            p = mock.patch(what, value)
            p.start()
            self.addCleanup(p.stop)

    def save(self, name):
        """The app has the database open all the time, so what's new is only in the file next to it."""
        db = sqlite3.connect(self.db)
        self.addCleanup(db.close)
        db.execute("INSERT INTO media_person (name, role) VALUES (?, 'voter')", [name])
        db.commit()

    def names(self):
        return sorted(p.name for p in self.folder.iterdir()) if self.folder.is_dir() else []

    def people(self, copy):
        with closing(sqlite3.connect(self.folder / copy)) as db:
            return [name for name, in db.execute("SELECT name FROM media_person ORDER BY id")]

    def test_one_a_day_for_a_week_and_only_if_something_changed(self):
        self.save("first")
        self.assertTrue(copies.daily())
        self.save("later")
        self.assertTrue(copies.daily())
        self.assertEqual((self.names(), self.people("sorter-2026-12-01.sqlite3")), (["sorter-2026-12-01.sqlite3"], ["first"]))
        self.assertEqual((self.folder.stat().st_mode & 0o777, (self.folder / self.names()[0]).stat().st_mode & 0o777), (0o700, 0o600))
        self.day = 2
        copies.daily()
        self.day = 3
        copies.daily()
        self.assertEqual(self.names(), ["sorter-2026-12-01.sqlite3", "sorter-2026-12-02.sqlite3"])
        self.assertEqual(self.people("sorter-2026-12-02.sqlite3"), ["first", "later"])
        # What the app didn't make stays, whatever it's called.
        mine = ["sorter-2020-01-01.sqlite3.txt", "sorter-2020-01-01 copy.sqlite3", "my sorter-2020-01-01.sqlite3", "notes"]
        for name in mine:
            (self.folder / name).write_text("mine")
        (self.folder / "sorter-2020-01-02.sqlite3").mkdir()
        for self.day in range(4, 15):
            self.save(f"day {self.day}")
            copies.daily()
        self.assertEqual(self.names(), sorted([*mine, "sorter-2020-01-02.sqlite3", *(f"sorter-2026-12-{n:02}.sqlite3" for n in range(8, 15))]))
        self.assertEqual(copies.newest_good().name, "sorter-2026-12-14.sqlite3")

    def test_what_goes_wrong_costs_no_copy_and_stops_nothing(self):
        copies.daily()
        good, self.day = self.names(), 2
        self.save("later")

        class Full:
            def __init__(self, real):
                self.real = real

            def __getattr__(self, name):
                return getattr(self.real, name)

            def backup(self, to):
                self.real.backup(to)
                raise sqlite3.OperationalError("database or disk is full")
        real = sqlite3.connect
        for what in (mock.patch("media.copies.shutil.disk_usage", return_value=Room(copies.SPARE)), mock.patch("media.copies.sqlite3.connect", lambda *a, **k: Full(real(*a, **k))),
                     mock.patch("media.copies.files.give_name", side_effect=OSError(errno.EIO, "failing")), mock.patch("media.copies.damage", return_value="page 3 is wrong"), mock.patch("media.copies.Path.chmod", side_effect=PermissionError)):
            with self.subTest(what=what.attribute), what, self.assertLogs("media.copies"):
                self.assertFalse(copies.daily())
            self.assertEqual(self.names(), good)
        # The app closed while it made one.
        (self.folder / copies.MAKING).write_text("half")
        self.assertTrue(copies.daily())
        self.assertEqual(self.names(), [*good, "sorter-2026-12-02.sqlite3"])

    def test_a_damaged_database_never_replaces_a_good_copy(self):
        for self.day in range(1, 8):
            self.save(f"day {self.day}")
            copies.daily()
        before, self.day = self.names(), 8
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        data = self.db.read_bytes()
        for damaged in (data[:40960] + bytes(4096) + data[45056:], data[:len(data) // 2], b""):
            for p in settings.DATA_DIR.glob("sorter.sqlite3-*"):
                p.unlink()
            self.db.write_bytes(damaged)
            with self.assertLogs("media.copies"):
                self.assertFalse(copies.daily())
            self.assertEqual(self.names(), before)

    def test_the_worker_makes_one_when_nothing_is_left_to_do(self):
        without_early_previews(self)
        job, there = Job.objects.create(trip=self.trip, kind="analyze"), []
        with mock.patch("media.helper.build"), mock.patch("media.analysis.analyze", lambda *a: there.append(self.names()) or {}):
            call_command("worker", once=True)
        job.refresh_from_db()
        self.assertEqual((job.state, there, self.names()), (Job.DONE, [[]], ["sorter-2026-12-01.sqlite3"]))
        self.day, job = 2, Job.objects.create(trip=self.trip, kind="analyze")
        self.save("later")
        with mock.patch("media.helper.build"), mock.patch("media.copies.make", side_effect=OSError(errno.ENOSPC, "full")), self.assertLogs("media.copies"):
            call_command("worker", once=True)
        job.refresh_from_db()
        self.assertEqual(job.state, Job.DONE)

    def test_a_new_photo_never_shows_one_from_before_a_copy_was_put_back(self):
        """Previews are kept by number, so a photo mustn't get one that another had after the copy was made."""
        def numbers(*to):
            with connection.cursor() as c:
                if to:
                    c.execute("DELETE FROM sqlite_sequence WHERE name IN ('media_media', 'media_source')")
                    c.executemany("INSERT INTO sqlite_sequence (name, seq) VALUES (%s, %s)", to)
                c.execute("SELECT name, seq FROM sqlite_sequence WHERE name IN ('media_media', 'media_source')")
                return dict(c.fetchall())
        worker.recover()
        self.photos(3)
        self.bring_in()
        there = list(self.trip.media.order_by("id"))
        for m in there:
            analysis.full_image(m)
            analysis.phone_view(m)
        waiting = settings.DATA_DIR / "received" / str(there[0].source_id + 4)
        waiting.mkdir(parents=True)
        before = numbers()
        worker.recover()
        self.assertEqual(numbers()["media_media"], before["media_media"])
        for copy in ([("media_media", there[0].id), ("media_source", there[0].source_id)], []):
            with self.subTest(copy=copy):
                # As in a copy from when the trip had one photo, or none.
                self.trip.media.filter(id__gt=there[0].id if copy else 0).delete()
                numbers(*copy)
                worker.recover()
                other = self.photos(5, self.root / f"other {len(copy)}")[-1]
                self.bring_in(Source.FOLDER, other.parent)
                for m in self.trip.media.filter(source__location=str(other.parent)):
                    self.assertGreater(m.id, there[-1].id)
                    self.assertGreater(m.source_id, int(waiting.name))
                    with Image.open(analysis.folder(m.id) / "view.jpg") as view, Image.open(analysis.full_image(m)) as full:
                        self.assertLess(ImageStat.Stat(ImageChops.difference(view.resize((60, 40)), full.convert("RGB").resize((60, 40)))).mean[0], 3)


class UpdateTest(SorterTest):
    def test_one_from_before_each_update_and_what_to_do_with_a_damaged_one(self):
        folder, db = self.root / "data/copies", self.root / "data/sorter.sqlite3"

        def there():
            return sorted(p.name for p in folder.glob("before-update-*"))
        self.assertEqual((manage(self.root, "check_database", "--copy").returncode, there()), (0, []), "The first start has none yet")
        self.assertEqual(manage(self.root, "migrate", "media", "0016", "-v", "0").returncode, 0)
        self.assertEqual((manage(self.root, "check_database", "--copy").returncode, len(there())), (0, 1))
        with closing(sqlite3.connect(folder / there()[0])) as copy:
            self.assertEqual(copy.execute("SELECT max(name) FROM django_migrations WHERE app = 'media'").fetchone()[0][:4], "0016")
        for n in range(4):
            (folder / f"before-update-2026-01-0{n + 1}-120000.sqlite3").write_bytes(b"older")
        # Each has its own name, down to the second.
        first, = [n for n in there() if "older" not in (folder / n).read_text(errors="ignore")]
        os.rename(folder / first, folder / "before-update-2026-02-01-120000.sqlite3")
        self.assertEqual(manage(self.root, "check_database", "--copy").returncode, 0)
        self.assertEqual(there()[:2], ["before-update-2026-01-04-120000.sqlite3", "before-update-2026-02-01-120000.sqlite3"])
        self.assertEqual(len(there()), 3)
        self.assertEqual(manage(self.root, "migrate", "-v", "0").returncode, 0)
        before = there()
        self.assertEqual((manage(self.root, "check_database", "--copy").returncode, there()), (0, before), "Nothing changes it now")
        # The newest copy is damaged as well, so an older one is named.
        newest = folder / "sorter-2099-01-01.sqlite3"
        newest.write_bytes(db.read_bytes()[:50000])
        os.utime(newest, (4e9, 4e9))
        whole = db.read_bytes()
        db.write_bytes(whole[:len(whole) // 2])
        said = manage(self.root, "check_database", "--copy")
        self.assertEqual(said.returncode, 1)
        self.assertIn(f"   {folder / before[-1]}\n", said.stderr)
        self.assertNotIn(newest.name, said.stderr)
        self.assertEqual((there(), len(db.read_bytes())), (before, len(whole) // 2))
        shutil.rmtree(folder)
        self.assertIn("has no good copy", manage(self.root, "check_database").stderr)
