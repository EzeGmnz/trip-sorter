import os
import threading
import time
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core.management import call_command

from media import files, importer, stop
from media.google import store
from media.management.commands import worker
from media.models import DriveFile, Job, Media, Source
from media.sources import get

from .base import SorterTest, without_early_previews, write_jpeg, write_nef
from .fake_drive import READING, FakeDrive
from .fake_dropbox import FakeDropbox
from .fake_picker import SCOPE, FakePicker

SOON = 5


class StopTest(SorterTest):
    def setUp(self):
        super().setUp()
        without_early_previews(self)
        self.sign_in()
        # The thread that watches can't see the database in memory that tests have, so it looks at this instead.
        self.flag = threading.Event()
        for p in (mock.patch.object(worker, "asked", lambda job: self.flag.is_set()), mock.patch.object(stop, "EVERY", .02), mock.patch("media.helper.build")):
            p.start()
            self.addCleanup(p.stop)

    def add(self, kind=Source.CARD, location=None, managed=True):
        r = self.post(f"/api/trips/{self.trip.id}/import", {"kind": kind, "location": str(location or self.card), "managed": managed, "label": "Test"})
        self.assertEqual(r.status_code, 200, r.content)
        return Job.objects.get(id=r.json()["job"])

    def press(self, job):
        r = self.post(f"/api/jobs/{job.id}/stop")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()["state"]

    def work(self):
        with mock.patch("media.analysis.analyze", return_value={}):
            call_command("worker", once=True)

    def work_until(self, job, moment):
        """Work, with Stop pressed at the start and noticed once `moment` has come. Returns how long that took to end it."""
        real, seen = worker.start, []

        def start(j):
            started = real(j)
            if j.id == job.id:
                self.press(job)
                seen.append(True)
            return started

        def ended(j, **how):
            took.append(time.monotonic() - since[0] if since else 0)
            return end(j, **how)
        end, took, since = worker.end, [], []

        def noticed(j):
            if moment() and not since:
                since.append(time.monotonic())
            return bool(since)
        with mock.patch.object(worker, "start", start), mock.patch.object(worker, "asked", noticed), mock.patch.object(worker, "end", ended):
            self.work()
        job.refresh_from_db()
        self.assertTrue(seen and since)
        return took[0]

    def in_trip(self):
        return sorted(p for kind in ("photo", "video") for p in files.originals_dir(self.trip, kind).glob("*") if p.is_file())

    def check_clean(self, job):
        """Everything in the trip's folders is whole and known, and nothing else is left anywhere."""
        job.refresh_from_db()
        self.assertEqual((job.state, job.error), ("stopped", ""))
        self.assertEqual(self.in_trip(), sorted(Path(p) for m in Media.objects.filter(managed=True) for p in [m.path, *m.companions]))
        for m in Media.objects.all():
            self.assertEqual(files.hash_file(m.path), m.sha256)
        self.assertEqual(job.result["added"], Media.objects.count())
        for folder in ("camera", "downloads"):
            self.assertFalse((settings.DATA_DIR / folder).exists() and any(p.is_file() for p in (settings.DATA_DIR / folder).rglob("*")), folder)

    # Whenever it's pressed

    def everywhere(self, prepare, again):
        """Stop at the first point where that's possible, then at the second, until the import gets through before it. Each time, carry on after."""
        real, points = stop.check, 0
        while True:
            points += 1
            left = [points]
            job = prepare()

            def check():
                left[0] -= 1
                if left[0] == 0:
                    self.press(job)
                    stop.asked.set()
                real()
            with mock.patch.object(stop, "check", check):
                self.work()
            job.refresh_from_db()
            if job.state == "done":
                return points
            self.check_clean(job)
            self.assertTrue(Job.objects.filter(kind="analyze", state="done", id__gt=job.id).exists())
            again()
            Media.objects.all().delete()
            for p in self.in_trip():
                p.unlink()

    def test_a_card_at_every_point(self):
        with mock.patch.object(files, "CHUNK", 60_000):
            originals = {p: p.read_bytes() for p in self.photos(3)}
            (self.card / "DCIM/DSC_0001.xmp").write_text("<x/>")

            def again():
                self.add()
                self.work()
                self.assertEqual({m.origin: Path(m.path).read_bytes() for m in Media.objects.all()}, {str(p): d for p, d in originals.items()})
            points = self.everywhere(self.add, again)
        self.assertGreater(points, 20)
        self.assertEqual({p: p.read_bytes() for p in originals}, originals)

    def test_a_linked_folder_at_every_point(self):
        folder = self.root / "library"
        originals = {p: p.read_bytes() for p in self.photos(3, folder)}

        def again():
            self.add(Source.FOLDER, folder, managed=False)
            self.work()
            self.assertEqual(Media.objects.count(), 3)
        # Its files are read by several threads, so where each point falls differs a little.
        self.assertGreater(self.everywhere(lambda: self.add(Source.FOLDER, folder, managed=False), again), 5)
        self.assertEqual({p: p.read_bytes() for p in folder.iterdir()}, originals)

    def test_dropbox_at_every_point(self):
        dropbox = self.dropbox()
        for i, p in enumerate(self.photos(2, self.root / "made")):
            dropbox.add(f"/Trips/Lisbon/{p.name}", p.read_bytes())
        folder = dropbox.entries["/trips/lisbon"]["id"]
        before = {k: dict(v) for k, v in dropbox.entries.items()}

        def again():
            self.add(Source.DROPBOX, folder)
            self.work()
            self.assertEqual(Media.objects.count(), 2)
        self.assertGreater(self.everywhere(lambda: self.add(Source.DROPBOX, folder), again), 8)
        self.assertEqual(dropbox.entries, before)

    def test_google_photos_at_every_point(self):
        fake, kind = FakePicker(), get(Source.GOOGLE)
        self.addCleanup(fake.close)
        p = fake.pretend()
        p.start()
        self.addCleanup(p.stop)
        kind.access, fake.refresh["lasting"] = ("", "", 0), SCOPE
        store("google-app.json", {"client_id": "id", "client_secret": "s"})
        store("picker-login.json", {"refresh_token": "lasting", "name": ""})
        for p in self.photos(2, self.root / "made"):
            fake.add(p.name, p.read_bytes())

        def choose():
            session = kind.begin(self.trip)["session"]
            fake.pick()
            return self.add(Source.GOOGLE, session)

        def again():
            choose()
            self.work()
            self.assertEqual(Media.objects.count(), 2)
        self.assertGreater(self.everywhere(choose, again), 8)

    def drive(self):
        fake = FakeDrive()
        fake.refresh["lasting"] = READING
        self.addCleanup(fake.close)
        p = fake.pretend()
        p.start()
        self.addCleanup(p.stop)
        get(Source.DRIVE).access = ("", "", 0)
        store("google-app.json", {"client_id": "id", "client_secret": "s"})
        store("drive-login.json", {"refresh_token": "lasting", "name": ""})
        return fake, fake.add("Lisbon")

    def test_google_drive_at_every_point(self):
        fake, folder = self.drive()
        shot = {"imageMediaMetadata": {"time": "2026:05:01 10:00:00", "cameraMake": "TEST", "cameraModel": "TEST CAM"}}
        for name in ("A.NEF", "A.JPG", "B.NEF"):
            make = write_nef if name.endswith("NEF") else write_jpeg
            fake.add(name, make(self.root / name, name == "B.NEF").read_bytes(), folder, **(shot if name[0] == "A" else {}))

        def again():
            self.add(Source.DRIVE, folder)
            self.work()
            self.assertEqual((Media.objects.count(), DriveFile.objects.count()), (2, 3))
        self.assertGreater(self.everywhere(lambda: self.add(Source.DRIVE, folder), again), 8)
        self.assertEqual(fake.forbidden, [])

    # While it waits for something else

    def test_in_the_middle_of_a_download_from_drive_that_hangs(self):
        fake, folder = self.drive()
        fake.add("a.jpg", write_jpeg(self.root / "a.jpg").read_bytes(), folder, modifiedTime="2026-04-01T09:00:00.000Z")
        fake.add("huge.mov", os.urandom(3_000_000), folder)
        hanging, done = threading.Event(), threading.Event()
        self.addCleanup(done.set)
        fake.hang = (1_000_000, hanging, done)
        job = self.add(Source.DRIVE, folder)
        self.assertLess(self.work_until(job, hanging.is_set), SOON)
        self.check_clean(job)
        # What did arrive is known.
        self.assertEqual((job.result["added"], DriveFile.objects.count()), (1, 1))

    def dropbox(self):
        fake = FakeDropbox()
        fake.refresh["lasting"] = "x"
        self.addCleanup(fake.close)
        p = fake.pretend()
        p.start()
        self.addCleanup(p.stop)
        get(Source.DROPBOX).access = ("", "", 0)
        store("dropbox-app.json", {"key": "testkey12345"})
        store("dropbox-login.json", {"refresh_token": "lasting", "name": ""})
        return fake

    def test_in_the_middle_of_a_download_that_hangs(self):
        dropbox = self.dropbox()
        dropbox.add("/Trips/Lisbon/a.jpg", self.photos(1, self.root / "made")[0].read_bytes(), modified="2026-04-01T09:00:00Z")
        dropbox.add("/Trips/Lisbon/huge.mov", os.urandom(3_000_000))
        hanging, done = threading.Event(), threading.Event()
        self.addCleanup(done.set)
        dropbox.hang = (1_000_000, hanging, done)
        job = self.add(Source.DROPBOX, dropbox.entries["/trips/lisbon"]["id"])
        self.assertLess(self.work_until(job, hanging.is_set), SOON)
        self.check_clean(job)
        self.assertEqual(job.result["added"], 1)

    def test_while_a_service_is_too_busy_to_answer(self):
        dropbox = self.dropbox()
        dropbox.add("/Trips/Lisbon/a.jpg", b"x")
        dropbox.fail = {"files/list_folder": [429]}
        job, began = self.add(Source.DROPBOX, dropbox.entries["/trips/lisbon"]["id"]), time.monotonic()
        self.assertLess(self.work_until(job, lambda: "files/list_folder" in dropbox.calls), SOON)
        # Asked to wait 7 seconds.
        self.assertLess(time.monotonic() - began, 6)
        self.check_clean(job)

    def test_in_the_middle_of_a_transfer_by_cable(self):
        """With a real program in the helper's place, which has to end too."""
        photo, sent, pid = write_nef(self.root / "phone.NEF"), self.root / "sent", self.root / "pid"
        helper = self.root / "helper"
        helper.write_text(f"""#!/bin/sh
cat > /dev/null
echo $$ > '{pid}'
cp '{photo}' "$3/0.NEF"
echo '{{"total": 2}}'
echo '{{"key": "DCIM/0.NEF", "name": "0.NEF", "size": {photo.stat().st_size}, "path": "'"$3"'/0.NEF"}}'
echo half > "$3/1.NEF"
touch '{sent}'
exec sleep 60
""")
        helper.chmod(0o755)
        job = self.add(Source.CAMERA, "phone-1")
        with mock.patch("media.helper.BINARY", helper):
            # The first photo has to be in the trip too. A busy computer could notice Stop before that, and then there's rightly nothing.
            self.assertLess(self.work_until(job, lambda: sent.exists() and any(p.name[0] != "." for p in self.in_trip())), SOON)
        self.check_clean(job)
        self.assertEqual(job.result["added"], 1)
        with self.assertRaises(ProcessLookupError):
            os.kill(int(pid.read_text()), 0)

    # In line, twice, and at the end

    def test_one_that_waits_never_starts_and_the_next_one_does(self):
        self.photos(2)
        other = self.photos(1, self.root / "other")[0].parent
        first, second = self.add(), self.add(Source.FOLDER, other)
        self.assertEqual(self.press(first), "stopped")
        self.work()
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual((first.state, first.result["added"], second.state, second.result["added"]), ("stopped", 0, "done", 1))

    def test_stopped_just_as_the_worker_takes_it(self):
        self.photos(1)
        job, real = self.add(), worker.start
        with mock.patch.object(worker, "start", lambda j: (self.press(job), real(j))[1] if j.id == job.id else real(j)):
            self.work()
        self.check_clean(job)
        self.assertEqual(job.result["added"], 0)

    def test_twice(self):
        self.photos(2)
        job, real = self.add(), files.save_stream

        def pressed_twice(*args):
            self.assertEqual([self.press(job), self.press(job)], ["stopping", "stopping"])
            stop.asked.set()
            return real(*args)
        with mock.patch("media.files.save_stream", pressed_twice):
            self.work()
        self.check_clean(job)
        self.assertEqual(self.press(job), "stopped")
        self.assertEqual(Job.objects.filter(kind="analyze").count(), 1)

    def test_one_that_is_done_stays_done(self):
        self.photos(1)
        job = self.add()
        self.work()
        self.assertEqual(self.press(job), "done")

    def test_pressed_right_before_it_ends_or_fails(self):
        self.photos(1)
        for error in (None, importer.Lost("Can't reach it."), ValueError("odd")):
            job, real = self.add(), importer.run

            def run(*args):
                result = real(*args)
                self.press(job)
                if error:
                    raise error
                return result
            with mock.patch("media.importer.run", run):
                self.work()
            job.refresh_from_db()
            self.assertEqual((job.state, job.error), ("stopped", ""))
        self.assertFalse(Job.objects.filter(state="queued").exists())

    def test_the_next_task_starts_after_it(self):
        self.photos(3)
        job, real = self.add(), files.save_stream
        after = Job.objects.create(trip=self.trip, kind="check")

        def slow(*args):
            time.sleep(.3)
            return real(*args)
        with mock.patch("media.camera.check", return_value={"skipped": 0}), mock.patch("media.files.save_stream", slow):
            self.work_until(job, lambda: True)
        after.refresh_from_db()
        self.assertEqual((job.state, after.state), ("stopped", "done"))
        self.assertFalse(stop.asked.is_set())

    def test_the_app_is_closed_right_after(self):
        self.photos(3)
        job, real = self.add(), files.save_stream
        calls = []

        def closed(stream, folder, name, *args):
            calls.append(name)
            if len(calls) == 2:
                self.press(job)
                (folder / f".{name}.part").write_bytes(b"half")
                for p in ("camera/1.NEF", f"downloads/{job.params['source']}/half.mov"):
                    (settings.DATA_DIR / p).parent.mkdir(parents=True, exist_ok=True)
                    (settings.DATA_DIR / p).write_bytes(b"half")
                raise KeyboardInterrupt
            return real(stream, folder, name, *args)
        with mock.patch("media.files.save_stream", closed), self.assertRaises(KeyboardInterrupt):
            self.work()
        (settings.DATA_DIR / "downloads" / str(job.params["source"]) / "half.mov").unlink()
        job.refresh_from_db()
        self.assertEqual(job.state, "stopping")
        self.work()
        self.check_clean(job)
        self.assertEqual(job.result["added"], 1)
        self.assertEqual(Job.objects.filter(kind="analyze", state="done").count(), 1)
        self.add()
        self.work()
        self.assertEqual(Media.objects.count(), 3)

    def test_a_cloud_import_closed_right_after_leaves_no_download(self):
        dropbox = self.dropbox()
        dropbox.add("/Trips/Lisbon/huge.mov", os.urandom(900_000))
        job = self.add(Source.DROPBOX, dropbox.entries["/trips/lisbon"]["id"])
        left = settings.DATA_DIR / "downloads" / str(job.params["source"]) / "half.mov"
        left.parent.mkdir(parents=True)
        left.write_bytes(b"half")
        Job.objects.filter(id=job.id).update(state="stopping")
        self.work()
        self.check_clean(job)

    def test_an_import_that_was_only_interrupted_leaves_no_half_copy(self):
        folder = files.originals_dir(self.trip, "photo")
        folder.mkdir(parents=True)
        for name in (".DSC_0001.NEF.part", "DSC_0001.NEF", ".hidden.jpg"):
            (folder / name).write_bytes(b"x")
        self.photos(1)
        job = self.add()
        Job.objects.filter(id=job.id).update(state="running")
        self.work()
        job.refresh_from_db()
        self.assertEqual(job.state, "failed")
        self.assertEqual({p.name for p in folder.iterdir()}, {"DSC_0001.NEF", ".hidden.jpg"})

    def test_only_the_owner_and_only_imports(self):
        self.photos(1)
        job = self.add()
        other = Job.objects.create(trip=self.trip, kind="finish")
        self.assertEqual(self.post(f"/api/jobs/{other.id}/stop").status_code, 404)
        self.sign_in(self.friend)
        self.assertEqual(self.post(f"/api/jobs/{job.id}/stop").status_code, 403)
        job.refresh_from_db()
        self.assertEqual(job.state, "queued")

