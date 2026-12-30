import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta
from unittest import mock

from django.conf import settings
from django.db import connection
from django.test import SimpleTestCase
from django.test.utils import CaptureQueriesContext
from waitress.adjustments import Adjustments
from waitress.parser import HTTPRequestParser

from media import auth, camera, choices, files, finish, folders, trash, undo, views
from media.auth import UserError
from media.models import Device, Group, Media, PairCode, Person, Source, Trip, Vote
from media.sources.phone import PIECE

from .base import SorterTest, quiet


class SecretTest(SorterTest):
    def test_closed_while_it_was_made_at_the_very_first_start(self):
        """An empty one would never let the app start again."""
        from config import settings as ours
        with mock.patch.object(ours, "DATA_DIR", self.root):
            (self.root / "secret.key").touch()
            made = ours.load_secret()
            self.assertGreater(len(made), 40)
            self.assertEqual((ours.load_secret(), (self.root / "secret.key").stat().st_mode & 0o777), (made, 0o600))
            with mock.patch("os.replace", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                (self.root / "secret.key").unlink()
                ours.load_secret()
            self.assertFalse((self.root / "secret.key").exists())


class DamagedDatabaseTest(SorterTest):
    def test_the_app_only_starts_with_a_whole_one(self):
        env, db = {**os.environ, "SORTER_DATA": str(self.root / "d"), "SORTER_WORKSPACE": str(self.root / "w")}, self.root / "d/sorter.sqlite3"

        def manage(*args):
            return subprocess.run([sys.executable, "manage.py", *args], cwd=settings.BASE_DIR, env=env, capture_output=True, text=True)
        self.assertEqual(manage("check_database").returncode, 0, "The first start has none yet")
        self.assertEqual(manage("migrate", "-v", "0").returncode, 0)
        whole = db.read_bytes()
        self.assertEqual(manage("check_database").returncode, 0)
        # The first of them still opens.
        for damaged in (whole[:40960] + bytes(4096) + whole[45056:], whole[:len(whole) // 2], bytes(100) + whole[100:]):
            for p in db.parent.glob("sorter.sqlite3-*"):
                p.unlink()
            db.write_bytes(damaged)
            out = manage("check_database")
            self.assertEqual(out.returncode, 1)
            self.assertIn("is damaged", out.stderr)
            self.assertIn(str(db), out.stderr)
            self.assertEqual(len(db.read_bytes()), len(damaged))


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

    def test_a_finished_trip_doesnt_give_away_what_the_owner_rejected(self):
        a, b, _ = self.ids
        self.vote(["album", "reject", "reject"])
        finish.finish(self.trip, quiet)
        self.vote([None, "album"], self.friend)
        self.sign_in(self.friend)
        self.assertEqual([m["state"] for m in self.media().values()], ["active", "rejected", "active"])
        self.sign_in()
        self.assertEqual([m["state"] for m in self.media().values()], ["active", "rejected", "rejected"])

    def test_trips_never_share_a_folder(self):
        """macOS ignores capitals and how an accent is written, also before a trip has any files."""
        self.sign_in()
        self.assertEqual(self.post("/api/trips", {"name": "Málaga"}).status_code, 200)
        for name in ("Málaga", "MÁLAGA", "Ma\u0301laga", "lisbon"):
            self.assertEqual(self.post("/api/trips", {"name": name}).json(), {"error": "A trip with that name already exists"})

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

    def orientations(self):
        return list(Media.objects.order_by("taken_at", "filename").values_list("orientation", flat=True))

    def test_turning_several_photos(self):
        a, b, c = self.ids
        self.sign_in()
        changed = self.post("/api/media/rotate", {"ids": [a, b, 999], "turns": 1}).json()["media"]
        self.assertEqual([(m["id"], m["v"], m["w"] < m["h"]) for m in changed], [(a, 1, True), (b, 1, True)])
        self.assertEqual(self.orientations(), [6, 6, 1])
        self.post("/api/media/rotate", {"ids": [a], "turns": 3})
        self.assertEqual(self.orientations(), [1, 6, 1])
        for bad in ({"ids": [a], "turns": 4}, {"ids": [a]}, {"ids": "x", "turns": 1}, {"turns": 1}):
            self.assertEqual(self.post("/api/media/rotate", bad).status_code, 400, bad)
        Media.objects.filter(id=c).update(kind=Media.VIDEO)
        self.assertContains(self.post("/api/media/rotate", {"ids": [c], "turns": 1}), "Resolve", status_code=400)

    def test_confirming_a_guess(self):
        a, b, _ = self.ids
        Media.objects.filter(id=a).update(orientation=8, orientation_source="guessed")
        self.sign_in()
        self.assertEqual([self.media()[i]["unsure"] for i in (a, b)], [True, False])
        changed = self.post("/api/media/rotate", {"ids": [a, b], "turns": 0}).json()["media"]
        self.assertEqual([(m["id"], m["v"], m["unsure"], m["guessed"]) for m in changed], [(a, 0, False, False)])
        self.assertEqual(self.orientations(), [8, 1, 1])

    def test_turning_the_photos_around_one(self):
        """Shots from the same second count too, and the run ends at a photo that wasn't guessed the same way."""
        a, b, c = self.ids
        Media.objects.update(orientation=8, orientation_source="likely", taken_at=datetime(2026, 5, 1, 10))
        self.sign_in()
        self.post("/api/media/rotate", {"ids": [b], "turns": 1})
        self.assertEqual([m["id"] for m in self.post(f"/api/media/{b}/rotate", {"turns": 1}).json()["media"]], [c])
        self.assertEqual(self.orientations(), [8, 1, 1])
        self.assertEqual([m["id"] for m in self.post(f"/api/media/{b}/rotate", {"turns": 1, "earlier": True}).json()["media"]], [a])
        self.assertEqual(self.orientations(), [1, 1, 1])
        self.assertEqual(self.post(f"/api/media/{b}/rotate", {"turns": 1}).json()["media"], [])
        self.assertEqual(self.post(f"/api/media/{b}/rotate", {"turns": 4}).status_code, 400)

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

    def test_signing_out_devices_also_ends_codes(self):
        """Someone who still had a code could just come back with it."""
        theirs, mine = auth.new_code(self.friend), auth.new_code(self.owner)
        self.sign_in()
        self.post(f"/api/people/{self.friend.id}", method="delete")
        self.assertEqual([self.post("/api/pair", {"code": c}).status_code for c in (theirs, mine)], [400, 200])

    def test_a_new_person_never_gets_a_code_for_someone_else(self):
        """Someone with the owner's name would get to do everything the owner can."""
        self.sign_in()
        for name in (self.owner.name, f" {self.owner.name.upper()} ", self.friend.name):
            self.assertEqual(self.post("/api/people", {"name": name}).status_code, 400, name)
        self.assertFalse(PairCode.objects.exists())
        for p in (self.owner, self.friend):
            self.assertEqual(self.post("/api/people", {"person": p.id}).json()["person"]["id"], p.id)
        self.assertEqual(self.post("/api/people", {"person": 999}).status_code, 404)
        self.assertEqual(self.post("/api/people", {"name": "Someone new"}).json()["person"]["role"], "voter")

    def test_a_request_far_larger_than_a_piece_of_a_file_isnt_taken_in(self):
        """Anyone on the Wi-Fi can send one, and it would wait on the disk before the app even looks who it's from."""
        starts = [p for p in (settings.BASE_DIR.parent / "start.command", settings.BASE_DIR / "Dockerfile") if p.exists()]
        for p in starts:
            most = re.search(r"waitress-serve.*--max-request-body-size=(\d+)", p.read_text())
            limits = Adjustments(**({"max_request_body_size": most[1]} if most else {}))
            for size, fine in ((PIECE, True), (10 * PIECE, False)):
                asked = HTTPRequestParser(limits)
                asked.received(f"PUT /api/trips/1/send/x HTTP/1.1\r\nHost: localhost\r\nContent-Length: {size}\r\n\r\n".encode())
                self.assertEqual(asked.error is None, fine, (p.name, size))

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
        with files.exclusive(), mock.patch("media.undo.undo_last") as undo, mock.patch("media.trash.trash_rejects") as trash:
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

    def test_the_cover_is_a_photo_you_liked(self):
        self.photos(4)
        self.bring_in()
        cover = lambda: self.client.get("/api/trips").json()["trips"][0]["cover"]["id"]
        a, b, c, d = Media.objects.values_list("id", flat=True)
        self.sign_in()
        self.assertEqual(cover(), a)
        self.vote(["reject"])
        self.assertEqual(cover(), b)
        self.vote(["reject", "maybe", "album", "share"])
        self.assertEqual(cover(), d)
        self.vote(["reject"] * 4)
        self.assertEqual(cover(), a)
        # Someone else's cover follows their own choices, so it can't give the owner's away.
        self.sign_in(self.friend)
        self.vote([None, None, "album"], self.friend)
        self.assertEqual(cover(), c)

    def test_the_cover_is_a_wide_one_if_there_is_any(self):
        self.photos(3)
        self.bring_in()
        a, b, c = Media.objects.all()
        # A photo held upright is stored on its side. This one shows tall.
        Media.objects.filter(id=a.id).update(orientation=6)
        self.sign_in()
        row = lambda: self.client.get("/api/trips").json()["trips"][0]
        self.assertEqual(row()["cover"]["id"], b.id)
        self.assertGreater(row()["cover"]["w"], row()["cover"]["h"])
        # What you liked still comes first.
        self.vote(["share"])
        self.assertEqual(row()["cover"]["id"], a.id)
        self.assertLess(row()["cover"]["w"], row()["cover"]["h"])

    def test_the_list_of_trips_leaves_out_what_cant_be_opened_and_says_whats_uploaded(self):
        self.photos(3)
        self.bring_in()
        Media.objects.filter(id=Media.objects.first().id).update(error="Damaged")
        self.sign_in()
        row = lambda: self.client.get("/api/trips").json()["trips"][0]
        self.assertEqual([row()[k] for k in ("total", "left", "finished", "uploaded")], [2, 2, False, False])
        Trip.objects.update(finished_at=datetime(2026, 5, 9), album_verified_at=datetime(2026, 5, 9))
        self.assertEqual([row()[k] for k in ("finished", "uploaded")], [True, True])

    def test_the_list_of_trips_says_how_many_are_left(self):
        self.photos(5)
        self.bring_in()
        ids = list(Media.objects.values_list("id", flat=True))
        left = lambda: self.client.get("/api/trips").json()["trips"][0]["left"]
        self.vote(["album", "maybe", "reject"])
        self.vote([None, "maybe", None, "share"], self.friend)
        self.sign_in()
        self.assertEqual(left(), 2)
        self.sign_in(self.friend)
        self.assertEqual(left(), 3)
        # In a split deck: decided ones are done for both, and one that two people weren't sure about waits for the owner.
        choices.switch(self.trip, Trip.SPLIT)
        self.assertEqual(left(), 1)
        self.vote([None, None, None, None, "maybe"], self.friend)
        self.assertEqual(left(), 0)
        self.sign_in()
        self.assertEqual(left(), 1)
        # For someone new, the one that two people weren't sure about is out of the deck as well.
        self.sign_in(Person.objects.create(name="Third"))
        self.assertEqual(left(), 1)
        self.sign_in()
        # Their own old No doesn't count once someone opened the decision again.
        self.vote([None, None, None, None, "reject"])
        self.assertEqual(left(), 1)
        self.vote([None, None, None, None, None])
        # An assistant's is only advice, so its not sure doesn't make two of them.
        robot = Person.objects.create(name="Assistant", role=Person.ASSISTANT)
        self.vote([None, None, None, None, "maybe"], robot)
        self.assertEqual(left(), 1)
        Media.objects.filter(id=ids[4]).update(error="Damaged")
        self.assertEqual(left(), 0)

    def test_the_list_of_trips_asks_once_for_all_of_them(self):
        """One by one, each trip would go through every photo of the whole library. It says the same as asking for each."""
        def more(n, **trip):
            t = Trip.objects.create(name=f"More {n}", **trip)
            source = Source.objects.create(trip=t, kind="folder", label="x", location=f"x{n}")
            for i in range(4):
                m = Media.objects.create(trip=t, source=source, filename=f"{i}.jpg", path=f"{n}-{i}", sha256=f"{n}-{i}", analyzed=i > 0, width=3, height=4 if i == n % 4 else 2, taken_at=datetime(2026, 5, 9 - i))
                if (i + n) % 3 == 0:
                    Vote.objects.create(person=self.owner, media=m, choice=["share", "maybe", "reject"][n % 3])
                    Vote.objects.create(person=self.friend, media=m, choice="album")

        def asked():
            with CaptureQueriesContext(connection) as queries:
                rows = self.client.get("/api/trips").json()["trips"]
            return len(queries), rows
        self.sign_in(self.owner)
        more(0)
        before, _ = asked()
        for n in range(1, 7):
            more(n)
        after, rows = asked()
        self.assertEqual((after, len(rows)), (before, 8))
        for row in rows:
            t = Trip.objects.get(id=row["id"])
            self.assertEqual(row["left"], choices.left(self.owner, t))
            self.assertEqual(row["cover"]["id"], views.covers(self.owner, [t])[t.id].id)
            self.assertEqual(row["left"], t.media.filter(analyzed=True).exclude(votes__person=self.owner).count())
        # A trip without photos has none to show.
        Trip.objects.create(name="Empty")
        self.assertEqual([(r["left"], r["cover"]) for r in asked()[1] if r["name"] == "Empty"], [(0, None)])

    def test_a_photo_brings_its_color(self):
        self.sign_in()
        self.assertEqual(self.client.get(f"/api/trips/{self.trip.id}").json()["color"], Media.objects.first().color)
        first = self.client.get(f"/api/trips/{self.trip.id}/media").json()["media"][0]
        self.assertEqual(len(first["color"]), 3)
        # Neither one that isn't known yet nor one that can't be is anything to paint with.
        for unknown in (None, []):
            Media.objects.filter(id=first["id"]).update(color=unknown)
            self.assertIsNone(self.client.get(f"/api/trips/{self.trip.id}/media").json()["media"][0]["color"])

    def test_settling_a_set_can_be_undone(self):
        self.photos(3)
        self.bring_in()
        a, b, c = Media.objects.all()
        g = Group.objects.create(trip=self.trip)
        Media.objects.update(group=g)
        self.vote([None, "share", "maybe"])
        self.sign_in()
        url = f"/api/trips/{self.trip.id}/groups/{g.id}"
        choices = lambda: dict(Vote.objects.filter(person=self.owner).values_list("media_id", "choice"))
        before = choices()
        undo = self.post(url, {"keep": [a.id]}).json()["undo"]
        self.assertEqual(choices(), {a.id: "album", b.id: "reject", c.id: "reject"})
        # Anything changed again since is left alone.
        Vote.objects.filter(media=c).update(choice="share")
        self.assertEqual(self.post(url, {"undo": undo}).status_code, 200)
        self.assertEqual(choices(), {**before, c.id: "share"})
        g.refresh_from_db()
        self.assertFalse(g.resolved)
        for bad in ({"votes": {"x": []}}, {"votes": {str(a.id): ["album", "nope"]}, "resolved": False}, "x"):
            self.assertEqual(self.post(url, {"undo": bad}).status_code, 400)
        self.assertEqual(choices(), {**before, c.id: "share"})
        # The set may have been put together again since.
        g.delete()
        self.assertEqual(self.post(url, {"keep": [a.id]}).status_code, 400)

    def test_settling_a_set_that_was_just_replaced_brings_nothing_back(self):
        """Sets are put together again while photos come in, which can happen in the middle of settling one."""
        g = Group.objects.create(trip=self.trip)
        Media.objects.update(group=g)
        self.sign_in()
        real = choices.write_votes

        def replaced(*a):
            Group.objects.filter(id=g.id).delete()
            return real(*a)
        with mock.patch("media.choices.write_votes", replaced):
            self.post(f"/api/trips/{self.trip.id}/groups/{g.id}", {"keep": [self.ids[0]]})
        self.assertFalse(Group.objects.exists())

    def test_the_trip_says_how_many_photos_are_ready(self):
        self.sign_in()
        self.assertEqual(self.client.get(f"/api/trips/{self.trip.id}").json()["ready"], 3)


TOGETHER = """
import os, sys, time
from concurrent.futures import ThreadPoolExecutor
import django
django.setup()
from django.core.management import call_command
from django.db import connections
from django.test import Client, override_settings
from media import auth
from media.models import Person, Trip
call_command("migrate", verbosity=0)
owner, real = Person.objects.create(name="Owner", role="owner"), Trip.save
codes = [auth.redeem(auth.new_code(owner), "test")[1] for _ in range(2)]
def slowly(trip, *args, **more):
    time.sleep(.4)
    real(trip, *args, **more)
Trip.save = slowly
def add(name, code):
    client = Client()
    client.cookies[auth.COOKIE] = code
    try:
        return client.post("/api/trips", {"name": name}, content_type="application/json").status_code
    finally:
        connections.close_all()
with override_settings(ALLOWED_HOSTS=["testserver"]), ThreadPoolExecutor(2) as pool:
    print(sorted(pool.map(add, ["Journey", "JOURNEY"], codes)), Trip.objects.count())
"""


class TogetherTest(SimpleTestCase):
    def test_two_people_adding_a_trip_at_once_get_one_folder_each(self):
        """In a program of its own with a real database file, because the one that tests have has no lock to wait for."""
        with tempfile.TemporaryDirectory() as d:
            more = {"SORTER_DATA": f"{d}/data", "SORTER_WORKSPACE": f"{d}/ws", "DJANGO_SETTINGS_MODULE": "config.settings"}
            out = subprocess.run([sys.executable, "-c", TOGETHER], cwd=settings.BASE_DIR, env={**os.environ, **more}, capture_output=True, text=True)
        self.assertEqual(out.stdout.strip(), "[200, 400] 1", out.stderr[-800:])


class SharedFolderTest(SorterTest):
    """Trips from before names were compared the way the disk does."""
    def setUp(self):
        super().setUp()
        self.photos(3)
        self.bring_in()
        self.vote(["album", "reject", "album"])

    def refused(self):
        self.assertEqual(folders.sharing(self.trip), ["LISBON"])
        for act in (lambda: finish.finish(self.trip, quiet), lambda: undo.undo_last(self.trip), lambda: trash.trash_rejects(self.trip), lambda: camera.unlocked(self.trip)):
            with self.assertRaisesMessage(UserError, "This trip and LISBON have the same folder"):
                act()
        self.assertTrue(all(files.hash_file(m.path) == m.sha256 for m in Media.objects.all()))

    def test_nothing_in_a_shared_folder_is_moved_or_removed(self):
        other = Trip.objects.create(name="LISBON")
        self.refused()
        self.sign_in()
        self.assertEqual(self.client.get(f"/api/trips/{self.trip.id}").json()["shares_folder"], ["LISBON"])
        self.assertEqual({t.name for t in Trip.objects.all()}, {"Lisbon", other.name})

    def test_also_when_it_starts_after_finishing(self):
        finish.finish(self.trip, quiet)
        Trip.objects.create(name="LISBON")
        self.refused()

    def test_also_when_one_folder_leads_to_the_other(self):
        other = Trip.objects.create(name="Porto")
        self.assertEqual(folders.sharing(self.trip), [])
        files.photo_dir(other).symlink_to(files.photo_dir(self.trip))
        with self.assertRaisesMessage(UserError, "This trip and Porto"):
            finish.finish(self.trip, quiet)
