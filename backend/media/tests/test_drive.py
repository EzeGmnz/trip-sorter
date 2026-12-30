import errno
import json
import logging
import shutil
from datetime import datetime
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from django.conf import settings
from django.core.management import call_command

from media import files, google
from media.google import load, store
from media.models import DriveFile, Job, Media, Source
from media.sources import get
from media.sources.cloud import Cloud
from media.sources.drive import called, folder_of

from .base import SorterTest, without_early_previews, write_jpeg, write_nef
from .fake_drive import READING, ROOT, SHORTCUT, UPLOADING, FakeDrive

URL = "/api/sources/drive"


class DriveCase(SorterTest):
    """A trip that's signed in to a Drive with a folder for it."""
    def setUp(self):
        super().setUp()
        without_early_previews(self)
        self.drive, self.cloud = FakeDrive(), get(Source.DRIVE)
        self.addCleanup(self.drive.close)
        self.addCleanup(lambda: self.assertEqual(self.drive.forbidden, []))
        self.cloud.access, self.waits = ("", "", 0), []
        for p in (self.drive.pretend(), mock.patch("media.sources.cloud.time.sleep", self.waits.append)):
            p.start()
            self.addCleanup(p.stop)
        self.sign_in()
        self.folder = self.drive.add("Lisbon")

    def leave(self):
        """Press Sign in, and return what Google's page was asked."""
        page = self.post(URL, {"action": "connect", "trip": self.trip.id, "from": "http://localhost:3000"}).json()["page"]
        return {k: v[0] for k, v in parse_qs(urlsplit(page).query).items()}

    def connect(self):
        store("google-app.json", {"client_id": "id", "client_secret": "s"})
        q = self.leave()
        back = self.client.get(f"{URL}/callback", {"state": q["state"], "code": self.drive.allow(q["code_challenge"], q["scope"])})
        self.assertEqual(back["Location"], f"http://localhost:3000/trips/{self.trip.id}/add?connected=drive")

    def account(self):
        return next(s for s in self.client.get("/api/sources").json()["sources"] if s["kind"] == "drive")["account"]

    def look(self, at=""):
        return self.client.get(f"{URL}/folder", {"at": at})

    def fill(self, n=3, folder=None):
        """Puts a few photos in the folder. Returns {ID: what's in it}."""
        return {self.drive.add(p.name, p.read_bytes(), folder or self.folder): p.read_bytes() for p in self.photos(n, self.root / "made")}

    def start(self, location=None):
        r = self.post(f"/api/trips/{self.trip.id}/import", {"kind": "drive", "location": location or self.folder, "label": "Lisbon"})
        self.assertEqual(r.status_code, 200, r.content)

    def work(self):
        """What the worker does with everything waiting. Returns the import."""
        with mock.patch("media.helper.build"), mock.patch("media.analysis.analyze", return_value={}):
            call_command("worker", once=True)
        return Job.objects.filter(kind="import").latest("id")

    def bring(self, location=None):
        self.start(location)
        return self.work()

    def downloads(self):
        return [p for p in (settings.DATA_DIR / "downloads").rglob("*") if p.is_file()]

    def left(self):
        return {p["file"]: p["problem"] for p in self.bring().result["problems"]}


class SigningInTest(DriveCase):
    def test_it_uses_the_same_app_and_asks_only_to_read(self):
        self.assertEqual((self.account()["configured"], self.account()["connected"]), (False, False))
        self.assertContains(self.post(URL, {"action": "connect", "trip": 1}), "Set up Google Drive first", status_code=400)
        path = self.root / "client.json"
        path.write_text(json.dumps({"installed": {"client_id": "id", "client_secret": "s"}}))
        with mock.patch("media.system.choose", return_value=str(path)):
            self.assertTrue(self.post(URL, {"action": "setup"}).json()["account"]["configured"])
        q = self.leave()
        self.assertEqual((q["client_id"], q["scope"], q["access_type"], q["redirect_uri"]), ("id", READING, "offline", "http://127.0.0.1:8000/api/sources/drive/callback"))
        self.connect()
        self.assertEqual((self.account()["connected"], self.account()["name"]), (True, "sam@example.com"))
        self.assertEqual((settings.DATA_DIR / "drive-login.json").stat().st_mode & 0o777, 0o600)

    def test_sign_ins_that_dont_work(self):
        store("google-app.json", {"client_id": "id", "client_secret": "s"})

        def back(**answer):
            return self.client.get(f"{URL}/callback", answer)
        self.assertContains(back(state="guess", code="c"), "expired", status_code=400)
        self.assertIn("problem=cancelled", back(state=self.leave()["state"], error="access_denied")["Location"])
        self.assertIn("problem=failed", back(state=self.leave()["state"], code="made-up")["Location"])
        # Google lets people leave a permission off.
        self.drive.scopes = "openid"
        q = self.leave()
        self.assertIn("problem=permissions", back(state=q["state"], code=self.drive.allow(q["code_challenge"], q["scope"]))["Location"])
        self.assertFalse(self.account()["connected"])

    def test_taking_it_back_never_ends_another_sign_in(self):
        self.connect()
        self.drive.refresh["uploading"] = UPLOADING
        for other in ("google-login.json", google.PICKER):
            store("drive-login.json", {"refresh_token": "reading"})
            store(other, {"refresh_token": "uploading"})
            self.post(URL, {"action": "disconnect"})
            self.assertEqual((self.account()["connected"], "revoke" in self.drive.calls, bool(load(other))), (False, False, True))
            store(other, None)
        self.connect()
        self.post(URL, {"action": "disconnect"})
        self.assertEqual((self.account()["connected"], self.drive.refresh), (False, {}))

    def test_the_others_dont_end_this_one_unseen(self):
        self.connect()
        store(google.PICKER, {"refresh_token": "picking"})
        self.post("/api/sources/google", {"action": "disconnect"})
        self.assertTrue(self.account()["connected"])
        # This one takes back everything at Google.
        store("google-login.json", {"refresh_token": "uploading"})
        with mock.patch("media.google.post_form"):
            google.disconnect()
        self.assertFalse(self.account()["connected"])

    def test_only_the_owner_and_never_an_assistant(self):
        self.connect()
        self.fill(1)
        self.bring()
        from media.assistant.look import importable
        with self.assertRaisesMessage(Exception, "Only the owner imports from Google Drive"):
            importable(self.trip, Source.objects.get().id)
        self.sign_in(self.friend)
        for r in (self.look(), self.post(URL, {"action": "connect", "trip": 1}), self.post(URL, {"action": "disconnect"}), self.post(f"/api/trips/{self.trip.id}/import", {"again": Source.objects.get().id}),
                  self.post(f"/api/trips/{self.trip.id}/import", {"kind": "drive", "location": self.folder})):
            self.assertEqual(r.status_code, 403)

    def test_sign_ins_never_show(self):
        with self.assertLogs(level=logging.DEBUG) as logs:
            logging.getLogger().debug("At least one line")
            self.connect()
            self.fill(1)
            self.drive.fail = {"download": [500] * 5}
            self.bring()
            answers = [self.client.get(u).content.decode() for u in ("/api/sources", f"/api/trips/{self.trip.id}", f"{URL}/folder")]
        secrets = [load("drive-login.json")["refresh_token"], *self.drive.access, *self.drive.refresh]
        said = "\n".join([*logs.output, *answers, json.dumps(list(Job.objects.values("params", "error", "result", "message"))), str(list(Source.objects.values()))])
        self.assertTrue(all(len(s) > 10 for s in secrets))
        self.assertFalse([s for s in secrets if s in said])


class ChoosingTest(DriveCase):
    def test_browsing(self):
        self.connect()
        for name in ("Zoo", "album", ".hidden", "Rejects"):
            self.drive.add(name)
        for name in ("one.JPG", "two.mov", "notes.txt", ".d.jpg"):
            self.drive.add(name, b"x")
        self.drive.add("three", b"x", mime="image/jpeg")
        self.drive.add("binned.jpg", b"x", trashed=True)
        top = self.look().json()
        self.assertEqual(([f["name"] for f in top["folders"]], top["whole"]), (["My Drive", "Shared with me"], False))
        mine = self.look(top["folders"][0]["id"]).json()
        self.assertEqual(([f["name"] for f in mine["folders"]], mine["photos"]), (["album", "Lisbon", "Zoo"], 3))
        self.assertEqual(self.look(mine["folders"][0]["id"]).json(), {"folders": [], "photos": 0})
        self.assertContains(self.look("../Zoo"), "Unknown folder", status_code=400)
        self.assertContains(self.look("1gone567890"), "isn't in Google Drive anymore", status_code=400)

    def test_what_others_share_and_shared_drives(self):
        self.connect()
        theirs = self.drive.add("Alex's photos", parent=None, mine=False, shared=True, with_me=True)
        self.drive.add("a.jpg", b"x", theirs, mine=False)
        team = self.drive.shared_drive("Family")
        inside = self.drive.add("Summer", parent=team)
        self.drive.add("b.jpg", write_jpeg(self.root / "b.jpg").read_bytes(), inside)
        top = self.look().json()["folders"]
        self.assertEqual([f["name"] for f in top], ["My Drive", "Shared with me", "Shared drives"])
        self.assertEqual(self.look(top[1]["id"]).json(), {"folders": [{"id": theirs, "name": "Alex's photos"}], "photos": 0, "whole": False})
        self.assertEqual(self.look(theirs).json()["photos"], 1)
        self.assertEqual(self.look(top[2]["id"]).json()["folders"], [{"id": team, "name": "Family"}])
        self.assertEqual(self.look(team).json()["folders"], [{"id": inside, "name": "Summer"}])
        self.assertEqual(self.bring(team).result["added"], 1)

    def test_a_pasted_link(self):
        self.connect()
        self.drive.add("a.jpg", b"x", self.folder)
        for link in (f"https://drive.google.com/drive/folders/{self.folder}?usp=sharing", f"https://drive.google.com/drive/u/1/folders/{self.folder}", f"drive.google.com/open?id={self.folder}"):
            self.assertEqual(self.look(link).json(), {"folders": [], "photos": 1, "id": self.folder, "name": "Lisbon"})
        self.assertContains(self.look("https://drive.google.com/file/d/1abcdefghijk/view"), "link of one file", status_code=400)
        self.assertContains(self.look("https://example.com/drive/folders/1abcdefghijk"), "link to Google Drive", status_code=400)
        self.assertContains(self.look("https://drive.google.com/drive/my-drive"), "lead to a folder", status_code=400)
        self.assertContains(self.look(f"https://drive.google.com/open?id={self.drive.add('one.jpg', b'x')}"), "That isn't a folder", status_code=400)
        self.assertEqual(folder_of("https://drive.google.com/drive/folders/abc?resourcekey=0-k_1"), "abc/0-k_1")

    def test_a_link_that_needs_its_key(self):
        self.connect()
        old = self.drive.add("Old link", parent=None, resourceKey="0-abc_D", mine=False)
        self.drive.add("a.jpg", write_jpeg(self.root / "a.jpg").read_bytes(), old, resourceKey="0-other", mine=False)
        found = self.look(f"https://drive.google.com/drive/folders/{old}?resourcekey=0-abc_D").json()
        self.assertEqual((found["id"], found["photos"]), (f"{old}/0-abc_D", 1))
        self.assertEqual(self.bring(found["id"]).result["added"], 1)
        self.assertContains(self.look(old), "anymore", status_code=400)

    def test_a_folder_in_the_trash_and_one_that_went(self):
        self.connect()
        self.fill(1)
        self.drive.files[self.folder]["trashed"] = True
        self.assertIn("in Drive's trash", self.bring().error)
        del self.drive.files[self.folder]
        self.assertIn("isn't in Google Drive anymore", self.bring().error)

    def test_when_its_switched_off_at_google(self):
        self.connect()
        self.drive.enabled = False
        self.assertContains(self.look(), "The Google Drive API isn't on yet", status_code=400)
        self.assertIn("isn't on yet", self.bring().error)


class ReadingTest(DriveCase):
    def test_files_arrive_exactly_and_drive_stays_as_it_is(self):
        self.connect()
        inside = self.drive.add("Day 2", parent=self.folder)
        there = {**self.fill(3), self.drive.add("late.jpg", data := write_jpeg(self.root / "late.jpg", 9).read_bytes(), inside): data}
        before = json.dumps(list(self.drive.files.values()), default=repr)
        self.assertEqual(self.bring().result, {"added": 4, "duplicates": 0, "problems": []})
        self.assertEqual({m.in_drive.get().file: Path(m.path).read_bytes() for m in Media.objects.all()}, there)
        self.assertEqual(json.dumps(list(self.drive.files.values()), default=repr), before)
        self.assertEqual(self.downloads(), [])
        self.assertTrue(all(m.managed and "Lisbon/Originals" in m.path for m in Media.objects.all()))
        # What's needed to find exactly this file again.
        d, m = DriveFile.objects.get(name="late.jpg"), Media.objects.get(filename="late.jpg")
        self.assertEqual((d.media, d.digest, d.size, d.folder, d.version, d.ending, d.source.location), (m, m.sha256, m.size, inside, "1", "", self.folder))

    def test_again_only_gets_what_is_new_or_changed(self):
        self.connect()
        there = self.fill()
        self.bring()
        self.drive.calls.clear()
        same = next(i for i in there if self.drive.files[i]["name"] == "DSC_0000.NEF")
        self.drive.replace(same, there[same][:-1] + bytes([there[same][-1] ^ 1]))
        moved = next(i for i in there if i != same)
        self.drive.files[moved] |= {"name": "Better name.NEF", "parents": [self.drive.add("Day 2", parent=self.folder)], "version": 7}
        self.drive.add("new.jpg", write_jpeg(self.root / "new.jpg", 9).read_bytes(), self.folder)
        self.post(f"/api/trips/{self.trip.id}/import", {"again": Source.objects.get().id})
        self.assertEqual(self.work().result["added"], 2)
        self.assertEqual(self.drive.calls.count("download"), 2)
        # Both versions are here, and each knows what it was.
        self.assertEqual(sorted(DriveFile.objects.filter(file=same).values_list("digest", flat=True)), sorted(m.sha256 for m in Media.objects.filter(in_drive__file=same)))
        self.assertEqual(Path(DriveFile.objects.filter(file=same).first().media.path).read_bytes(), there[same])
        d = DriveFile.objects.get(file=moved)
        self.assertEqual((d.name, d.version, d.folder), ("Better name.NEF", "7", self.drive.files[moved]["parents"][0]))
        self.drive.calls.clear()
        self.assertEqual(self.bring().result, {"added": 0, "duplicates": 0, "problems": []})
        self.assertNotIn("download", self.drive.calls)

    def test_a_folder_in_a_folder_that_was_added_before(self):
        self.connect()
        inside = self.drive.add("Day 2", parent=self.folder)
        self.fill(2, inside)
        self.bring(inside)
        self.drive.calls.clear()
        self.assertEqual(self.bring().result, {"added": 0, "duplicates": 0, "problems": []})
        self.assertNotIn("download", self.drive.calls)

    def test_a_copy_that_was_lost_is_brought_back_but_not_what_went_to_the_trash(self):
        self.connect()
        self.fill()
        self.bring()
        lost, trashed, _ = Media.objects.order_by("filename")
        whole = Path(lost.path).read_bytes()
        for m in (lost, trashed):
            Path(m.path).unlink()
        Media.objects.filter(id=trashed.id).update(state=Media.TRASHED)
        self.drive.calls.clear()
        out = self.bring().result
        self.assertEqual((out["restored"], out["added"], Media.objects.count(), self.drive.calls.count("download")), (1, 0, 3, 1))
        lost.refresh_from_db()
        self.assertEqual(Path(lost.path).read_bytes(), whole)

    def test_what_came_from_a_card_isnt_downloaded_and_isnt_taken_for_drives(self):
        self.connect()
        self.fill()
        self.photos(3)
        self.bring_in()
        self.assertEqual(self.bring().result, {"added": 0, "duplicates": 3, "problems": []})
        self.assertNotIn("download", self.drive.calls)
        self.assertFalse(DriveFile.objects.exists())

    def test_two_copies_of_one_photo(self):
        self.connect()
        data = write_jpeg(self.root / "a.jpg").read_bytes()
        first, _ = self.drive.add("a.jpg", data, self.folder), self.drive.add("copy of a.jpg", data, self.folder)
        self.assertEqual(self.bring().result, {"added": 1, "duplicates": 1, "problems": []})
        self.assertEqual(DriveFile.objects.get().file, first)

    # What belongs together

    def raw_and_all(self, **shot):
        shots = {"imageMediaMetadata": {"time": "2026:05:01 10:00:00", "cameraMake": "TEST", "cameraModel": "TEST CAM"}} if not shot else shot
        return {n: self.drive.add(n, d, self.folder, **({} if n.endswith("xmp") else shots)) for n, d in
                (("A.NEF", write_nef(self.root / "A.NEF", 1).read_bytes()), ("a.jpg", write_jpeg(self.root / "a.jpg", 1).read_bytes()), ("A.xmp", b'<x tiff:Orientation="8"/>'))}

    def test_a_raw_brings_its_jpeg_and_sidecar(self):
        self.connect()
        ids = self.raw_and_all()
        self.assertEqual(self.bring().result, {"added": 1, "duplicates": 0, "problems": []})
        m = Media.objects.get()
        self.assertEqual((m.filename, {Path(c).name for c in m.companions}), ("A.NEF", {"A.jpg", "A.xmp"}))
        self.assertEqual({d.ending: (d.file, d.name) for d in m.in_drive.all()}, {"": (ids["A.NEF"], "A.NEF"), ".jpg": (ids["a.jpg"], "a.jpg"), ".xmp": (ids["A.xmp"], "A.xmp")})

    def test_a_jpeg_that_drive_says_nothing_about_yet_shows_and_stays(self):
        self.connect()
        ids = self.raw_and_all(imageMediaMetadata=None)
        self.bring()
        self.assertEqual(sorted(m.filename for m in Media.objects.all()), ["A.NEF", "a.jpg"])
        for name in ("A.NEF", "a.jpg"):
            self.drive.files[ids[name]]["imageMediaMetadata"] = {"time": "2026:05:01 10:00:00", "cameraMake": "TEST", "cameraModel": "TEST CAM"}
        self.assertEqual(self.bring().result, {"added": 0, "duplicates": 0, "problems": []})
        self.assertEqual({d.file: d.media.filename for d in DriveFile.objects.all()}, {ids["A.NEF"]: "A.NEF", ids["A.xmp"]: "A.NEF", ids["a.jpg"]: "a.jpg"})

    def test_a_sidecar_that_comes_later_joins_its_raw(self):
        self.connect()
        self.drive.add("A.NEF", write_nef(self.root / "A.NEF", 1).read_bytes(), self.folder)
        self.bring()
        self.drive.add("A.xmp", b"<x/>", self.folder)
        self.assertEqual(self.bring().result, {"added": 0, "duplicates": 0, "problems": [], "attached": 1})
        self.assertEqual(sorted(DriveFile.objects.values_list("ending", flat=True)), ["", ".xmp"])
        self.drive.calls.clear()
        self.assertEqual(self.bring().result, {"added": 0, "duplicates": 0, "problems": []})
        self.assertNotIn("download", self.drive.calls)

    def test_what_an_interruption_left_out_of_the_notes_is_made_up_for(self):
        self.connect()
        self.raw_and_all()
        self.bring()
        before = sorted(DriveFile.objects.values_list("media", "file", "ending"))
        DriveFile.objects.all().delete()
        self.bring()
        self.assertEqual(sorted(DriveFile.objects.values_list("media", "file", "ending")), before)

    def test_two_files_with_one_name(self):
        self.connect()
        ids = [self.drive.add("IMG_1.jpg", write_jpeg(self.root / f"{n}.jpg", n).read_bytes(), self.folder) for n in range(2)]
        self.drive.add("img_1.JPG", write_jpeg(self.root / "2.jpg", 2).read_bytes(), self.folder)
        self.drive.add("IMG_1.xmp", b"<x/>", self.folder)
        out = self.bring().result
        self.assertEqual(out["added"], 3)
        self.assertEqual([(p["file"], "no telling which" in p["problem"]) for p in out["problems"]], [("IMG_1.xmp", True)])
        self.assertEqual({Path(DriveFile.objects.get(file=i).media.path).read_bytes() == self.drive.files[i]["data"] for i in ids}, {True})
        self.assertEqual([m.companions for m in Media.objects.all()], [[], [], []])

    # What has odd names, or can't come in

    def test_odd_names(self):
        self.connect()
        names = ["Praia / sunset.jpg", "..", "x" * 300 + ".jpg", "Café \u0301.jpg", "a\nb.jpg", "no ending", "'quoted\\'.jpg", "../../up.jpg"]
        there = {self.drive.add(n, d := write_jpeg(self.root / f"{i}.jpg", i).read_bytes(), self.folder, mime="image/jpeg"): d for i, n in enumerate(names)}
        for id in [i for i in there if self.drive.files[i]["name"].startswith(".")]:
            del there[id]
        self.drive.add(".DS_Store", b"x", self.folder)
        self.assertEqual({p["problem"] for p in self.bring().result["problems"]}, {"It's a hidden file"})
        self.assertEqual({d.file: Path(d.media.path).read_bytes() for d in DriveFile.objects.all()}, there)
        originals = files.originals_dir(self.trip, "photo")
        self.assertTrue(all(Path(m.path).parent == originals and Path(m.path).suffix == ".jpg" for m in Media.objects.all()))
        self.assertEqual(called({"name": "x" * 200 + ".nef", "mimeType": "x"}), "x" * 100 + ".nef")
        self.assertEqual(called({"name": "notes.txt", "mimeType": "text/plain"}), "notes.txt")

    def test_what_is_left_out_says_why(self):
        self.connect()
        other = self.drive.add("Elsewhere")
        self.drive.add("in elsewhere.jpg", b"x", other)
        self.drive.add("to a photo.jpg", mime=SHORTCUT, parent=self.folder, shortcutDetails={"targetMimeType": "image/jpeg"})
        self.drive.add("to a folder", mime=SHORTCUT, parent=self.folder, shortcutDetails={"targetMimeType": "application/vnd.google-apps.folder"})
        self.drive.add("Plan", mime="application/vnd.google-apps.document", parent=self.folder)
        self.drive.add("locked.jpg", b"x", self.folder, can={"canDownload": False})
        self.drive.add("no sum.jpg", b"x", self.folder, sums=False)
        self.drive.add("notes.txt", b"x", self.folder)
        self.drive.add("closed", parent=self.folder, can={"canListChildren": False})
        self.drive.add("b.jpg", b"x", self.drive.add("Rejects", parent=self.folder))
        self.drive.add("c.jpg", b"x", self.drive.add("Lisbon", parent=self.folder, appProperties={"tripSorter": "finished"}))
        left = self.left()
        self.assertEqual(left.keys(), {"to a photo.jpg", "to a folder", "Plan", "locked.jpg", "no sum.jpg", "notes.txt", "closed", "Rejects", "Lisbon"})
        for name, word in (("to a photo.jpg", "shortcut"), ("Plan", "Google's own"), ("locked.jpg", "owner"), ("no sum.jpg", "checked"), ("closed", "look inside"), ("Rejects", "name of a folder"), ("Lisbon", "finished copies")):
            self.assertIn(word, left[name])
        self.assertFalse(Media.objects.exists())

    def test_thousands_of_files(self):
        self.connect()
        self.drive.page = 1000
        for n in range(2500):
            self.drive.add(f"{n}.txt", b"x", self.folder)
        self.drive.add("last.jpg", write_jpeg(self.root / "a.jpg").read_bytes(), self.folder)
        self.drive.calls.clear()
        out = self.bring().result
        self.assertEqual((out["added"], sum(p.get("more", 1) for p in out["problems"])), (1, 2500))
        self.assertEqual((self.drive.calls.count("files.list"), self.drive.calls.count("download")), (3, 1))

    def test_the_date_in_drive_is_used_without_one_in_the_file(self):
        self.connect()
        self.drive.add("clip.mov", b"video", self.folder, modifiedTime="2026-05-02T10:00:00.000Z")
        self.bring()
        self.assertEqual(Path(Media.objects.get().path).stat().st_mtime, datetime.fromisoformat("2026-05-02T10:00:00Z").timestamp())

    def test_a_file_with_only_the_older_sum(self):
        self.connect()
        id = self.drive.add("a.jpg", data := write_jpeg(self.root / "a.jpg").read_bytes(), self.folder, sums="md5")
        self.drive.garble = 1
        self.assertEqual(self.bring().result["added"], 1)
        self.assertEqual((Path(Media.objects.get().path).read_bytes(), DriveFile.objects.get().file), (data, id))


class TroubleTest(DriveCase):
    def big(self, size=900_000):
        data = bytes(i * 7 % 251 for i in range(size))
        return self.drive.add("big.mov", data, self.folder), data

    def test_a_dropped_download_goes_on_where_it_stopped(self):
        self.connect()
        _, data = self.big()
        self.drive.cut = [300_000, 300_000]
        self.assertEqual(self.bring().result["problems"], [])
        self.assertEqual(Path(Media.objects.get().path).read_bytes(), data)
        starts = [int(r[6:-1]) for r in self.drive.ranges[1:]]
        self.assertTrue(self.drive.ranges[0] is None and 0 < starts[0] < starts[1] < len(data), starts)

    def test_being_asked_to_slow_down(self):
        """Google does it with two numbers, and one of them also means that something isn't allowed."""
        self.connect()
        self.fill(1)
        self.waits.clear()
        self.drive.fail = {"files.get": [(403, "userRateLimitExceeded")], "files.list": [429, (403, "rateLimitExceeded"), 503], "download": [(403, "userRateLimitExceeded")]}
        self.assertEqual(self.bring().result["added"], 1)
        self.assertEqual((self.waits[0], 7 in self.waits, len(self.waits)), (30, True, 5))
        self.drive.add("b.jpg", b"x", self.folder)
        self.drive.fail = {"files.list": [(403, "rateLimitExceeded")] * 5}
        self.assertIn("too busy right now", self.bring().error)

    def test_no_more_answers_today(self):
        self.connect()
        self.fill(3)
        self.drive.fail = {"download": [500, (403, "dailyLimitExceeded")]}
        job = self.bring()
        self.assertEqual((job.state, "Import again tomorrow" in job.error, self.drive.calls.count("download")), ("failed", True, 2))

    def test_one_file_that_cant_be_sent_doesnt_stop_the_rest(self):
        self.connect()
        self.fill(3)
        for what, said in (((403, "cannotDownloadAbusiveFile"), "harmful"), ((403, "downloadQuotaExceeded"), "Too many people"), ((404, "notFound"), "anymore")):
            Media.objects.all().delete()
            self.drive.fail = {"download": [what]}
            r = self.bring().result
            self.assertEqual((r["added"], len(r["problems"])), (2, 1))
            self.assertIn(said, r["problems"][0]["problem"])

    def test_a_damaged_download_is_never_kept(self):
        self.connect()
        self.fill(1)
        self.drive.garble = 2
        r = self.bring().result
        self.assertEqual((r["added"], r["problems"][0]["problem"]), (0, "It arrived damaged twice, so it was left out"))
        self.assertEqual((self.downloads(), Media.objects.count(), DriveFile.objects.count()), ([], 0, 0))
        self.drive.garble = 1
        self.assertEqual(self.bring().result["added"], 1)

    def test_a_file_that_is_replaced_while_its_copied(self):
        self.connect()
        id, data = self.big()
        new = data[::-1]
        # The first half is of one and the rest of the other.
        self.drive.cut = [300_000]
        self.drive.meanwhile = {"download": [lambda: self.drive.meanwhile.update(download=[lambda: self.drive.replace(id, new)])]}
        r = self.bring().result
        self.assertEqual((r["added"], "replaced in Google Drive" in r["problems"][0]["problem"], self.downloads()), (0, True, []))
        self.assertEqual(self.bring().result["added"], 1)
        self.assertEqual(Path(Media.objects.get().path).read_bytes(), new)

    def test_a_file_that_goes_while_its_copied(self):
        self.connect()
        ids = list(self.fill(2))
        self.drive.meanwhile = {"download": [lambda: self.drive.files.pop(ids[0])]}
        r = self.bring().result
        self.assertEqual((r["added"], len(r["problems"])), (1, 1))

    def test_without_a_connection_it_stops_and_says_so(self):
        self.connect()
        self.fill(3)
        self.start()
        real, left = Path.unlink, [2]

        def then_offline(path, **kwargs):
            real(path, **kwargs)
            if "downloads" in path.parts:
                left[0] -= 1
                if not left[0]:
                    self.drive.close()
        with mock.patch("pathlib.Path.unlink", then_offline):
            job = self.work()
        self.assertRegex(job.error, r"Can't reach Google Drive \(.*\)\. 2 added so far\. Import again")
        # What came is known, also after an import that didn't get to its end.
        self.assertEqual((Media.objects.count(), DriveFile.objects.count()), (2, 2))

    def test_a_list_that_ends_halfway_adds_nothing(self):
        self.connect()
        self.fill(5)
        self.start()
        real = Cloud.ask

        def ask(cloud, url, *args, **kwargs):
            if "pageToken" in url:
                self.drive.fail = {"files.list": [500] * 5}
            return real(cloud, url, *args, **kwargs)
        with mock.patch("media.sources.cloud.Cloud.ask", ask):
            job = self.work()
        self.assertEqual((job.state, Media.objects.count()), ("failed", 0))

    def test_a_sign_in_that_ends_halfway(self):
        """As after 7 days, for a project that Google counts as in testing."""
        self.connect()
        self.fill(3)
        self.drive.meanwhile = {"download": [lambda: self.drive.meanwhile.update(download=[self.drive.end])]}
        job = self.bring()
        self.assertEqual(job.state, "failed")
        self.assertIn("Google Drive needs you to connect it again. 2 added so far. Import again", job.error)
        self.assertFalse(self.account()["connected"])
        again = {"again": Source.objects.get().id}
        self.assertContains(self.post(f"/api/trips/{self.trip.id}/import", again), "Connect Google Drive first", status_code=400)
        self.connect()
        self.post(f"/api/trips/{self.trip.id}/import", again)
        self.assertEqual((self.work().result["added"], Media.objects.count(), DriveFile.objects.count()), (1, 3, 3))

    def test_an_hour_that_is_over_is_renewed(self):
        self.connect()
        self.fill(2)
        self.drive.expire()
        self.assertEqual(self.bring().result["added"], 2)
        self.assertEqual(self.drive.calls.count("token:refresh_token"), 1)

    def test_not_enough_space(self):
        self.connect()
        self.fill(1)
        with mock.patch("shutil.disk_usage", return_value=shutil._ntuple_diskusage(1, 1, 5e9)):
            self.assertIn("free", self.bring().error)
        self.assertNotIn("download", self.drive.calls)

    def test_a_disk_that_fills_up_meanwhile(self):
        self.connect()
        self.big()
        with mock.patch("media.files.os.fsync", side_effect=OSError(errno.ENOSPC, "No space left on device")):
            r = self.bring().result
        self.assertEqual((r["added"], "No space left" in r["problems"][0]["problem"], Media.objects.count()), (0, True, 0))
        self.assertEqual([p for p in settings.PHOTO_TRIPS.rglob("*") if p.is_file()] + self.downloads(), [])
        self.assertEqual(self.bring().result["added"], 1)

    def test_a_redirect_is_never_followed(self):
        """It would take the sign-in with it."""
        self.connect()
        self.fill(1)
        self.drive.fail = {"files.list": [302]}
        self.assertEqual(self.bring().state, "failed")
        self.assertNotIn("elsewhere", " ".join(self.drive.calls))

    def test_the_top_of_drive_can_be_imported_too(self):
        self.connect()
        self.fill(2)
        self.assertEqual(self.bring("root").result["added"], 2)
        self.assertEqual(set(DriveFile.objects.values_list("folder", flat=True)), {self.folder})
        self.assertEqual(self.drive.files[ROOT]["name"], "My Drive")
