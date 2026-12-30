import subprocess
from pathlib import Path
from unittest import mock, skipUnless

from media import camera, importer, making, sources, titles
from media.models import Media, Source
from media.sources.airdrop import received

from .base import SorterTest, quiet, write_jpeg, write_nef


def arrive(path, at, program="sharingd"):
    """Mark a file the way macOS does. Any program can write this note on its own files."""
    subprocess.run(["xattr", "-w", "com.apple.quarantine", f"0081;{at:x};{program};1234", str(path)], check=True)
    return path


@skipUnless(Path("/usr/bin/xattr").exists(), "AirDrop only comes to a Mac")
class AirDropTest(SorterTest):
    def setUp(self):
        super().setUp()
        self.folder = self.root / "Downloads"
        self.folder.mkdir()
        self.sign_in()
        self.url = f"/api/trips/{self.trip.id}"

    def look(self):
        return [(d["from"], d["count"]) for d in self.client.get(f"{self.url}/airdrop").json()["deliveries"]]

    def add(self, *only):
        r = self.post(f"{self.url}/import", {"kind": "airdrop", "location": str(self.folder), "label": "AirDrop", **({"only": only} if only else {})})
        self.assertEqual(r.status_code, 200, r.content)
        job = self.trip.jobs.latest("id")
        return importer.run(Source.objects.get(id=job.params["source"]), quiet, job.params.get("only"))

    def everything(self):
        return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.folder.rglob("*") if p.is_file()}

    def test_offers_only_what_airdrop_brought(self):
        arrive(write_jpeg(self.folder / "IMG_1.jpg", 1), 1000)
        arrive(write_jpeg(self.folder / "IMG_2.jpg", 2), 1300)
        arrive(write_jpeg(self.folder / "IMG_3.jpg", 3), 9000)
        arrive(write_jpeg(self.folder / "meme.jpg", 4), 9000, "Safari")
        write_jpeg(self.folder / "own.jpg", 5)
        (self.folder / "report.pdf").write_text("x")
        arrive(self.folder / "report.pdf", 9000)
        self.assertEqual(self.look(), [])
        self.assertEqual(self.client.get(f"{self.url}/airdrop").json()["folder"], "")
        self.post(f"{self.url}/airdrop", {"folder": str(self.folder)})
        self.assertEqual(self.look(), [(9000, 1), (1000, 2)])

    def test_title_pictures_arent_offered(self):
        """Someone can send a whole album back."""
        self.post(f"{self.url}/airdrop", {"folder": str(self.folder)})
        making.save_jpeg(titles.picture("Sintra", ""), titles.details(None), self.folder / "00 Sintra.jpg", place=False)
        arrive(self.folder / "00 Sintra.jpg", 1000)
        self.assertEqual(self.look(), [])
        self.assertEqual(self.add()["added"], 0)

    def test_adding_one_delivery_leaves_the_folder_alone(self):
        self.post(f"{self.url}/airdrop", {"folder": str(self.folder)})
        for i, at in enumerate((1000, 1001, 9000)):
            arrive(write_nef(self.folder / f"IMG_{i}.NEF", i), at)
        before = self.everything()
        self.assertEqual(Media.objects.count(), 0)
        self.assertEqual(self.add(1000, 1001)["added"], 2)
        self.assertEqual(self.everything(), before)
        self.assertEqual({m.filename for m in Media.objects.all()}, {"IMG_0.NEF", "IMG_1.NEF"})
        self.assertTrue(all(m.managed and "Lisbon/Originals" in m.path for m in Media.objects.all()))
        self.assertEqual(self.look(), [(9000, 1)])
        self.assertFalse(camera.removable(self.trip).exists())

    def test_what_a_trip_has_isnt_offered(self):
        self.post(f"{self.url}/airdrop", {"folder": str(self.folder)})
        card = self.photos(1)[0]
        self.bring_in()
        (self.folder / "copy.NEF").write_bytes(card.read_bytes())
        arrive(self.folder / "copy.NEF", 1000)
        self.assertEqual(self.look(), [])

    def test_a_folder_that_was_sent_whole(self):
        self.post(f"{self.url}/airdrop", {"folder": str(self.folder)})
        (self.folder / "Beach").mkdir()
        write_jpeg(self.folder / "Beach/IMG_1.jpg", 1)
        arrive(self.folder / "Beach", 1000)
        self.assertEqual(self.look(), [(1000, 1)])

    def test_only_the_folder_that_was_chosen(self):
        for location in ("", "/", str(self.folder)):
            self.assertEqual(self.post(f"{self.url}/import", {"kind": "airdrop", "location": location}).status_code, 400, location)
        self.assertEqual(self.post(f"{self.url}/airdrop", {"folder": "/nowhere"}).status_code, 400)
        self.sign_in(self.friend)
        self.assertEqual(self.client.get(f"{self.url}/airdrop").status_code, 403)

    def test_macos_keeps_the_folder_closed(self):
        self.post(f"{self.url}/airdrop", {"folder": str(self.folder)})
        with mock.patch("pathlib.Path.iterdir", side_effect=PermissionError):
            self.assertContains(self.client.get(f"{self.url}/airdrop"), "System Settings", status_code=400)

    def test_notes_that_arent_what_they_should_be(self):
        p = self.folder / "a.jpg"
        p.write_bytes(b"x")
        self.assertIsNone(received(p))
        self.assertIsNone(received(self.folder / "gone.jpg"))
        subprocess.run(["xattr", "-w", "com.apple.quarantine", "nonsense", str(p)], check=True)
        self.assertIsNone(received(p))

    def test_not_on_a_server(self):
        kinds = lambda: {k.id for k in sources.offered()}  # noqa: E731
        self.assertLessEqual({"airdrop", "card", "camera", "phone"}, kinds())
        with mock.patch("media.system.MAC", False):
            self.assertEqual(kinds(), {"phone", "dropbox", "folder", "takeout"})
