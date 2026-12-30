import json
import re
import time
import urllib.parse
from unittest import mock

from django.conf import settings
from django.core.management import call_command

from media import camera, files, finish, google, space
from media.auth import UserError
from media.models import Job, Media, Part, Upload

from .base import SorterTest, quiet
from .samples import clip


class FakeGoogle:
    """Stands in for Google's servers at the level of single requests."""
    def __init__(self):
        self.items, self.albums, self.bytes, self.calls, self.fail, self.titles, self.names, self.covers = {}, {}, {}, [], [], {}, {}, {}
        # How far it is with each video, by file name. They're ready unless a test says so.
        self.videos = {}

    def __call__(self, request, timeout=0):
        url, body, h = request.full_url, request.data, {k.lower(): v for k, v in request.header_items()}
        self.calls.append((request.get_method(), url))
        if self.fail and self.fail[0][0] in url:
            raise google.GoogleError("Google Photos said: no", self.fail.pop(0)[1])
        if url == google.TOKEN:
            return {}, b'{"access_token": "a", "expires_in": 3600}'
        assert h["authorization"] == "Bearer a"
        path = url.removeprefix(google.API)
        if path == "uploads":
            key = f"u{len(self.bytes)}"
            self.bytes[key] = b""
            return {"X-Goog-Upload-URL": f"https://photoslibrary.googleapis.com/up?{key}", "X-Goog-Upload-Chunk-Granularity": "4"}, b""
        if "/up?" in url:
            key = url.split("?")[1]
            assert int(h["x-goog-upload-offset"]) == len(self.bytes[key])
            self.bytes[key] += body
            return {}, key.encode() if "finalize" in h["x-goog-upload-command"] else b""
        data = json.loads(body or b"{}")
        return {}, json.dumps(self.answer(request.get_method(), path, data)).encode()

    def answer(self, method, path, data):
        if path.startswith("albums?pageSize=50"):
            page = int((re.findall(r"pageToken=(\d+)", path) or [0])[0])
            made = [{"id": a, "title": t, "productUrl": "https://photos.google.com/a", **({"mediaItemsCount": str(len(self.albums[a]))} if self.albums[a] else {})}
                    for a, t in self.titles.items() if a in self.albums]
            return {"albums": made[page:page + 1], **({"nextPageToken": str(page + 1)} if page + 1 < len(made) else {})}
        if path == "albums":
            new = f"A{len(self.titles) + 1}" if self.albums else "A1"
            self.albums[new], self.titles[new] = [], data["album"]["title"]
            return {"id": new, "productUrl": "https://photos.google.com/a"}
        if path == "mediaItems:search":
            ids = self.albums.get(data["albumId"], [])
            start = int(data.get("pageToken") or 0)
            page = [{"id": i, "filename": self.names[i], **({"mediaMetadata": {"video": self.videos.get(self.names[i], {"status": "READY"})}} if files.kind_of(self.names[i]) == "video" else {})}
                    for i in ids[start:start + 2]]
            return {"mediaItems": page, **({"nextPageToken": str(start + 2)} if start + 2 < len(ids) else {})}
        if path == "mediaItems:batchCreate":
            out, album = [], self.albums[data["albumId"]]
            at = data.get("albumPosition", {})
            spot = {"FIRST_IN_ALBUM": lambda: 0, "AFTER_MEDIA_ITEM": lambda: album.index(at["relativeMediaItemId"]) + 1, None: lambda: len(album)}[at.get("position")]()
            for new in data["newMediaItems"]:
                item = new["simpleMediaItem"]
                if "broken" in item["fileName"]:
                    out.append({"status": {"code": 3, "message": "Not a photo"}})
                    continue
                content = self.bytes[item["uploadToken"]]
                found = next((i for i, c in self.items.items() if c == content), None) or f"m{len(self.items)}"
                self.items[found] = content
                self.names[found] = item["fileName"]
                if found not in album:
                    album.insert(spot, found)
                    spot += 1
                out.append({"status": {"message": "Success"}, "mediaItem": {"id": found}})
            return {"newMediaItemResults": out}
        album = re.split(r"[/:?]", path)[1]
        if path.endswith(":batchRemoveMediaItems"):
            self.albums[album] = [i for i in self.albums[album] if i not in data["mediaItemIds"]]
            return {}
        if path.endswith(":batchAddMediaItems"):
            assert set(data["mediaItemIds"]) <= self.items.keys() and len(data["mediaItemIds"]) <= 50
            self.albums[album] += [i for i in data["mediaItemIds"] if i not in self.albums[album]]
            return {}
        if re.fullmatch(r"albums/\w+(\?updateMask=(title|coverPhotoMediaItemId))?", path):
            if album not in self.albums:
                raise google.GoogleError("Google Photos said: not found", 404)
            if method == "PATCH":
                self.titles[album] = data.get("title", self.titles[album])
                self.covers[album] = data.get("coverPhotoMediaItemId", self.covers.get(album))
            cover = self.covers.get(album) or next(iter(self.albums[album]), None)
            return {"id": album, "title": self.titles[album], **({"coverPhotoMediaItemId": cover} if cover else {})}
        raise AssertionError(path)


class GoogleTest(SorterTest):
    def setUp(self):
        super().setUp()
        self.google = FakeGoogle()
        for p in (mock.patch("media.google.send", self.google), mock.patch("media.google.time.sleep")):
            p.start()
            self.addCleanup(p.stop)
        google.store("google-app.json", {"client_id": "id", "client_secret": "s"})
        google.store("google-login.json", {"refresh_token": "r"})

    def finished(self, votes=("share", "album", "album", "reject")):
        self.photos(len(votes))
        self.bring_in()
        self.vote(votes)
        finish.finish(self.trip, quiet)
        self.album = files.photo_dir(self.trip) / "Album"

    def upload(self):
        self.trip.refresh_from_db()
        return google.upload(self.trip, quiet)

    def verified(self):
        self.trip.refresh_from_db()
        return bool(self.trip.album_verified_at)

    def test_upload_and_confirm(self):
        self.finished()
        r = self.upload()
        self.assertEqual((r["uploaded"], r["already"], r["count"], r["problems"]), (3, 0, 3, []))
        self.assertTrue(self.verified())
        self.assertEqual(sorted(self.google.items.values()), sorted(p.read_bytes() for p in self.album.iterdir()))

    def test_a_video_counts_once_google_can_play_it(self):
        self.photos(1)
        clip(self.card / "movie.mp4")
        self.bring_in(analyze=False)
        self.vote(["album", "album"])
        finish.finish(self.trip, quiet)
        for said in ({"status": "PROCESSING"}, {"status": "UNSPECIFIED"}, {}):
            self.google.videos["movie.mp4"] = said
            r = self.upload()
            self.assertEqual((r["count"], r["uploaded"] + r["already"], r["processing"], r["problems"], self.verified()), (2, 2, 1, [], False))
            with self.assertRaisesMessage(UserError, "still processing 1 video"):
                camera.check(self.trip, quiet)
        # Asking again sends nothing, and what the upload said stays.
        Job.objects.create(trip=self.trip, kind="upload", state="done", result=r)
        self.google.calls.clear()
        self.assertEqual(google.confirm(self.trip, quiet)["processing"], 1)
        self.google.videos.clear()
        found = google.confirm(self.trip, quiet)
        self.assertEqual((found["processing"], found["count"], self.verified()), (0, 2, True))
        self.assertFalse([u for _, u in self.google.calls if "upload" in u or "batch" in u])
        # One that failed after all isn't there.
        self.google.videos["movie.mp4"] = {"status": "FAILED"}
        with self.assertRaisesMessage(UserError, "missing"):
            google.confirm(self.trip, quiet)
        self.assertFalse(self.verified())

    def test_checking_again_goes_through_the_worker(self):
        self.finished()
        self.upload()
        self.google.calls.clear()
        self.sign_in()
        self.assertIn("job", self.post(f"/api/trips/{self.trip.id}/upload", {"check": True}).json())
        with mock.patch("media.helper.build"):
            call_command("worker", once=True)
        self.assertEqual(Job.objects.get().state, "done")
        self.assertFalse([u for _, u in self.google.calls if "upload" in u or "batch" in u])

    def test_large_files_go_in_parts(self):
        self.finished(["album"])
        with mock.patch("media.google.Client.upload", autospec=True, side_effect=google.Client.upload):
            p = next(self.album.iterdir())
            p.write_bytes(b"x" * (33 << 20))
            token = google.Client().upload(p)
        self.assertEqual(self.google.bytes[token], p.read_bytes())
        self.assertEqual(sum("/up?" in u for _, u in self.google.calls), 2)

    def test_uploading_again_sends_only_changes(self):
        self.finished()
        self.upload()
        p = sorted(self.album.iterdir())[0]
        old = Upload.objects.get(name=p.name).google_id
        p.write_bytes(b"edited by Claude")
        r = self.upload()
        self.assertEqual((r["uploaded"], r["already"], r["removed"]), (1, 2, 1))
        self.assertNotIn(old, self.google.albums["A1"])
        self.assertTrue(self.verified())

    def test_interrupted_upload_continues(self):
        self.finished()
        with mock.patch("media.google.BATCH", 1), mock.patch.object(google.Client, "upload", autospec=True, side_effect=[self.google_token(), KeyboardInterrupt]):
            with self.assertRaises(KeyboardInterrupt):
                self.upload()
        self.assertFalse(self.verified())
        r = self.upload()
        self.assertEqual((r["already"], r["uploaded"]), (1, 2))

    def google_token(self):
        self.google.bytes["first"] = sorted((files.photo_dir(self.trip) / "Album").iterdir())[0].read_bytes()
        return "first"

    def test_one_refused_file_keeps_the_camera_locked(self):
        self.finished()
        (self.album / "broken.jpg").write_bytes(b"?")
        r = self.upload()
        self.assertEqual([p["file"] for p in r["problems"]], ["broken.jpg"])
        self.assertEqual(r["uploaded"], 3)
        self.assertFalse(self.verified())

    def test_retries_then_gives_up(self):
        self.finished(["album"])
        self.google.fail = [("albums", 503), ("albums", 429), ("albums", 0)]
        self.assertEqual(self.upload()["problems"], [])
        self.google.fail = [("albums", 403)]
        with self.assertRaisesMessage(UserError, "no"):
            self.upload()

    def test_photo_deleted_in_google_is_noticed_before_erasing(self):
        self.finished()
        self.upload()
        ids = camera.check(self.trip, quiet)["ids"]
        self.assertEqual(len(ids), 4)
        self.google.albums["A1"].pop()
        with self.assertRaisesMessage(UserError, "missing from the Google Photos album"):
            camera.erase(self.trip, dict.fromkeys(ids, [""]), quiet)
        self.assertFalse(self.verified())
        self.assertEqual(len(list((self.card / "DCIM").iterdir())), 4)

    def test_edits_after_upload_lock_it_again(self):
        self.finished()
        self.upload()
        sorted(self.album.iterdir())[0].write_bytes(b"new edit")
        with self.assertRaisesMessage(UserError, "changed since the upload"):
            camera.check(self.trip, quiet)

    def test_album_deleted_in_google_starts_over(self):
        self.finished()
        self.upload()
        self.google.albums.clear()
        self.assertEqual(self.upload()["uploaded"], 3)
        self.assertTrue(self.verified())

    def test_expired_sign_in(self):
        self.finished(["album"])
        self.google.fail = [(google.TOKEN, 400)]
        with self.assertRaisesMessage(UserError, "expired"):
            self.upload()
        self.assertFalse(google.status()["connected"])

    def split(self, **parts):
        """Put photos in parts by their number."""
        for name, numbers in parts.items():
            part = Part.objects.get_or_create(trip=self.trip, name=name)[0]
            self.trip.media.filter(filename__in=[f"DSC_{n:04}.NEF" for n in numbers]).update(part=part)

    def albums(self):
        """{title: numbers of the photos in it, in order}"""
        numbers = {u.google_id: int(u.name[4:8]) for u in Upload.objects.all()}
        return {self.google.titles[a]: [numbers.get(i) for i in ids] for a, ids in self.google.albums.items()}

    def test_each_part_gets_an_album_of_what_was_uploaded(self):
        self.finished()
        self.split(Sintra=[2, 0, 3], Belém=[1], Porto=[3])
        r = self.upload()
        self.assertEqual((r["uploaded"], r["problems"]), (3, []))
        # The one that was rejected is in no album, and a part with nothing kept gets none.
        self.assertEqual(self.albums(), {"Lisbon": [0, 1, 2], "Sintra (Lisbon)": [0, 2], "Belém (Lisbon)": [1]})
        self.assertEqual((len(self.google.items), Part.objects.get(name="Porto").google_album_id), (3, ""))
        self.assertTrue(self.verified())

    def test_part_albums_follow_later_changes_without_sending_photos_again(self):
        self.finished()
        self.split(Sintra=[0], Belém=[1, 2])
        self.upload()
        sent = len(self.google.bytes)
        self.split(Sintra=[1])
        Part.objects.filter(name="Belém").update(name="Tower")
        self.assertEqual(self.upload()["problems"], [])
        self.assertEqual(self.albums(), {"Lisbon": [0, 1, 2], "Sintra (Lisbon)": [0, 1], "Tower (Lisbon)": [2]})
        self.assertEqual(len(self.google.bytes), sent)
        # One that was deleted in Google Photos is made again.
        del self.google.albums["A2"]
        self.upload()
        self.assertEqual(self.albums()["Sintra (Lisbon)"], [0, 1])

    def test_a_problem_with_a_part_never_changes_what_is_confirmed(self):
        self.finished()
        self.split(Sintra=[0], Belém=[1])
        self.google.fail = [(":batchAddMediaItems", 403)]
        r = self.upload()
        self.assertEqual([p["file"] for p in r["problems"]], ["Sintra"])
        self.assertEqual(self.albums()["Belém (Lisbon)"], [1])
        self.assertTrue(self.verified())
        self.assertTrue(self.trip.parts_changed)
        self.assertEqual(self.upload()["problems"], [])
        self.trip.refresh_from_db()
        self.assertEqual((self.albums()["Sintra (Lisbon)"], self.trip.parts_changed), ([0], False))

    def test_part_albums_dont_stand_in_for_the_trip_album(self):
        self.finished()
        self.split(Sintra=[0, 1, 2])
        self.upload()
        self.google.albums["A1"].pop()
        with self.assertRaisesMessage(UserError, "missing from the Google Photos album"):
            camera.check(self.trip, quiet)

    def test_sign_in(self):
        google.store("google-login.json", None)
        with mock.patch("media.system.open_page") as opened:
            google.start_login()
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(opened.call_args[0][0]).query))
        self.assertEqual((q["code_challenge_method"], q["redirect_uri"]), ("S256", google.REDIRECT))
        good = {"refresh_token": "new", "scope": " ".join(google.SCOPES)}
        with mock.patch("media.google.post_form", return_value=good):
            self.assertIn("expired", self.client.get("/google/callback", {"state": "guess", "code": "c"}).content.decode())
            self.assertFalse(google.status()["connected"])
            self.assertIn("Signed in", self.client.get("/google/callback", {"state": q["state"], "code": "c"}).content.decode())
            self.assertIn("expired", self.client.get("/google/callback", {"state": q["state"], "code": "c"}).content.decode())
        self.assertTrue(google.status()["connected"])
        self.assertEqual((settings.DATA_DIR / "google-login.json").stat().st_mode & 0o777, 0o600)

    def test_sign_in_without_every_permission(self):
        google.store("google-pending.json", {"state": "s", "verifier": "v", "until": time.time() + 60})
        with mock.patch("media.google.post_form", return_value={"refresh_token": "n", "scope": google.SCOPES[0]}), self.assertRaisesMessage(UserError, "every box"):
            google.finish_login({"state": "s", "code": "c"})

    def test_setup_file(self):
        p = self.root / "client.json"
        for bad in ("nope", "[]", '{"web": {}}'):
            p.write_text(bad)
            with self.assertRaisesMessage(UserError, "right file"):
                google.configure(p)
        p.write_text('{"installed": {"client_id": "x", "client_secret": "y"}}')
        google.configure(p)
        self.assertEqual(google.status(), {"configured": True, "connected": False, "account": ""})

    def test_owner_only_and_no_secrets_shown(self):
        self.sign_in(self.friend)
        self.assertEqual(self.client.get("/api/google").status_code, 403)
        self.assertEqual(self.post(f"/api/trips/{self.trip.id}/upload").status_code, 403)
        self.sign_in()
        self.assertEqual(self.post(f"/api/trips/{self.trip.id}/upload").status_code, 400)
        self.assertEqual(set(self.client.get("/api/google").json()), {"configured", "connected", "account"})

    def test_trashed_rejects_stay_on_the_camera(self):
        self.finished()
        self.upload()
        Media.objects.filter(state=Media.REJECTED).update(state=Media.TRASHED)
        self.trip.refresh_from_db()
        found = camera.check(self.trip, quiet)
        self.assertEqual((len(found["ids"]), space.usage(self.trip)["only_there"]), (3, 1))
