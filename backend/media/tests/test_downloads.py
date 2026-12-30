import os
import plistlib
import subprocess
import zipfile
from pathlib import Path
from unittest import mock, skipUnless

from media import importer, sources
from media.models import Job, Media, Source
from media.sources import downloads

from .base import SorterTest, quiet, write_jpeg, write_nef


class DownloadsTest(SorterTest):
    def setUp(self):
        super().setUp()
        self.folder = self.root / "Downloads"
        self.folder.mkdir()
        self.sign_in()
        self.url = f"/api/trips/{self.trip.id}"
        patch = mock.patch.object(downloads, "folder", lambda: self.folder)
        patch.start()
        self.addCleanup(patch.stop)

    def zip(self, name, *photos, at=1000):
        path = self.folder / name
        with zipfile.ZipFile(path, "w") as z:
            for inside, photo in photos:
                z.write(photo, inside)
        os.utime(path, (at, at))
        return path

    def look(self):
        r = self.client.get(f"{self.url}/downloads")
        self.assertEqual(r.status_code, 200, r.content)
        return [(d["name"], d["count"]) for d in r.json()["found"]]

    def add(self, path):
        r = self.post(f"{self.url}/import", {"kind": "takeout", "location": str(path), "label": "Google Photos"})
        self.assertEqual(r.status_code, 200, r.content)
        job = self.trip.jobs.latest("id")
        return job, importer.run(Source.objects.get(id=job.params["source"]), quiet)

    def test_offers_what_came_from_google_photos(self):
        a, b = write_jpeg(self.root / "a.jpg", 1), write_jpeg(self.root / "b.jpg", 2)
        self.zip("Photos-001.zip", ("a.jpg", a), ("b.jpg", b), ("clip.MOV", a), ("notes.txt", a))
        self.zip("Photos-3-001 (1).zip", ("a.jpg", a), at=2000)
        self.zip("work.zip", ("a.jpg", a))
        self.zip("Photos-2.zip", ("notes.txt", a))
        write_jpeg(self.folder / "Photos-1.jpg", 3)
        (self.folder / "Photos-004.zip").write_bytes((self.folder / "Photos-001.zip").read_bytes()[:-40])
        (self.folder / "Unconfirmed 1.crdownload").write_bytes(b"x")
        # Safari opened this one.
        write_jpeg(self.folder / "Photos-005/a.jpg", 4)
        os.utime(self.folder / "Photos-005", (500, 500))
        self.assertEqual(self.look(), [("Photos-3-001 (1).zip", 1), ("Photos-001.zip", 3), ("Photos-005", 1)])

    @skipUnless(Path("/usr/bin/xattr").exists(), "Only macOS writes this down")
    def test_where_it_came_from_counts_more_than_its_name(self):
        a = write_jpeg(self.root / "a.jpg", 1)
        for name, address in (("Fotos.zip", "https://photos.google.com/"), ("more.zip", "https://lh3.googleusercontent.com/x"), ("other.zip", "https://notgoogleusercontent.com/x"), ("odd.zip", "https://[")):
            came = plistlib.dumps([address], fmt=plistlib.FMT_BINARY).hex()
            subprocess.run(["xattr", "-wx", "com.apple.metadata:kMDItemWhereFroms", came, str(self.zip(name, ("a.jpg", a)))], check=True)
        self.assertEqual({name for name, _ in self.look()}, {"Fotos.zip", "more.zip"})

    def test_adding_one_leaves_it_alone_and_it_isnt_offered_again(self):
        path = self.zip("Photos-001.zip", ("a.jpg", write_jpeg(self.root / "a.jpg", 1)))
        before = path.read_bytes()
        job, result = self.add(path)
        self.assertEqual((result["added"], self.look()), (1, []))
        self.assertEqual(path.read_bytes(), before)
        Job.objects.filter(id=job.id).update(state=Job.FAILED)
        self.assertEqual(self.look(), [("Photos-001.zip", 1)])

    def test_another_download_with_the_same_name(self):
        """The first one was thrown away. A RAW with a name and a size that were there before is another photo."""
        first, second = write_nef(self.root / "1/DSC_1.NEF", 1), write_nef(self.root / "2/DSC_1.NEF", 2)
        size = max(p.stat().st_size for p in (first, second))
        for p in (first, second):
            p.write_bytes(p.read_bytes().ljust(size, b"\0"))
        path = self.zip("Photos-001.zip", ("DSC_1.NEF", first))
        self.add(path)
        path.unlink()
        self.zip("Photos-001.zip", ("DSC_1.NEF", second), at=4_000_000_000)
        self.assertEqual(self.look(), [("Photos-001.zip", 1)])
        self.assertEqual(self.add(path)[1]["added"], 1)
        self.assertEqual(Media.objects.values("sha256").distinct().count(), 2)
        # The very same one again adds nothing.
        self.assertEqual(self.add(path)[1]["added"], 0)
        self.assertEqual(Media.objects.count(), 2)

    def test_begins_with_the_days_the_trip_has(self):
        self.assertEqual(self.client.get(f"{self.url}/downloads").json()["days"], [])
        self.photos(3)
        self.bring_in()
        days = sorted(m.taken_at.date().isoformat() for m in Media.objects.all())
        self.assertEqual(self.client.get(f"{self.url}/downloads").json()["days"], [days[0], days[-1]])

    def test_a_folder_that_cant_be_read(self):
        with mock.patch("pathlib.Path.iterdir", side_effect=PermissionError):
            self.assertContains(self.client.get(f"{self.url}/downloads"), "System Settings", status_code=400)
        self.folder.rmdir()
        self.assertContains(self.client.get(f"{self.url}/downloads"), "available", status_code=400)

    def test_it_isnt_a_source_of_its_own(self):
        self.assertNotIn("downloads", sources.KINDS)
