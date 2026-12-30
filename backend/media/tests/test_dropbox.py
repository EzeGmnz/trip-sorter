import json
import logging
import shutil
from datetime import datetime
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from django.conf import settings
from django.core.management import call_command

from media import importer
from media.auth import UserError
from media.google import load, store
from media.models import Job, Media, Source
from media.sources import get
from media.sources.cloud import Cloud

from .base import SorterTest, without_early_previews, write_jpeg, write_nef
from .fake_dropbox import FakeDropbox, content_hash

URL = "/api/sources/dropbox"


class DropboxTest(SorterTest):
    def setUp(self):
        super().setUp()
        without_early_previews(self)
        self.dropbox, self.cloud = FakeDropbox(), get(Source.DROPBOX)
        self.addCleanup(self.dropbox.close)
        self.cloud.access = ("", "", 0)
        self.waits = []
        for p in (self.dropbox.pretend(), mock.patch("media.sources.cloud.time.sleep", self.waits.append)):
            p.start()
            self.addCleanup(p.stop)
        self.sign_in()

    # Signing in

    def leave(self):
        """Press Connect, and return what the sign-in page was asked."""
        page = self.post(URL, {"action": "connect", "trip": self.trip.id, "from": "http://localhost:3000"}).json()["page"]
        return {k: v[0] for k, v in parse_qs(urlsplit(page).query).items()}

    def connect(self):
        store("dropbox-app.json", {"key": "testkey12345"})
        q = self.leave()
        back = self.client.get(f"{URL}/callback", {"state": q["state"], "code": self.dropbox.allow(q["code_challenge"], q["scope"])})
        self.assertEqual(back["Location"], f"http://localhost:3000/trips/{self.trip.id}/add?connected=dropbox")

    def account(self):
        return next(s for s in self.client.get("/api/sources").json()["sources"] if s["kind"] == "dropbox")["account"]

    def test_setup_sign_in_and_disconnect(self):
        self.assertEqual((self.account()["configured"], self.account()["connected"]), (False, False))
        self.assertContains(self.post(URL, {"action": "connect", "trip": 1}), "Set up Dropbox first", status_code=400)
        for bad in ("", "short", "two words here", "<script>"):
            self.assertEqual(self.post(URL, {"action": "setup", "key": bad}).status_code, 400)
        self.post(URL, {"action": "setup", "key": " testkey12345 \n"})
        q = self.leave()
        self.assertEqual((q["client_id"], q["response_type"], q["code_challenge_method"], q["token_access_type"], q["redirect_uri"]),
                         ("testkey12345", "code", "S256", "offline", "http://localhost:3000/api/sources/dropbox/callback"))
        self.connect()
        self.assertEqual((self.account()["connected"], self.account()["name"]), (True, "sam@example.com"))
        self.assertEqual((settings.DATA_DIR / "dropbox-login.json").stat().st_mode & 0o777, 0o600)
        self.post(URL, {"action": "disconnect"})
        self.assertEqual((self.account()["configured"], self.account()["connected"], self.dropbox.refresh), (True, False, {}))

    def test_only_asks_to_read(self):
        store("dropbox-app.json", {"key": "testkey12345"})
        self.assertEqual({s.split(".")[-1] for s in self.leave()["scope"].split()}, {"read"})

    def test_sign_ins_that_dont_work(self):
        store("dropbox-app.json", {"key": "testkey12345"})

        def back(**answer):
            return self.client.get(f"{URL}/callback", answer)
        self.assertContains(back(state="guess", code="c"), "expired", status_code=400)
        q = self.leave()
        self.assertContains(back(state="guess", code="c"), "expired", status_code=400)
        self.assertIn("problem=cancelled", back(state=q["state"], error="access_denied")["Location"])
        self.assertContains(back(state=q["state"], code="c"), "expired", status_code=400)
        q = self.leave()
        self.assertIn("problem=failed", back(state=q["state"], code="made-up")["Location"])
        self.dropbox.scopes = "files.metadata.read"
        q = self.leave()
        self.assertIn("problem=permissions", back(state=q["state"], code=self.dropbox.allow(q["code_challenge"], q["scope"]))["Location"])
        q = self.leave()
        with mock.patch("media.sources.cloud.time.time", return_value=9e9):
            self.assertContains(back(state=q["state"], code="c"), "expired", status_code=400)
        self.assertFalse(self.account()["connected"])

    def test_from_a_phone_it_opens_on_the_mac(self):
        store("dropbox-app.json", {"key": "testkey12345"})
        with mock.patch("media.system.open_page") as opened:
            r = self.post(URL, {"action": "connect", "trip": self.trip.id, "from": "http://192.168.1.5:3000"})
        self.assertEqual(r.json(), {"opened": True})
        self.assertIn("/oauth2/authorize?", opened.call_args[0][0])

    def test_only_the_owner(self):
        self.connect()
        self.sign_in(self.friend)
        for r in (self.client.get("/api/sources"), self.client.get(f"{URL}/folder"), self.post(URL, {"action": "disconnect"})):
            self.assertEqual(r.status_code, 403)
        self.assertEqual(self.client.get("/api/sources/card/callback").status_code, 404)

    # Choosing

    def test_browsing(self):
        self.connect()
        for path in ("/Zoo/a.jpg", "/album/b.jpg", "/.hidden/c.jpg", "/one.JPG", "/two.mov", "/notes.txt", "/.d.jpg"):
            self.dropbox.add(path, b"x")
        top = self.client.get(f"{URL}/folder").json()
        self.assertEqual(([f["name"] for f in top["folders"]], top["photos"]), (["album", "Zoo"], 2))
        self.assertEqual(self.client.get(f"{URL}/folder", {"at": top["folders"][1]["id"]}).json(), {"folders": [], "photos": 1})
        self.assertContains(self.client.get(f"{URL}/folder", {"at": "/Zoo"}), "Unknown folder", status_code=400)
        self.assertContains(self.client.get(f"{URL}/folder", {"at": "id:gone"}), "anymore", status_code=400)

    # Importing

    def fill(self, n=3):
        """A folder with a few photos. Returns their bytes by name."""
        files = {p.name: p.read_bytes() for p in self.photos(n, self.root / "made")}
        for name, data in files.items():
            self.dropbox.add(f"/Trips/Lisbon/{name}", data)
        return files

    def start(self, folder="/trips/lisbon"):
        location = self.dropbox.entries[folder]["id"]
        r = self.post(f"/api/trips/{self.trip.id}/import", {"kind": "dropbox", "location": location, "label": "Lisbon"})
        self.assertEqual(r.status_code, 200, r.content)

    def work(self):
        """What the worker does with everything waiting. Returns the import."""
        with mock.patch("media.helper.build"), mock.patch("media.analysis.analyze", return_value={}):
            call_command("worker", once=True)
        return Job.objects.filter(kind="import").latest("id")

    def bring(self, **kwargs):
        self.start(**kwargs)
        return self.work()

    def downloads(self):
        return [p for p in (settings.DATA_DIR / "downloads").rglob("*") if p.is_file()]

    def test_files_arrive_exactly_and_dropbox_is_only_read(self):
        self.connect()
        files = self.fill()
        before = {k: dict(v) for k, v in self.dropbox.entries.items()}
        self.assertEqual(self.bring().result, {"added": 3, "duplicates": 0, "problems": []})
        self.assertEqual({m.filename: Path(m.path).read_bytes() for m in Media.objects.all()}, files)
        self.assertEqual(self.dropbox.entries, before)
        self.assertEqual(self.downloads(), [])
        self.assertTrue(all(m.managed and "Lisbon/Originals" in m.path for m in Media.objects.all()))

    def test_again_only_gets_what_is_new_or_changed(self):
        self.connect()
        files = self.fill()
        self.bring()
        self.dropbox.calls.clear()
        self.dropbox.entries["/trips/lisbon"]["name"] = "Portugal"
        same = files["DSC_0000.NEF"]
        self.dropbox.add("/Trips/Lisbon/DSC_0000.NEF", same[:-1] + bytes([same[-1] ^ 1]))
        self.dropbox.add("/Trips/Lisbon/Day 2/new.jpg", write_jpeg(self.root / "new.jpg", 9).read_bytes())
        source = Source.objects.get()
        self.post(f"/api/trips/{self.trip.id}/import", {"again": source.id})
        self.assertEqual(self.work().result["added"], 2)
        self.assertEqual(self.dropbox.calls.count("files/download"), 2)
        self.assertEqual(Path(Media.objects.get(filename="DSC_0000.NEF").path).read_bytes(), same)
        self.assertEqual(self.work().result["added"], 2)

    def test_a_copy_that_was_lost_is_brought_back_but_not_what_went_to_the_trash(self):
        self.connect()
        self.fill()
        self.bring()
        lost, trashed, _ = Media.objects.order_by("filename")
        whole = Path(lost.path).read_bytes()
        for m in (lost, trashed):
            Path(m.path).unlink()
        Media.objects.filter(id=trashed.id).update(state=Media.TRASHED)
        self.dropbox.calls.clear()
        out = self.bring().result
        self.assertEqual((out["restored"], out["added"], Media.objects.count(), self.dropbox.calls.count("files/download")), (1, 0, 3, 1))
        lost.refresh_from_db()
        self.assertEqual(Path(lost.path).read_bytes(), whole)

    def test_what_the_trip_has_from_a_card_isnt_downloaded(self):
        self.connect()
        self.fill()
        self.photos(3)
        self.bring_in()
        self.assertEqual(self.bring().result, {"added": 0, "duplicates": 3, "problems": []})
        self.assertNotIn("files/download", self.dropbox.calls)

    def test_a_raw_brings_its_sidecar_and_a_jpeg_that_cant_be_compared_yet_isnt_hidden(self):
        self.connect()
        for name, data in (("A.NEF", write_nef(self.root / "A.NEF", 1).read_bytes()), ("a.jpg", write_jpeg(self.root / "a.jpg", 1).read_bytes()), ("A.xmp", b'<x tiff:Orientation="8"/>')):
            self.dropbox.add(f"/Trips/Lisbon/{name}", data)
        self.bring()
        self.assertEqual(sorted(m.filename for m in Media.objects.all()), ["A.NEF", "a.jpg"])
        m = Media.objects.get(filename="A.NEF")
        self.assertEqual({Path(c).name for c in m.companions}, {"A.xmp"})
        self.assertEqual(next(Path(c).read_text() for c in m.companions if c.endswith("xmp")), '<x tiff:Orientation="8"/>')

    def test_a_sidecar_that_comes_later_joins_its_raw(self):
        self.connect()
        self.dropbox.add("/Trips/Lisbon/A.NEF", write_nef(self.root / "A.NEF", 1).read_bytes())
        self.bring()
        self.dropbox.add("/Trips/Lisbon/A.xmp", b"<x/>")
        self.assertEqual(self.bring().result, {"added": 0, "duplicates": 0, "problems": [], "attached": 1})
        self.assertEqual(Path(Media.objects.get().companions[0]).read_bytes(), b"<x/>")
        self.dropbox.calls.clear()
        self.assertEqual(self.bring().result, {"added": 0, "duplicates": 0, "problems": []})
        self.assertNotIn("files/download", self.dropbox.calls)

    def test_folders_the_app_makes_and_other_files_are_left_out(self):
        self.connect()
        for path in ("Rejects/a.jpg", "Photos.photoslibrary/b.jpg", ".cache/c.jpg", "notes.txt", "Day 1/._d.jpg", "Day 1/rejects/e.jpg"):
            self.dropbox.add(f"/Trips/Lisbon/{path}", path.encode())
        self.bring()
        self.assertEqual([m.filename for m in Media.objects.all()], ["e.jpg"])

    def test_the_date_in_dropbox_is_used_without_one_in_the_file(self):
        self.connect()
        self.dropbox.add("/Trips/Lisbon/clip.mov", b"video", modified="2026-05-02T10:00:00Z")
        self.bring()
        self.assertEqual(Path(Media.objects.get().path).stat().st_mtime, datetime.fromisoformat("2026-05-02T10:00:00Z").timestamp())

    # Interruptions

    def big(self, size=900_000):
        data = bytes(i * 7 % 251 for i in range(size))
        self.dropbox.add("/Trips/Lisbon/big.mov", data)
        return data

    def test_a_dropped_download_goes_on_where_it_stopped(self):
        self.connect()
        data = self.big()
        self.dropbox.cut = [300_000, 300_000]
        self.assertEqual(self.bring().result["problems"], [])
        self.assertEqual(Path(Media.objects.get().path).read_bytes(), data)
        self.assertEqual(self.dropbox.ranges[0], None)
        starts = [int(r[6:-1]) for r in self.dropbox.ranges[1:]]
        self.assertTrue(0 < starts[0] < starts[1] < len(data), starts)

    def test_an_interrupted_import_goes_on_after_a_restart(self):
        self.connect()
        self.fill(1)
        data = self.big()
        self.start()
        self.dropbox.cut = [1 << 30, 600_000]
        with mock.patch("media.sources.cloud.Cloud.ask", autospec=True, side_effect=self.closed_after(downloads=2)), self.assertRaises(KeyboardInterrupt):
            self.work()
        self.assertEqual([p.stat().st_size > 0 for p in self.downloads()], [True])
        left = self.downloads()[0].stat().st_size
        self.assertIn("Interrupted", self.work().error)
        self.post(f"/api/trips/{self.trip.id}/import", {"again": Source.objects.get().id})
        self.assertEqual(self.work().result["added"], 1)
        self.assertIn(f"bytes={left}-", self.dropbox.ranges)
        self.assertEqual(Path(Media.objects.get(filename="big.mov").path).read_bytes(), data)
        self.assertEqual(self.downloads(), [])

    def closed_after(self, downloads):
        """The real thing, until the window is closed in the middle of this download."""
        real, seen = Cloud.ask, []

        def ask(cloud, url, *args, **kwargs):
            if url.endswith("files/download"):
                seen.append(url)
                if len(seen) == downloads:
                    use = kwargs["use"]

                    def stop(r):
                        use(r)
                        raise KeyboardInterrupt
                    kwargs["use"] = stop
            return real(cloud, url, *args, **kwargs)
        return ask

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
                    self.dropbox.close()
        with mock.patch("pathlib.Path.unlink", then_offline):
            job = self.work()
        self.assertEqual(job.state, "failed")
        self.assertRegex(job.error, r"Can't reach Dropbox \(.*\)\. 2 added so far\. Import again")
        self.assertEqual(Media.objects.count(), 2)
        self.assertTrue(Job.objects.filter(kind="analyze", state="done").exists())

    def test_busy_and_failing_servers(self):
        self.connect()
        self.fill(1)
        self.waits.clear()
        self.dropbox.fail = {"files/list_folder": [429, 500], "files/download": [503]}
        self.assertEqual(self.bring().result["added"], 1)
        self.assertEqual(self.waits[0], 7)

    def test_one_file_that_cant_be_sent_doesnt_stop_the_rest(self):
        self.connect()
        self.fill(3)
        self.dropbox.fail = {"files/download": [500] * 5}
        r = self.bring().result
        self.assertEqual((r["added"], [p["file"] for p in r["problems"]]), (2, ["DSC_0000.NEF"]))
        self.dropbox.fail = {"files/download": [409]}
        self.post(f"/api/trips/{self.trip.id}/import", {"again": Source.objects.get().id})
        self.assertEqual(len(self.work().result["problems"]), 1)

    def test_a_damaged_download_is_never_kept(self):
        self.connect()
        self.fill(1)
        self.dropbox.garble = 2
        r = self.bring().result
        self.assertEqual((r["added"], r["problems"][0]["problem"]), (0, "It arrived damaged twice, so it was left out"))
        self.assertEqual((self.downloads(), Media.objects.count()), ([], 0))
        self.dropbox.garble = 1
        self.assertEqual(self.bring().result["added"], 1)

    def test_a_server_that_starts_over(self):
        self.connect()
        data = self.big()
        self.dropbox.cut, self.dropbox.ignore_ranges = [500_000], True
        self.bring()
        self.assertEqual(Path(Media.objects.get().path).read_bytes(), data)

    # Losing the sign-in

    def test_an_expired_sign_in_is_renewed(self):
        self.connect()
        self.fill(2)
        self.dropbox.expire()
        self.assertEqual(self.bring().result["added"], 2)
        self.assertEqual(self.dropbox.calls.count("token:refresh_token"), 1)

    def test_access_taken_away_and_connected_again(self):
        self.connect()
        self.fill(2)
        self.start()
        self.dropbox.revoke()
        self.assertIn("connect it again. Nothing was added", self.work().error)
        self.assertFalse(self.account()["connected"])
        again = {"again": Source.objects.get().id}
        self.assertContains(self.post(f"/api/trips/{self.trip.id}/import", again), "Connect Dropbox first", status_code=400)
        self.connect()
        self.post(f"/api/trips/{self.trip.id}/import", again)
        self.assertEqual(self.work().result["added"], 2)

    def test_disconnecting_clears_what_was_half_downloaded(self):
        self.connect()
        self.big()
        self.start()
        left = settings.DATA_DIR / "downloads" / str(Source.objects.get().id) / "part.mov"
        left.parent.mkdir(parents=True)
        left.write_bytes(b"part")
        self.post(URL, {"action": "disconnect"})
        self.assertEqual(self.downloads(), [])

    def test_a_redirect_is_never_followed(self):
        """It would take the sign-in with it."""
        self.connect()
        self.fill(1)
        self.dropbox.fail = {"files/list_folder": [302]}
        self.assertEqual(self.bring().state, "failed")
        self.assertNotIn("elsewhere", self.dropbox.calls)

    def test_sign_ins_never_show(self):
        with self.assertLogs(level=logging.DEBUG) as logs:
            logging.getLogger().debug("At least one line")
            self.connect()
            self.fill(1)
            self.dropbox.fail = {"files/download": [500] * 5}
            self.bring()
            answers = [self.client.get(u).content.decode() for u in ("/api/sources", f"/api/trips/{self.trip.id}", f"{URL}/folder")]
        secrets = [load("dropbox-login.json")["refresh_token"], *self.dropbox.access, *self.dropbox.refresh]
        said = "\n".join([*logs.output, *answers, json.dumps(list(Job.objects.values("params", "error", "result", "message"))), str(list(Source.objects.values()))])
        self.assertTrue(all(len(s) > 10 for s in secrets))
        self.assertFalse([s for s in secrets if s in said])

    def test_the_sum_matches_the_one_dropbox_documents(self):
        for size in (0, 5, 4 << 20, (4 << 20) + 1):
            p = self.root / "sum"
            p.write_bytes(b"a" * size)
            self.assertEqual(self.cloud.digest(p), content_hash(b"a" * size))

    def test_not_enough_space(self):
        self.connect()
        self.fill(1)
        with mock.patch("shutil.disk_usage", return_value=shutil._ntuple_diskusage(1, 1, 5e9)):
            self.assertIn("free", self.bring().error)
        self.assertRaises(UserError, importer.check_space, 1e18)
