from datetime import datetime, timedelta
from unittest import mock

from media import auth, files
from media.models import Device, Group, Media, PairCode, Vote

from .base import SorterTest


class ApiTest(SorterTest):
    def setUp(self):
        super().setUp()
        self.photos(3)
        self.bring_in()
        self.ids = list(Media.objects.values_list("id", flat=True))

    def media(self):
        return {m["id"]: m for m in self.client.get(f"/api/trips/{self.trip.id}/media").json()["media"]}

    def test_pairing(self):
        self.assertEqual(self.client.get("/api/me").status_code, 401)
        code = auth.new_code(self.friend)
        r = self.post("/api/pair", {"code": f" {code[:4].lower()}-{code[4:]} "})
        self.assertEqual(r.json()["name"], "Friend")
        cookie = r.cookies[auth.COOKIE]
        self.assertTrue(cookie["httponly"] and cookie["samesite"] == "Strict")
        self.assertNotIn(cookie.value, str(Device.objects.values_list()))
        self.assertEqual(self.client.get("/api/me").json()["role"], "voter")
        self.assertEqual(self.post("/api/pair", {"code": code}).status_code, 400)

    def test_expired_code(self):
        code = auth.new_code(self.friend)
        PairCode.objects.update(expires_at=datetime.now() - timedelta(seconds=1))
        self.assertEqual(self.post("/api/pair", {"code": code}).status_code, 400)

    def test_photos_need_pairing(self):
        self.assertEqual(self.client.get(f"/files/{self.ids[0]}/thumb").status_code, 401)
        self.sign_in(self.friend)
        self.assertEqual(self.client.get(f"/files/{self.ids[0]}/thumb").status_code, 200)
        for bad in ("base", "tiles", "secret"):
            self.assertEqual(self.client.get(f"/files/{self.ids[0]}/{bad}").status_code, 404)

    def test_voters_cannot_change_the_trip(self):
        self.sign_in(self.friend)
        t = f"/api/trips/{self.trip.id}"
        for url in (f"{t}/import", f"{t}/finish", f"{t}/undo", f"{t}/trash", f"{t}/cleanup", "/api/people", "/api/choose"):
            self.assertEqual(self.post(url, {"confirm": True}).status_code, 403, url)
        for url in (f"{t}/space", "/api/people", "/api/connected"):
            self.assertEqual(self.client.get(url).status_code, 403, url)

    def test_other_sites_cannot_post(self):
        self.sign_in()
        self.assertEqual(self.client.post(f"/api/media/{self.ids[0]}/vote", "choice=reject", content_type="application/x-www-form-urlencoded").status_code, 415)
        self.assertFalse(Vote.objects.exists())

    def test_votes_stay_hidden_until_you_vote(self):
        a, b, _ = self.ids
        self.vote(["share", "reject"])
        self.sign_in(self.friend)
        self.assertEqual(self.media()[a]["votes"], {})
        self.post(f"/api/media/{a}/vote", {"choice": "album"})
        self.assertEqual(self.media()[a]["votes"], {str(self.owner.id): "share", str(self.friend.id): "album"})
        self.assertEqual(self.media()[b]["votes"], {})
        self.assertEqual(self.post(f"/api/media/{a}/vote", {"choice": None}).json()["votes"], {})

    def test_changing_and_clearing_a_vote(self):
        self.sign_in()
        url = f"/api/media/{self.ids[0]}/vote"
        self.post(url, {"choice": "album"})
        self.assertEqual(self.post(url, {"choice": "share"}).json()["votes"], {str(self.owner.id): "share"})
        self.assertEqual(self.post(url, {"choice": None}).json()["votes"], {})
        self.assertEqual(self.post(url, {"choice": "nope"}).status_code, 400)

    def test_choosing_from_a_group(self):
        g = Group.objects.create(trip=self.trip)
        Media.objects.update(group=g)
        self.vote(["share"])
        url = f"/api/trips/{self.trip.id}/groups/{g.id}"
        self.sign_in(self.friend)
        self.post(url, {"keep": [self.ids[1]]})
        g.refresh_from_db()
        self.assertFalse(g.resolved)
        self.assertEqual(Vote.objects.filter(person=self.owner).count(), 1)
        self.sign_in()
        self.assertEqual(self.post(url, {"keep": [999]}).status_code, 400)
        self.post(url, {"keep": self.ids[:2]})
        g.refresh_from_db()
        self.assertTrue(g.resolved)
        self.assertEqual(list(Vote.objects.filter(person=self.owner).order_by("media_id").values_list("choice", flat=True)), ["share", "album", "reject"])

    def test_rotating_following_guesses(self):
        Media.objects.filter(id__in=self.ids[:2]).update(orientation=8, orientation_source="guessed")
        self.sign_in()
        url = f"/api/media/{self.ids[0]}/rotate"
        self.assertEqual(self.post(url).json(), {"changed": 1})
        self.assertEqual(list(Media.objects.values_list("orientation", flat=True)), [1, 8, 1])
        self.assertEqual(self.post(url, {"following": 1}).json(), {"changed": 1})
        self.assertEqual(list(Media.objects.values_list("orientation", flat=True)), [1, 1, 1])
        self.assertEqual(self.post(url, {"following": 4}).status_code, 400)

    def test_byte_ranges(self):
        self.sign_in()
        url = f"/files/{self.ids[0]}/thumb"
        whole = b"".join(self.client.get(url).streaming_content)
        r = self.client.get(url, headers={"Range": "bytes=10-19"})
        self.assertEqual((r.status_code, r.content, r["Content-Range"]), (206, whole[10:20], f"bytes 10-19/{len(whole)}"))
        self.assertEqual(self.client.get(url, headers={"Range": f"bytes={len(whole)}-"}).status_code, 416)

    def test_signing_out_devices(self):
        self.sign_in(self.friend)
        Device.objects.filter(person=self.friend).delete()
        self.assertEqual(self.client.get("/api/me").status_code, 401)

    def test_many_votes_at_once(self):
        a, b, c = self.ids
        self.vote(["album", "album"])
        self.sign_in(self.friend)
        url = "/api/votes"
        r = self.post(url, {"votes": [{"id": a, "choice": "share"}, {"id": b, "choice": None}, {"id": 999, "choice": "album"}]}).json()["votes"]
        self.assertEqual(r, {str(a): {str(self.owner.id): "album", str(self.friend.id): "share"}, str(b): {}})
        self.post(url, {"votes": [{"id": a, "choice": "reject"}, {"id": c, "choice": "maybe"}]})
        self.assertEqual(dict(Vote.objects.filter(person=self.friend).values_list("media_id", "choice")), {a: "reject", c: "maybe"})
        for bad in ({"votes": [{"id": a, "choice": "x"}]}, {"votes": "x"}, {}, {"votes": [{"id": "a", "choice": None}]}):
            self.assertEqual(self.post(url, bad).status_code, 400, bad)

    def test_moving_files_waits_for_running_tasks(self):
        self.sign_in()
        with files.exclusive(), mock.patch("media.finish.undo_last") as undo, mock.patch("media.space.trash_rejects") as trash:
            for path in ("undo", "trash"):
                self.assertContains(self.post(f"/api/trips/{self.trip.id}/{path}", {"confirm": True}), "Wait", status_code=400)
        self.assertFalse(undo.called or trash.called)

    def test_one_task_at_a_time(self):
        self.sign_in()
        self.assertEqual(self.post(f"/api/trips/{self.trip.id}/finish").status_code, 200)
        self.assertEqual(self.post(f"/api/trips/{self.trip.id}/finish").status_code, 400)

    def test_old_devices_must_pair_again(self):
        self.sign_in()
        Device.objects.update(created_at=datetime.now() - timedelta(days=181))
        self.assertEqual(self.client.get("/api/me").status_code, 401)

    def test_folders_on_the_mac_stay_private(self):
        self.trip.sources.update(skipped=[{"file": "a", "problem": "/Users/someone/secret"}])
        Media.objects.filter(id=self.ids[0]).update(error="/Users/someone/secret")
        self.trip.jobs.create(kind="import", state="failed", error="/Users/someone/secret", message="/Users/someone/secret")
        for person, shown in ((self.friend, False), (self.owner, True)):
            self.sign_in(person)
            text = self.client.get(f"/api/trips/{self.trip.id}").content.decode() + self.client.get(f"/api/trips/{self.trip.id}/media").content.decode()
            self.assertEqual("secret" in text, shown)

    def test_headers(self):
        self.sign_in()
        r = self.client.get("/api/me")
        self.assertEqual((r["X-Content-Type-Options"], r["Cache-Control"]), ("nosniff", "no-store"))
        self.assertIn("immutable", self.client.get(f"/files/{self.ids[0]}/thumb")["Cache-Control"])
