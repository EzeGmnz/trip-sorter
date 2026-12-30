import hashlib
import json
import logging
import os
import re
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from django.conf import settings
from django.core.management import call_command

from media import analysis, camera, files, finish, folders, google, importer
from media.google import load, store
from media.models import Job, Media, Source
from media.sources import get
from media.sources.picker import moment, seconds

from .base import SorterTest, picture, quiet, without_early_previews, write_jpeg, write_nef
from .fake_picker import SCOPE, UPLOADING, FakePicker
from .samples import clip
from .test_live import write_still

URL = "/api/sources/google"
TAKEN = datetime(2026, 5, 1, 11).timestamp()


class PickerTest(SorterTest):
    def setUp(self):
        super().setUp()
        without_early_previews(self)
        self.google, self.source = FakePicker(), get(Source.GOOGLE)
        self.addCleanup(self.google.close)
        self.source.access, self.waits = ("", "", 0), []
        for p in (self.google.pretend(), mock.patch("media.sources.cloud.time.sleep", self.waits.append)):
            p.start()
            self.addCleanup(p.stop)
        self.sign_in()
        self.picker = f"/api/trips/{self.trip.id}/picker"

    def leave(self):
        """Press Sign in, and return what Google's page was asked."""
        page = self.post(URL, {"action": "connect", "trip": self.trip.id, "from": "http://localhost:3000"}).json()["page"]
        return {k: v[0] for k, v in parse_qs(urlsplit(page).query).items()}

    def connect(self, uploading=False):
        store("google-app.json", {"client_id": "id", "client_secret": "s"})
        if uploading:
            self.google.refresh["uploading"] = UPLOADING
            store("google-login.json", {"refresh_token": "uploading"})
        q = self.leave()
        back = self.client.get(f"{URL}/callback", {"state": q["state"], "code": self.google.allow(q["code_challenge"], q["scope"])})
        self.assertEqual(back["Location"], f"http://localhost:3000/trips/{self.trip.id}/add?connected=google")

    def account(self):
        return next(s for s in self.client.get("/api/sources").json()["sources"] if s["kind"] == "google")["account"]

    # Signing in

    def test_it_uses_the_same_app_and_asks_only_to_read_what_is_chosen(self):
        self.assertEqual((self.account()["configured"], self.account()["connected"]), (False, False))
        store("google-app.json", {"client_id": "id", "client_secret": "s"})
        self.assertTrue(self.account()["configured"])
        q = self.leave()
        self.assertEqual((q["client_id"], q["scope"], q["access_type"], q["redirect_uri"]), ("id", SCOPE, "offline", "http://127.0.0.1:8000/api/sources/google/callback"))
        self.assertNotIn("include_granted_scopes", q)
        self.connect()
        self.assertTrue(self.account()["connected"])
        self.assertEqual((settings.DATA_DIR / "picker-login.json").stat().st_mode & 0o777, 0o600)

    def test_uploading_stays_connected_whatever_happens_here(self):
        self.connect(uploading=True)
        self.assertEqual(load("google-login.json"), {"refresh_token": "uploading"})
        self.assertTrue(google.status()["connected"])
        # Google would take back both, so this one is only forgotten.
        self.post(URL, {"action": "disconnect"})
        self.assertNotIn("revoke", self.google.calls)
        self.assertEqual((self.account()["connected"], google.status()["connected"], "uploading" in self.google.refresh), (False, True, True))
        self.post(URL, {"action": "setup", "key": ""})
        self.assertTrue(google.status()["connected"])

    def test_without_uploading_disconnecting_takes_it_back_at_google(self):
        self.connect()
        self.post(URL, {"action": "disconnect"})
        self.assertEqual((self.account()["connected"], self.google.refresh), (False, {}))

    def test_disconnecting_uploading_ends_this_too_because_google_does(self):
        self.connect(uploading=True)
        with mock.patch("media.google.REVOKE", f"{self.google.url}/revoke"):
            google.disconnect()
        self.assertEqual((self.google.refresh, self.account()["connected"]), ({}, False))

    def test_the_file_from_google_can_be_chosen_here(self):
        path = self.root / "client.json"
        path.write_text(json.dumps({"installed": {"client_id": "id", "client_secret": "s"}}))
        with mock.patch("media.system.choose", return_value=str(path)):
            self.assertTrue(self.post(URL, {"action": "setup"}).json()["account"]["configured"])

    def test_sign_ins_that_dont_work(self):
        store("google-app.json", {"client_id": "id", "client_secret": "s"})

        def back(**answer):
            return self.client.get(f"{URL}/callback", answer)
        self.assertContains(back(state="guess", code="c"), "expired", status_code=400)
        self.assertIn("problem=cancelled", back(state=self.leave()["state"], error="access_denied")["Location"])
        self.assertIn("problem=failed", back(state=self.leave()["state"], code="made-up")["Location"])
        self.google.scopes = "openid"
        q = self.leave()
        self.assertIn("problem=permissions", back(state=q["state"], code=self.google.allow(q["code_challenge"], q["scope"]))["Location"])
        self.assertFalse(self.account()["connected"])

    # Choosing

    def test_choosing_and_how_far_it_is(self):
        self.assertContains(self.post(self.picker), "Connect Google Photos first", status_code=400)
        self.connect()
        self.google.add("a.jpg", b"x")
        self.assertEqual(self.client.get(self.picker).json(), {"over": True})
        r = self.post(self.picker).json()
        self.assertEqual((r["picked"], r["every"], r["page"]), (False, 3.5, f"{self.google.url}/picker/{r['session']}"))
        # The page was loaded again. Google limits how many of these there are, so it's the same one.
        self.assertEqual(self.post(self.picker).json(), r)
        self.assertEqual(self.google.calls.count("POST sessions"), 1)
        self.google.pick()
        self.assertTrue(self.client.get(self.picker).json()["picked"])

    def test_a_choice_nobody_finished(self):
        self.connect()
        first = self.post(self.picker).json()["session"]
        self.google.stop_waiting = True
        self.assertEqual(self.client.get(self.picker).json(), {"over": True})
        self.assertEqual(self.google.sessions, {})
        self.google.stop_waiting = False
        second = self.post(self.picker).json()["session"]
        self.google.sessions[second]["until"] = 0
        self.assertEqual(self.client.get(self.picker).json(), {"over": True})
        self.assertEqual(len({first, second, self.post(self.picker).json()["session"]}), 3)

    def test_the_picker_isnt_turned_on_at_google(self):
        self.connect()
        self.google.enabled = False
        self.assertContains(self.post(self.picker), "Picker API isn't on yet", status_code=400)
        self.google.enabled = True
        self.assertIn("page", self.post(self.picker).json())

    def test_a_page_that_isnt_googles_is_never_opened(self):
        self.connect()
        with mock.patch.object(type(self.source), "opens", self.source.keeps):
            self.assertContains(self.post(self.picker), "unexpected address", status_code=400)

    # Importing

    def start(self, *ids):
        """Choose in Google Photos and start the import. Returns the session."""
        session = self.post(self.picker).json()["session"]
        self.google.pick(*ids, session=session)
        self.assertTrue(self.client.get(self.picker).json()["picked"])
        r = self.post(f"/api/trips/{self.trip.id}/import", {"kind": "google", "location": session, "label": "Chosen 1 May"})
        self.assertEqual(r.status_code, 200, r.content)
        return session

    def work(self):
        with mock.patch("media.helper.build"), mock.patch("media.analysis.analyze", return_value={}):
            call_command("worker", once=True)
        return Job.objects.filter(kind="import").latest("id")

    def bring(self, *ids):
        self.start(*ids)
        return self.work()

    def again(self):
        self.assertEqual(self.post(f"/api/trips/{self.trip.id}/import", {"again": Source.objects.latest("id").id}).status_code, 200)
        return self.work()

    def offered(self):
        return self.client.get(f"/api/trips/{self.trip.id}").json()["sources"][-1]["again"]

    def fill(self, n=3):
        made = {f"IMG_{i}.JPG": write_jpeg(self.root / f"made/IMG_{i}.JPG", i, when=datetime(2026, 5, 1, 10 + i)).read_bytes() for i in range(n)}
        for i, (name, data) in enumerate(made.items()):
            self.google.add(name, data, taken=TAKEN + i)
        return made

    def downloads(self):
        return [p for p in (settings.DATA_DIR / "downloads").rglob("*") if p.is_file()]

    def here(self):
        return {m.filename: Path(m.path).read_bytes() for m in Media.objects.all()}

    def test_files_arrive_exactly_and_nothing_at_google_changes(self):
        self.connect()
        made, library = self.fill(5), json.dumps(self.google.library, default=repr)
        self.assertEqual(self.bring().result, {"added": 5, "duplicates": 0, "problems": []})
        self.assertEqual((self.here(), self.downloads()), (made, []))
        self.assertEqual({m.sha256 for m in Media.objects.all()}, {hashlib.sha256(d).hexdigest() for d in made.values()})
        self.assertEqual(json.dumps(self.google.library, default=repr), library)
        self.assertEqual({c for c in self.google.calls if c.startswith(("DELETE", "PATCH", "POST"))}, {"POST sessions", "DELETE sessions"})
        # Everything's here, so Google can forget the choice.
        self.assertEqual((self.google.sessions, self.offered()), ({}, False))

    def test_names(self):
        self.connect()
        for name in ("IMG_1.JPG", "IMG_1.JPG", "../../x/evil.jpg", "", "a" * 400 + ".jpg"):
            self.google.add(name, write_jpeg(self.root / "one.jpg", len(self.google.library)).read_bytes())
        self.assertEqual(self.bring().result, {"added": 5, "duplicates": 0, "problems": []})
        self.assertTrue(all(Path(m.path).parent == files.originals_dir(self.trip, "photo") and m.filename.lower().endswith(".jpg") for m in Media.objects.all()))

    def test_chosen_again_only_brings_what_is_new(self):
        self.connect()
        self.fill(2)
        self.bring()
        new = self.google.add("new.jpg", write_jpeg(self.root / "new.jpg", 9).read_bytes())
        # Google never promised the same bytes twice.
        self.google.library["item-0"]["data"] += b"\0"
        self.google.calls.clear()
        self.assertEqual(self.bring("item-0", "item-1", new).result["added"], 1)
        self.assertEqual((self.google.calls.count("file"), Media.objects.count()), (1, 3))

    def test_a_copy_that_got_lost_here_comes_back(self):
        self.connect()
        made = self.fill(1)
        self.bring()
        Path(Media.objects.get().path).unlink()
        self.assertEqual(self.bring().result["restored"], 1)
        self.assertEqual(self.here(), made)

    def test_a_reject_in_the_trash_doesnt_come_back(self):
        self.connect()
        self.fill(1)
        self.bring()
        Path(Media.objects.get().path).unlink()
        Media.objects.update(state=Media.TRASHED)
        self.assertEqual(self.bring().result, {"added": 0, "duplicates": 0, "problems": [], "rejected_before": 1})

    # Next to what's here from a camera

    def test_the_same_bytes_as_from_the_card_are_left_out(self):
        self.connect()
        self.photos(1, maker=write_jpeg)
        self.bring_in()
        self.google.add("DSC_0000.JPG", (self.card / "DCIM/DSC_0000.JPG").read_bytes())
        self.assertEqual(self.bring().result, {"added": 0, "duplicates": 1, "problems": []})

    def test_googles_copy_of_a_photo_from_the_card_stays_beside_it_and_is_told(self):
        self.connect()
        original = write_nef(self.card / "DCIM/DSC_0001.NEF", 1)
        write_jpeg(self.card / "DCIM/DSC_0002.JPG", 2, when=datetime(2026, 5, 1, 12), gps=True)
        self.bring_in()
        before = self.here()
        self.google.add("DSC_0001.jpg", write_jpeg(self.root / "g1.jpg", 1).read_bytes())
        self.google.add("DSC_0002.JPG", write_jpeg(self.root / "g2.jpg", 2, when=datetime(2026, 5, 1, 12)).read_bytes())
        # The same name on another day, and the same second with another name.
        self.google.add("DSC_0001.jpg", write_jpeg(self.root / "g3.jpg", 3, when=datetime(2026, 5, 2, 10)).read_bytes())
        self.google.add("DSC_0009.jpg", write_jpeg(self.root / "g4.jpg", 4).read_bytes())
        r = self.bring().result
        self.assertEqual((r["added"], r["google"]), (4, {"alike": 2, "still": 0}))
        self.assertEqual({k: v for k, v in self.here().items() if k in before}, before)
        self.assertEqual(Path(Media.objects.get(filename="DSC_0001.NEF").path).read_bytes(), original.read_bytes())

    def test_it_never_helps_to_free_a_camera(self):
        self.connect()
        data = write_jpeg(self.root / "a.jpg", 1).read_bytes()
        self.google.add("a.jpg", data)
        self.bring()
        (self.card / "DCIM").mkdir(parents=True)
        (self.card / "DCIM/a.jpg").write_bytes(data)
        self.bring_in()
        self.assertFalse(camera.removable(self.trip).exists())
        # One that came from the card first has only its own copy to count on.
        write_jpeg(self.card / "DCIM/b.jpg", 2, gps=True)
        self.bring_in()
        b = self.google.add("b.jpg", write_jpeg(self.root / "b.jpg", 2).read_bytes())
        self.bring(b)
        self.assertEqual([m.source.kind for m in camera.removable(self.trip)], ["card"])
        self.assertFalse(get(Source.GOOGLE).frees)

    def test_it_counts_as_already_in_google_when_finishing(self):
        self.connect()
        self.fill(2)
        self.bring()
        for m in Media.objects.all():
            analysis.prepare(m)
            m.analyzed = True
            m.save()
        self.vote(["album", "share"])
        finish.finish(self.trip, quiet)
        self.assertEqual(len(folders.album_files(self.trip)[0]), 1)

    # Dates, videos and Live Photos

    def test_dates(self):
        """What a photo says itself comes first, and Google's date is for one that says nothing."""
        self.connect()
        self.google.add("says.jpg", write_jpeg(self.root / "says.jpg", 1, when=datetime(2026, 5, 1, 9)).read_bytes(), taken=TAKEN)
        picture(2).save(self.root / "bare.jpg")
        self.google.add("bare.jpg", (self.root / "bare.jpg").read_bytes(), taken=TAKEN)
        none = self.google.add("none.jpg", write_jpeg(self.root / "none.jpg", 3).read_bytes())
        del self.google.library[none]["json"]["createTime"]
        self.assertEqual(self.bring().result["added"], 3)
        for m in Media.objects.all():
            analysis.prepare(m)
            m.save()
        self.assertEqual(Media.objects.get(filename="says.jpg").taken_at, datetime(2026, 5, 1, 9))
        self.assertEqual(Media.objects.get(filename="bare.jpg").taken_at, datetime.fromtimestamp(TAKEN).replace(microsecond=123456))
        self.assertEqual(int(Path(Media.objects.get(filename="bare.jpg").path).stat().st_mtime), int(TAKEN))

    def test_a_video_is_what_google_makes_of_it(self):
        self.connect()
        clip(self.root / "v.mp4")
        data = (self.root / "v.mp4").read_bytes()
        self.google.add("IMG_1.MOV", data, kind="VIDEO", mime="video/mp4")
        self.assertEqual(self.bring().result["problems"], [])
        m = Media.objects.get()
        # It isn't a MOV anymore.
        self.assertEqual((m.kind, m.filename, Path(m.path).read_bytes()), ("video", "IMG_1.mp4", data))

    def test_when_a_video_was_converted_isnt_when_it_was_taken(self):
        self.connect()
        clip(self.root / "v.mp4")
        self.google.add("v.mp4", (self.root / "v.mp4").read_bytes(), kind="VIDEO", taken=TAKEN)
        self.bring()
        said = {"duration": 1, "width": 1, "height": 1, "frames": [str(self.root / "f.jpg")]}
        write_jpeg(self.root / "f.jpg")
        for created, expected in (("2026-12-30T10:00:00Z", datetime.fromtimestamp(TAKEN).replace(microsecond=123456)), ("2026-05-01T07:30:00+0100", datetime(2026, 5, 1, 7, 30))):
            m = Media.objects.get()
            with mock.patch("media.video.read", return_value={**said, "created": created}):
                analysis.prepare_video(m)
            self.assertEqual(m.taken_at, expected)

    def test_a_video_google_is_still_working_on(self):
        self.connect()
        self.fill(1)
        clip(self.root / "v.mp4")
        slow = self.google.add("v.mp4", (self.root / "v.mp4").read_bytes(), kind="VIDEO", status="PROCESSING")
        self.google.add("w.mp4", b"x", kind="VIDEO", status="FAILED")
        r = self.bring().result
        self.assertEqual((r["added"], {p["file"]: p["problem"].split(".")[0] for p in r["problems"]}),
                         (1, {"v.mp4": "Google is still getting this video ready", "w.mp4": "Google couldn't process this video, so it can't hand it over"}))
        self.google.library[slow]["json"]["mediaFile"]["mediaFileMetadata"]["videoMetadata"]["processingStatus"] = "READY"
        self.assertTrue(self.offered())
        self.assertEqual(self.again().result["added"], 1)

    def test_a_live_photo_comes_as_a_photo_and_that_is_told(self):
        self.connect()
        write_still(self.root / "live.jpg", "ABC")
        self.google.add("live.jpg", (self.root / "live.jpg").read_bytes())
        self.assertEqual(self.bring().result["google"], {"alike": 0, "still": 1})

    # Interruptions

    def test_a_download_that_was_cut_off_starts_over(self):
        self.connect()
        self.google.add("big.mp4", os.urandom(900_000), kind="VIDEO")
        for chunked in (False, True):
            self.google.chunked, self.google.cut = chunked, [300_000, 600_000]
            Media.objects.all().delete()
            self.assertEqual(self.bring().result["problems"], [])
            self.assertEqual(self.here()["big.mp4"], self.google.library["item-0"]["data"])

    def test_one_that_never_arrives_whole_doesnt_stop_the_rest(self):
        self.connect()
        self.fill(3)
        self.google.cut = [100] * 5
        r = self.bring().result
        self.assertEqual((r["added"], r["problems"][0]["file"], self.downloads()), (2, "IMG_0.JPG", []))
        self.assertIn("cut off", r["problems"][0]["problem"])
        self.assertEqual(self.again().result["added"], 1)

    def test_several_in_a_row_that_fail_end_the_import(self):
        self.connect()
        self.fill(5)
        self.google.fail = {"file": [500] * 15}
        job = self.bring()
        self.assertEqual((job.state, Media.objects.count()), ("failed", 0))
        self.assertEqual(self.again().result["added"], 5)

    def test_without_knowing_the_size_nothing_is_kept(self):
        self.connect()
        self.fill(1)
        self.google.sized = False
        r = self.bring().result
        self.assertEqual((r["added"], self.downloads()), (0, []))
        self.assertIn("how large", r["problems"][0]["problem"])

    def test_a_copy_that_isnt_what_arrived_is_never_kept(self):
        self.connect()
        self.fill(1)
        real, wrong = files.hash_file, [1]

        def hash_file(path, *args):
            if "downloads" in str(path) and wrong[0]:
                wrong[0] -= 1
                return "other"
            return real(path, *args)
        with mock.patch("media.files.hash_file", hash_file):
            self.assertEqual(self.bring().result["added"], 1)
            Media.objects.all().delete()
            wrong[0] = 2
            r = self.bring().result
        self.assertEqual((r["added"], r["problems"][0]["problem"]), (0, "It arrived damaged twice, so it was left out"))

    def test_addresses_that_ran_out_are_asked_for_again(self):
        self.connect()
        made = self.fill(3)
        self.start()
        real, seen = type(self.source).receive, []

        def receive(source, file, path):
            seen.append(file.id)
            if len(seen) == 2:
                # An hour went by. The second time Google ends them earlier than it says.
                self.google.stale()
                source.since -= 3700
            if len(seen) == 3:
                self.google.stale()
                source.since -= 120
            return real(source, file, path)
        with mock.patch.object(type(self.source), "receive", receive):
            self.assertEqual(self.work().result["problems"], [])
        self.assertEqual(self.here(), made)
        # Two pages each time.
        self.assertEqual(self.google.calls.count("GET mediaItems"), 6)

    def test_addresses_are_renewed_before_they_run_out(self):
        """A long video still has to arrive with the address it got."""
        self.connect()
        self.fill(2)
        self.start()
        with mock.patch("media.sources.picker.FRESH", -1):
            self.assertEqual(self.work().result["added"], 2)
        self.assertEqual(self.google.calls.count("GET mediaItems"), 3)

    def test_a_file_google_refuses_isnt_asked_for_forever(self):
        self.connect()
        self.fill(2)
        self.google.fail = {"file": [403]}
        r = self.bring().result
        self.assertEqual((r["added"], len(r["problems"]), self.google.calls.count("GET mediaItems")), (1, 1, 1))

    def test_the_choice_runs_out_halfway(self):
        self.connect()
        self.fill(3)
        session = self.start()
        real, seen = type(self.source).receive, []

        def receive(source, file, path):
            seen.append(file.id)
            if len(seen) == 3:
                self.google.stale()
                self.google.sessions[session]["until"] = 0
                source.since -= 3700
            return real(source, file, path)
        with mock.patch.object(type(self.source), "receive", receive):
            job = self.work()
        self.assertEqual((job.state, Media.objects.count()), ("failed", 2))
        self.assertRegex(job.error, r"time is over\. 2 added so far\. Choose the photos in Google Photos again")
        self.assertNotIn("Import again", job.error)
        store(self.source.spot_of(session), {**load(self.source.spot_of(session)), "until": 0})
        self.assertFalse(self.offered())
        self.assertContains(self.post(f"/api/trips/{self.trip.id}/import", {"again": Source.objects.get().id}), "Choose the photos", status_code=400)
        self.assertEqual(self.bring().result["added"], 1)
        self.assertEqual(Media.objects.count(), 3)

    def test_an_interrupted_import_goes_on_after_a_restart(self):
        self.connect()
        made = self.fill(3)
        self.start()
        real, seen = type(self.source).take, []

        def take(source, answer, path):
            seen.append(path)
            if len(seen) == 2:
                path.write_bytes(b"half")
                raise KeyboardInterrupt
            return real(source, answer, path)
        with mock.patch.object(type(self.source), "take", take), self.assertRaises(KeyboardInterrupt):
            self.work()
        self.assertIn("Interrupted", self.work().error)
        self.google.calls.clear()
        self.assertEqual(self.again().result["added"], 2)
        self.assertEqual((self.google.calls.count("file"), self.here(), self.downloads()), (2, made, []))

    def test_the_same_choice_imported_twice(self):
        """Two pages were open, and both saw that the owner was done."""
        self.connect()
        self.fill(2)
        session = self.start()
        self.post(f"/api/trips/{self.trip.id}/import", {"kind": "google", "location": session})
        self.assertEqual((self.work().state, self.work().result["added"], Media.objects.count()), ("done", 0, 2))

    def test_stopped_halfway_and_carried_on(self):
        self.connect()
        made = self.fill(1)
        self.google.add("huge.mp4", os.urandom(3_000_000), kind="VIDEO", taken=TAKEN + 9)
        hanging, done = threading.Event(), threading.Event()
        self.addCleanup(done.set)
        self.google.hang = (1_000_000, hanging, done)
        self.start()
        job = Job.objects.latest("id")
        with mock.patch("media.sources.cloud.stop.EVERY", .02), mock.patch("media.management.commands.worker.asked", lambda job: hanging.is_set()):
            real = Job.objects.filter(id=job.id)
            with mock.patch("media.importer.Importer.told", lambda i: real.update(state=Job.STOPPING) and {"added": i.added, "duplicates": 0, "problems": []}):
                began = time.monotonic()
                job = self.work_for(job)
        self.assertLess(time.monotonic() - began, 10)
        self.assertEqual((job.state, self.here(), self.downloads()), ("stopped", made, []))
        self.google.hang = None
        self.assertEqual(self.again().result["added"], 1)

    def work_for(self, job):
        self.work()
        job.refresh_from_db()
        return job

    def test_no_network(self):
        self.connect()
        self.fill(2)
        self.start()
        self.google.close()
        job = self.work()
        self.assertEqual(job.state, "failed")
        self.assertRegex(job.error, r"Can't reach Google Photos \(.*\)\. Nothing was added\. Import again")

    def test_not_enough_space(self):
        self.connect()
        self.fill(3)
        with mock.patch("shutil.disk_usage", return_value=shutil._ntuple_diskusage(1, 1, 5e9 + 100)):
            job = self.bring()
        self.assertEqual((job.state, self.downloads(), self.google.calls.count("file")), ("failed", [], 1))
        self.assertIn("free", job.error)
        self.assertEqual(self.again().result["added"], 3)

    def test_a_disk_that_fills_up_meanwhile(self):
        self.connect()
        self.fill(2)
        real = open

        def full(path, mode="r", *args, **kwargs):
            out = real(path, mode, *args, **kwargs)
            if "downloads" in str(path) and mode == "wb":
                write = mock.Mock(wraps=out)
                write.__enter__ = lambda s: s
                write.__exit__ = lambda s, *a: out.close()
                write.write.side_effect = OSError(28, "No space left on device")
                return write
            return out
        with mock.patch("media.sources.picker.open", full, create=True):
            job = self.bring()
        self.assertEqual((job.state, self.downloads(), Media.objects.count()), ("failed", [], 0))
        self.assertIn("No space left", job.error)

    def test_busy_servers(self):
        self.connect()
        self.fill(1)
        self.start()
        self.google.fail = {"mediaItems": [429, 503], "file": [500]}
        self.waits.clear()
        self.assertEqual(self.work().result["added"], 1)
        # Google asks for 30 seconds at least.
        self.assertEqual(self.waits[0], 30)

    # The sign-in

    def test_a_sign_in_that_ran_out_is_renewed_and_one_taken_away_is_asked_for_again(self):
        self.connect(uploading=True)
        self.fill(2)
        self.start("item-0")
        self.google.expire()
        self.assertEqual(self.work().result["added"], 1)
        session = self.start()
        for token in [t for t, scope in self.google.refresh.items() if scope == SCOPE]:
            del self.google.refresh[token]
        self.google.expire()
        self.assertIn("connect it again", self.work().error)
        self.assertEqual((self.account()["connected"], google.status()["connected"]), (False, True))
        self.connect()
        self.assertIn(session, self.google.sessions)
        self.assertEqual(self.again().result["added"], 1)

    def test_the_sign_in_only_goes_to_google(self):
        self.connect()
        self.fill(1)
        other = FakePicker()
        self.addCleanup(other.close)
        self.google.moved = other.url
        self.assertEqual((self.bring().result["added"], other.calls), (0, []))
        with mock.patch.object(type(self.source), "keeps", re.compile("nothing")):
            self.assertIn("unexpected address", self.again().result["problems"][0]["problem"])
        # To another place of Google's it does.
        self.google.moved = self.google.url
        self.assertEqual(self.again().result["added"], 1)

    def test_sign_ins_never_show(self):
        with self.assertLogs(level=logging.DEBUG) as logs:
            logging.getLogger().debug("At least one line")
            self.connect()
            self.fill(1)
            self.google.fail = {"file": [500] * 5}
            self.bring()
            answers = [self.client.get(u).content.decode() for u in ("/api/sources", f"/api/trips/{self.trip.id}", self.picker, "/api/google")]
        secrets = [load("picker-login.json")["refresh_token"], *self.google.access]
        said = "\n".join([*logs.output, *answers, json.dumps(list(Job.objects.values("params", "error", "result", "message"))), str(list(Source.objects.values())), str(list(Media.objects.values()))])
        self.assertFalse([s for s in secrets if s in said])

    def test_how_google_writes_times(self):
        self.assertEqual([seconds(s, 5) for s in ("3.5s", "0s", "", None, "soon")], [3.5, 0, 5, 5, 5])
        self.assertEqual([moment(s) for s in ("1970-01-01T00:00:10.123456789Z", "yesterday", None, "2026-05-01T09:00:00")], [10.123456, None, None, None])


class AddressesTest(SorterTest):
    def test_what_is_googles(self):
        kind = type(get(Source.GOOGLE))
        for url, ok in (("https://lh3.googleusercontent.com/p/x", True), ("https://video-downloads.googleusercontent.com/x", True), ("http://lh3.googleusercontent.com/x", False),
                        ("https://lh3.googleusercontent.com.evil.com/x", False), ("https://evil.com/lh3.googleusercontent.com/", False), ("https://1.2.3.4.bc.googleusercontent.com/x", False),
                        ("https://a@evil.com/.googleusercontent.com/", False), ("https://lh3.googleusercontent.com:8080/x", False)):
            self.assertEqual(bool(kind.keeps.match(url)), ok, url)
        self.assertTrue(kind.opens.match("https://photos.google.com/picker/x"))
        self.assertFalse(kind.opens.match("javascript:alert(1)//https://photos.google.com/"))
