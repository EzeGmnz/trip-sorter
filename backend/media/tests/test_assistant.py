import io
import json
import re
import stat
from datetime import datetime
from unittest import mock

import numpy as np
from django.conf import settings
from django.test import RequestFactory
from django.urls import get_resolver
from PIL import Image

from media import analysis, auth, choices, finish, folders, google, looks
from media.assistant import access, look
from media.management.commands import worker
from media.models import Assistant, AssistantChange, Decision, Device, Group, Job, Media, Part, Person, Source, Trip, Vote

from .base import SorterTest, quiet, without_early_previews, write_jpeg


class AssistantTest(SorterTest):
    def setUp(self):
        super().setUp()
        self.photos(4)
        self.bring_in()
        self.ids = list(self.trip.media.values_list("id", flat=True))
        self.sign_in()
        self.post("/api/assistant", {"action": "on"})
        self.token = google.load(access.FILE)["token"]
        self.me = Person.objects.get(role=Person.ASSISTANT)

    def ask(self, path, data=None, token=None, status=200):
        """What an assistant hears. With data it's a POST."""
        self.client.cookies.clear()
        headers = {"Authorization": f"Bearer {token or self.token}"}
        path = path if path.startswith("/assistant/") else f"/assistant/trips/{self.trip.id}{path}"
        r = self.client.get(path, headers=headers) if data is None else self.client.post(path, data, content_type="application/json", headers=headers)
        self.assertEqual(r.status_code, status, r.content[:300])
        return r.json() if r.headers["Content-Type"] == "application/json" else r.content

    def settings_say(self, data=None):
        self.sign_in()
        r = self.client.get("/api/assistant") if data is None else self.post("/api/assistant", data)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def allow(self, allowed=True):
        self.settings_say({"action": "changes", "allowed": allowed})

    def run_jobs(self):
        without_early_previews(self)
        while job := worker.next_job():
            Job.objects.filter(id=job.id).update(state=Job.DONE, result=worker.run(job))


class AccessTest(AssistantTest):
    def test_off_until_the_owner_turns_it_on(self):
        self.assertEqual(self.settings_say()["on"], True)
        self.assertEqual(self.settings_say()["changes"], False)
        self.settings_say({"action": "off"})
        self.assertFalse((settings.DATA_DIR / access.FILE).exists())
        self.assertFalse(self.settings_say()["on"])
        self.assertIn("turned off", self.ask("/assistant/trips", status=401)["error"])
        self.settings_say({"action": "on"})
        self.assertNotEqual(google.load(access.FILE)["token"], self.token)
        self.ask("/assistant/trips", status=401)
        self.ask("/assistant/trips", token=google.load(access.FILE)["token"])
        self.assertEqual(Person.objects.filter(role=Person.ASSISTANT).count(), 1)

    def test_only_the_owner_decides_about_it(self):
        self.sign_in(self.friend)
        self.assertEqual(self.client.get("/api/assistant").status_code, 403)
        for action in ("on", "off", "changes", "undo"):
            self.assertEqual(self.post("/api/assistant", {"action": action}).status_code, 403)
        self.client.cookies.clear()
        self.assertEqual(self.client.get("/api/assistant").status_code, 401)

    def test_changes_are_off_again_after_turning_it_off(self):
        self.allow()
        self.settings_say({"action": "off"})
        self.sign_in()
        self.assertEqual(self.post("/api/assistant", {"action": "changes", "allowed": True}).status_code, 400)
        self.assertFalse(self.settings_say({"action": "on"})["changes"])

    def test_the_token_is_private(self):
        self.assertEqual(stat.S_IMODE((settings.DATA_DIR / access.FILE).stat().st_mode), 0o600)
        self.assertNotIn(self.token, str(Assistant.objects.values_list()))
        self.assertNotIn(self.token, json.dumps(self.settings_say()))
        with self.assertLogs("media.auth", "ERROR") as logs:
            self.ask("/photos?start=x", status=400)
        self.assertNotIn(self.token, "".join(logs.output))

    def test_the_token_opens_nothing_else(self):
        """Goes through every address there is, so one that's added later is checked too."""
        self.vote(["reject"] * 4)
        checked = 0
        for pattern in get_resolver().url_patterns:
            route = str(pattern.pattern)
            if route.startswith("assistant/"):
                continue
            path = "/" + re.sub(r"<(\w+):\w+>", lambda m: {"int": str(self.trip.id), "slug": "thumb"}[m[1]], route)
            for method in ("get", "post", "put", "delete"):
                for how in ("token", "token next to the owner's cookie", "token as a cookie"):
                    self.client.cookies.clear()
                    headers = {"Authorization": f"Bearer {self.token}"}
                    if how == "token next to the owner's cookie":
                        self.sign_in()
                    if how == "token as a cookie":
                        self.client.cookies[auth.COOKIE], headers = self.token, {}
                        if route in ("api/pair", "google/callback") or "callback" in route or "/send" in route:
                            continue
                    kind = "application/octet-stream" if method == "put" else "application/json"
                    more = {} if method == "get" else {"data": json.dumps({"confirm": True, "action": "on"}), "content_type": kind}
                    status = getattr(self.client, method)(path, headers=headers, **more).status_code
                    # As a cookie it's nobody's, so it's either not signed in or not an address for this.
                    self.assertIn(status, (401, 405) if how == "token as a cookie" else (403,), (how, method, path))
                    checked += 1
        self.assertGreater(checked, 400)
        self.assertEqual(Media.objects.filter(state=Media.ACTIVE).count(), 4)

    def test_its_addresses_need_the_token(self):
        self.sign_in()
        for path in ("/assistant/trips", f"/assistant/trips/{self.trip.id}", f"/assistant/photos/{self.ids[0]}/picture"):
            self.assertEqual(self.client.get(path).status_code, 401, path)
            for bad in ("Bearer", "Bearer ", "Bearer x", f"Basic {self.token}", self.token):
                self.assertEqual(self.client.get(path, headers={"Authorization": bad}).status_code, 401, bad)

    def test_an_empty_token_never_matches_when_its_off(self):
        self.settings_say({"action": "off"})
        self.assertEqual(Assistant.objects.get().token_hash, "")
        for bad in ("Bearer ", "Bearer"):
            self.assertEqual(self.client.get("/assistant/trips", headers={"Authorization": bad}).status_code, 401)

    def test_nobody_can_sign_in_as_an_assistant(self):
        self.sign_in()
        self.assertEqual(self.post("/api/people", {"name": self.me.name}).status_code, 400)
        self.assertNotIn(self.me.name, [p["name"] for p in self.client.get("/api/people").json()["people"]])
        # Even with a device, which the app never gives it, the app stays closed.
        self.sign_in(self.me)
        self.assertEqual(self.client.get("/api/trips").status_code, 403)
        self.assertEqual(self.post(f"/api/media/{self.ids[0]}/vote", {"choice": "album"}).status_code, 403)

    def test_someone_who_is_called_assistant_stays_themselves(self):
        self.settings_say({"action": "off"})
        Assistant.objects.all().delete()
        self.me.delete()
        Person.objects.create(name="Assistant")
        self.settings_say({"action": "on"})
        self.assertEqual(Person.objects.get(role=Person.ASSISTANT).name, "Assistant 2")

    def test_changing_needs_the_second_switch(self):
        calls = {"/parts": {"action": "put", "name": "Sintra", "photos": self.ids}, "/turn": {"photos": self.ids, "turns": 1}, "/import": {"source": self.trip.sources.get().id}, "/stop": {"task": 1}, "/finish": {}, "/undo": {}}
        self.vote(["album"])
        for path, data in calls.items():
            self.assertIn("only lets assistants look", self.ask(path, data, status=403)["error"])
        self.assertEqual([Part.objects.count(), Job.objects.count(), AssistantChange.objects.count()], [0, 0, 0])
        self.allow()
        self.ask("/turn", calls["/turn"])
        self.allow(False)
        self.ask("/turn", calls["/turn"], status=403)
        self.assertEqual(set(self.trip.media.values_list("orientation", flat=True)), {6})

    def test_turning_it_off_stops_what_hasnt_started(self):
        self.allow()
        self.vote(["album"])
        self.ask("/finish", {})
        self.settings_say({"action": "off"})
        self.assertEqual(Job.objects.get().state, Job.FAILED)
        self.assertIsNone(worker.next_job())


class LookTest(AssistantTest):
    def test_the_owners_votes_stay_hidden_until_it_has_voted(self):
        a, b, *_ = self.ids
        self.vote(["share", "reject", "maybe"])
        self.vote(["reject"], self.friend)
        before = {p["id"]: p for p in self.ask("/photos")["photos"]}
        self.assertEqual({p.get("other_choices") for p in before.values()} | {p["your_choice"] for p in before.values()}, {None})
        for flag in ("someone_kept", "someone_not_sure", "disagree", "others_kept_you_did_not"):
            self.assertEqual(self.ask(f"/photos?only={flag}")["total"], 0, flag)
        self.ask("/suggest", {"suggestions": [{"photo": a, "choice": "maybe"}]})
        after = {p["id"]: p for p in self.ask("/photos")["photos"]}
        self.assertEqual(sorted((c["by"], c["choice"]) for c in after[a]["other_choices"]), [("owner", "share"), ("someone else", "reject")])
        self.assertNotIn("other_choices", after[b])
        self.assertEqual([p["id"] for p in self.ask("/photos?only=others_kept_you_did_not")["photos"]], [a])

    def test_finishing_never_gives_away_a_single_choice(self):
        """A finished trip knows which photos were chosen: in the folders, in Rejects, and in the names a task mentions."""
        self.vote(["share", "reject", "album"])
        self.allow()
        self.ask("/finish", {})
        Job.objects.update(state=Job.RUNNING, message="DSC_0000.NEF")
        self.assertNotIn("DSC_", json.dumps(self.ask("")))
        Job.objects.update(state=Job.FAILED, error="1 original isn't available. Reconnect the drive or put it back, then try again.", result={"problems": [{"file": "DSC_0000.NEF", "problem": "It isn't there"}]})
        self.assertEqual(self.ask("")["tasks"][0]["error"], look.VAGUE)
        self.assertNotIn("DSC_", json.dumps(self.ask("")))
        Job.objects.update(state=Job.QUEUED, error="", message="", result={})
        self.run_jobs()
        t = self.ask("")
        self.assertEqual({k: t["tasks"][0][k] for k in ("album", "share", "rejected")}, {"album": 2, "share": 1, "rejected": 1})
        self.assertNotIn("DSC_", json.dumps(t))
        rows = [{k: v for k, v in p.items() if k not in ("id", "file", "taken", "sharpness")} for p in self.ask("/photos")["photos"]]
        self.assertTrue(all(r == rows[0] for r in rows), rows)

    def test_no_paths_places_or_faces(self):
        write_jpeg(self.card / "DCIM" / "P1.JPG", 9, when=datetime(2026, 5, 2, 10), gps=True)
        self.bring_in()
        m = Media.objects.get(filename="P1.JPG")
        self.assertAlmostEqual(m.latitude, 10.5)
        Media.objects.filter(id=m.id).update(faces=[[.123, .234, .345, .456]])
        s = self.trip.sources.get()
        s.label, s.skipped = str(self.card), [{"file": "Folder/notes.txt", "problem": f"[Errno 13] Permission denied: '{self.card}/notes.txt'", "left": True},
                                              {"file": "a.jpg", "problem": f"No room in {self.card}/with a space/a.jpg"}]
        s.save()
        self.trip.lookalikes.create(name="Grandma")
        self.trip.google_album_url = "https://photos.google.com/private"
        self.trip.save()
        Job.objects.create(trip=self.trip, kind="import", state=Job.FAILED, error=f"{self.card} is gone", result={"folder": str(self.root), "added": 3})
        self.allow()
        self.ask("/parts", {"action": "put", "name": "Sintra", "photos": [m.id]})
        self.ask("/suggest", {"suggestions": [{"photo": m.id, "choice": "album"}]})
        for path in ("/assistant/trips", "", "/photos", f"/photos?ids={m.id}", "/sets", "/problems"):
            said = json.dumps(self.ask(path))
            for secret in (str(self.root), "CARD/", "Folder/", "10.5", "20.25", ".123", "Grandma", "photos.google", f'"{self.owner.name}"', self.friend.name, '"face', "tag"):
                self.assertNotIn(secret, said, path)
        self.assertEqual([p["problem"] for p in self.ask("/problems")["problems"]], ["[Errno 13] Permission denied: 'notes.txt'", look.VAGUE])
        self.assertEqual(self.ask(f"/photos?ids={m.id}")["photos"][0] | {"says_where": True, "with_people": True, "part": "Sintra", "camera": "TEST CAM", "iso": 200}, self.ask(f"/photos?ids={m.id}")["photos"][0])

    def test_looks_are_the_owners(self):
        """Its addresses never mention them. A finish it may start still follows what the owner chose, without a word about it."""
        path = self.root / "Secret_Rec709_G24.cube"
        path.write_bytes(b"LUT_3D_SIZE 2\n0 0 0\n.5 0 0\n0 .5 0\n.5 .5 0\n0 0 .5\n.5 0 .5\n0 .5 .5\n.5 .5 .5\n")
        lut = looks.add(path)
        looks.choose(self.trip, lut, 70)
        self.vote(["album"] * 4)
        self.allow()
        for address in ("/api/looks", f"/api/trips/{self.trip.id}/look", f"/files/{self.ids[0]}/look-{lut.id}", f"/files/{self.ids[0]}/look-{lut.id}-small"):
            for data in (None, {"action": "remove", "id": lut.id}, {"look": None}):
                self.client.cookies.clear()
                headers = {"Authorization": f"Bearer {self.token}"}
                r = self.client.get(address, headers=headers) if data is None else self.client.post(address, data, content_type="application/json", headers=headers)
                self.assertEqual(r.status_code, 403, address)

        def said():
            return "".join(json.dumps(self.ask(p)) for p in ("/assistant/trips", "", "/photos", f"/photos?ids={self.ids[0]}", "/sets", "/problems")).lower()
        self.assertNotIn("secret", said())
        self.assertNotIn('"look', said())
        self.assertNotIn("rec709", said())
        self.ask("/finish", {})
        self.run_jobs()
        self.assertEqual(set(folders.made_from(Trip.objects.get())[str(self.ids[0])][3:]), {looks.key(Trip.objects.get().media.first()), 0})
        self.assertNotIn("secret", said())
        # A problem with a look has its name in it.
        (looks.folder() / f"{lut.sha256}.cube").unlink()
        looks.table_of.cache_clear()
        with self.assertRaisesRegex(auth.UserError, "Secret"):
            finish.finish(Trip.objects.get(), quiet)
        Job.objects.filter(kind="finish").update(state=Job.FAILED, error="The app's copy of the look Secret is missing or damaged")
        self.assertNotIn("secret", said())
        self.assertEqual((Trip.objects.get().lut_id, looks.Lut.objects.count()), (lut.id, 1))

    def test_messages_without_paths(self):
        for text in ("It's cut off", "Only 2.1 GB is free", "It's a JPEG/HEIC file, and/or a video", "Take 1 / 2"):
            self.assertEqual(look.plain(text), text)
        for text in ("/Users/sam/x.jpg", "In ~/Pictures", "Gone: /Volumes/CARD", "C:\\Users\\sam", "file:///Users/sam", "(/private/tmp)", "\"/Users/sam/My photos\" /Users/sam"):
            self.assertEqual(look.plain(text), look.VAGUE)

    def test_pictures_have_nothing_inside(self):
        m = self.trip.media.first()
        view = analysis.folder(m.id) / "view.jpg"
        exif = Image.Exif()
        exif[270] = "SECRET EXIF"
        with Image.open(view) as im:
            im.load()
            im.resize((2048, 1365)).save(view, "JPEG", exif=exif, comment="SECRET COMMENT", icc_profile=b"SECRET PROFILE", xmp=b"SECRET XMP")
        for size, longest in (("small", 512), ("large", 1024)):
            data = self.ask(f"/assistant/photos/{m.id}/picture?size={size}")
            self.assertNotIn(b"SECRET", data)
            with Image.open(io.BytesIO(data)) as im:
                self.assertEqual((max(im.size), im.format), (longest, "JPEG"))
                self.assertEqual({k for k in im.info} - {"jfif", "jfif_version", "jfif_unit", "jfif_density"}, set())
                self.assertGreater(np.asarray(im).std(), 5)
        self.ask(f"/assistant/photos/{m.id}/picture?size=full", status=400)
        Media.objects.filter(id=m.id).update(state=Media.TRASHED)
        self.ask(f"/assistant/photos/{m.id}/picture", status=404)

    def test_detailed_pictures_stay_small(self):
        m = self.trip.media.first()
        noise = np.random.default_rng(1).integers(0, 255, (1365, 2048, 3), dtype=np.uint8)
        Image.fromarray(noise).resize((1024, 683)).resize((2048, 1365)).save(analysis.folder(m.id) / "view.jpg", "JPEG", quality=95)
        for size, most in (("small", 90_000), ("large", 260_000)):
            self.assertLess(len(self.ask(f"/assistant/photos/{m.id}/picture?size={size}")), most)

    def test_filters(self):
        a, b, c, d = self.ids
        g = Group.objects.create(trip=self.trip)
        Media.objects.filter(id__in=(a, b)).update(group=g)
        Media.objects.filter(id=a).update(soft=True, orientation=6)
        Media.objects.filter(id=b).update(orientation_source="guessed", sharpness=.001)
        Media.objects.filter(id=c).update(kind=Media.VIDEO, faces=[[0, 0, 1, 1]], taken_at=datetime(2026, 5, 3))
        Media.objects.filter(id=d).update(error="It's cut off")
        self.ask("/suggest", {"suggestions": [{"photo": a, "choice": "album"}]})
        for query, expected in {"": [a, b, d, c], "choice=todo": [b, c], "choice=album": [a], "choice=album,todo": [a, b, c], "kind=video": [c], "shape=vertical": [a], "only=maybe_blurry": [a],
                                "only=rotation_to_check": [b], "only=similar_shots": [a, b], "only=similar_shots,maybe_blurry": [a], "only=with_people": [c], "only=could_not_open": [d], "day=2026-05-03": [c],
                                "part=0": [a, b, c], f"source={self.trip.sources.get().id}&order=newest": [c, b, a], "order=least_sharp&limit=1": [b], f"ids={d},{a}": [a, d]}.items():
            self.assertEqual([p["id"] for p in self.ask(f"/photos?{query}")["photos"]], expected, query)
        for bad in ("choice=best", "only=nudes", "order=random", "kind=raw"):
            self.assertIn("It can be", self.ask(f"/photos?{bad}", status=400)["error"])

    def test_pages(self):
        first = self.ask("/photos?limit=3")
        self.assertEqual((first["total"], len(first["photos"]), first["next"]), (4, 3, 3))
        second = self.ask("/photos?limit=3&start=3")
        self.assertEqual((len(second["photos"]), second["next"]), (1, None))
        with mock.patch.object(look, "LIMIT", 2):
            self.assertEqual(len(self.ask("/photos?limit=9999")["photos"]), 2)

    def test_similar_shots(self):
        g = Group.objects.create(trip=self.trip, resolved=True)
        Media.objects.filter(id__in=self.ids[:3]).update(group=g)
        Media.objects.filter(id=self.ids[1]).update(sharpness=.9)
        one = self.ask("/sets")["sets"][0]
        # That the owner settled it is theirs to tell.
        self.assertEqual((one["shots"], one["sharpest"], one["you_chose_for_all"]), (3, self.ids[1], False))
        self.ask("/suggest", {"suggestions": [{"photo": i, "choice": "reject"} for i in self.ids[:3]]})
        self.assertTrue(self.ask("/sets")["sets"][0]["you_chose_for_all"])

    def test_parts_without_a_name_show_once_it_may_name_them(self):
        p = self.trip.parts.create(about={"near": "Praia", "why": "place"})
        Media.objects.filter(id=self.ids[0]).update(part=p)
        self.assertNotIn("Praia", json.dumps(self.ask("")))
        self.allow()
        self.assertEqual(self.ask("")["parts_without_a_name"][0]["near"], "Praia")

    def test_numbers_of_a_trip(self):
        self.vote(["share", "album", "reject"])
        t = self.ask("")
        self.assertEqual((t["photos_and_videos"], t["decided"], t["still_to_decide"]), (4, 3, 1))
        self.assertEqual({k: t["finishing"][k] for k in ("album", "share", "moved_to_rejects")}, {"album": 2, "share": 1, "moved_to_rejects": 1})
        self.assertEqual(self.ask("/assistant/trips")["trips"][0]["decided"], 3)
        self.ask("/assistant/trips/999", status=404)


class SuggestTest(AssistantTest):
    def test_suggestions_are_only_advice(self):
        self.vote(["album"])
        self.ask("/suggest", {"suggestions": [{"photo": i, "choice": "reject"} for i in self.ids]})
        self.assertEqual(choices.decided(self.trip), {self.ids[0]: "album"})
        self.assertEqual(Vote.objects.filter(person=self.me).count(), 4)
        self.assertEqual(Vote.objects.get(person=self.owner).choice, "album")
        self.assertFalse(choices.confirmed_rejects(self.trip).exists())
        self.sign_in()
        t = self.client.get(f"/api/trips/{self.trip.id}").json()
        self.assertIn({"id": self.me.id, "name": "Assistant", "role": "assistant"}, t["people"])

    def test_it_isnt_listed_before_it_suggests_something(self):
        self.sign_in()
        self.assertEqual([p["role"] for p in self.client.get(f"/api/trips/{self.trip.id}").json()["people"]], ["owner", "voter"])

    def test_bad_suggestions_change_nothing(self):
        other = Trip.objects.create(name="Other")
        for bad in ([], [{"photo": 999, "choice": "album"}], [{"photo": self.ids[0], "choice": "trash"}], [{"photo": i, "choice": "album"} for i in range(51)], [{"photo": self.ids[0]}], "x"):
            self.ask("/suggest", {"suggestions": bad}, status=400)
        self.ask(f"/assistant/trips/{other.id}/suggest", {"suggestions": [{"photo": self.ids[0], "choice": "album"}]}, status=400)
        self.assertFalse(Vote.objects.exists() or AssistantChange.objects.exists())

    def test_numbers_that_are_too_big_are_refused_like_other_nonsense(self):
        for huge in (10 ** 30, 1e308):
            self.ask("/suggest", {"suggestions": [{"photo": huge, "choice": "album"}]}, status=400)

    def test_never_in_a_split_deck(self):
        choices.switch(self.trip, Trip.SPLIT)
        self.assertIn("split deck", self.ask("/suggest", {"suggestions": [{"photo": self.ids[0], "choice": "album"}]}, status=400)["error"])
        self.assertFalse(Vote.objects.exists() or Decision.objects.exists() or AssistantChange.objects.exists())

    def test_earlier_suggestions_dont_decide_a_split_deck(self):
        a, b, *_ = self.ids
        self.ask("/suggest", {"suggestions": [{"photo": a, "choice": "reject"}, {"photo": b, "choice": "maybe"}]})
        self.vote([None, "maybe"])
        self.sign_in()
        self.assertEqual(self.client.get(f"/api/trips/{self.trip.id}/mode").json(), {"mine": 0, "theirs": 0, "unsure": 1})
        choices.switch(self.trip, Trip.SPLIT)
        self.assertFalse(Decision.objects.exists())
        # The assistant not being sure doesn't count as a second person.
        self.assertFalse(choices.shown(self.owner, self.trip.media.all())[b]["stuck"])
        self.friend.delete()
        self.assertTrue(choices.shown(self.owner, self.trip.media.all())[b]["stuck"])

    def test_the_owner_can_remove_them(self):
        self.vote(["album"])
        for i in self.ids[:3]:
            self.ask("/suggest", {"suggestions": [{"photo": i, "choice": "share"}]})
        line, = self.settings_say()["log"]
        self.assertEqual((line["kind"], line["count"], line["can_undo"]), ("suggest", 3, True))
        self.settings_say({"action": "undo", "change": line["id"]})
        self.assertEqual(list(Vote.objects.values_list("person", flat=True)), [self.owner.id])
        self.assertTrue(self.settings_say()["log"][0]["undone"])


class ChangeTest(AssistantTest):
    def setUp(self):
        super().setUp()
        self.allow()

    def test_parts(self):
        a, b, c, d = self.ids
        sintra = self.ask("/parts", {"action": "put", "name": "Sintra", "photos": [a, b]})["parts"][0]["id"]
        self.ask("/parts", {"action": "put", "name": "Beach", "photos": [c, d]})
        self.ask("/parts", {"action": "name", "part": sintra, "name": "Sintra hills"})
        self.ask("/parts", {"action": "take", "photos": [b]})
        beach = Part.objects.get(name="Beach").id
        self.ask("/parts", {"action": "merge", "part": beach, "into": sintra})
        self.assertEqual([(p["name"], p["photos"]) for p in self.ask("")["parts"]], [("Sintra hills", 3)])
        self.ask("/parts", {"action": "remove", "part": sintra})
        self.assertFalse(Part.objects.exists())
        log = [{k: line.get(k) for k in ("action", "name", "into", "count", "can_undo")} for line in reversed(self.settings_say()["log"])]
        self.assertEqual(log[2], {"action": "name", "name": "Sintra", "into": "Sintra hills", "count": 2, "can_undo": False})
        self.assertEqual([(line["action"], line["name"], line["into"], line["count"]) for line in log],
                         [("put", None, "Sintra", 2), ("put", None, "Beach", 2), ("name", "Sintra", "Sintra hills", 2), ("take", None, None, 1), ("merge", "Beach", "Sintra hills", 2), ("remove", "Sintra hills", None, 3)])

    def test_it_cant_look_for_parts(self):
        """That asks Apple what places are called, which is for the owner to allow."""
        with mock.patch("media.helper.stream") as apple:
            self.ask("/parts", {"action": "find"}, status=400)
            self.ask("/parts", {"action": "put", "name": "Sintra", "photos": self.ids})
        apple.assert_not_called()
        self.trip.refresh_from_db()
        self.assertFalse(self.trip.find_parts or Job.objects.exists())

    def test_turning_and_undoing_it(self):
        a, b, c, _ = self.ids
        Media.objects.filter(id=a).update(orientation=8, orientation_source="guessed")
        Media.objects.filter(id=b).update(orientation=1, orientation_source="guessed")
        self.assertEqual(self.ask("/turn", {"photos": [a, c], "turns": 1})["turned"], [a, c])
        self.ask("/turn", {"photos": [c], "turns": 1})
        self.assertEqual(self.ask("/turn", {"photos": [b, c], "turns": 0}), {"confirmed": [b], "left_alone": [c]})
        self.assertEqual([Media.objects.get(id=i).orientation for i in (a, b, c)], [1, 1, 3])
        line, = self.settings_say()["log"]
        # The owner turned one since, so that one stays.
        self.post("/api/media/rotate", {"ids": [c], "turns": 1})
        self.assertEqual(self.settings_say({"action": "undo", "change": line["id"]})["left"], 1)
        self.assertEqual([(m.orientation, m.orientation_source) for m in (Media.objects.get(id=i) for i in (a, b, c))], [(8, "guessed"), (1, "guessed"), (8, "manual")])
        self.sign_in()
        self.assertEqual(self.post("/api/assistant", {"action": "undo", "change": line["id"]}).status_code, 400)

    def test_turning_checks_what_it_gets(self):
        other = Trip.objects.create(name="Other")
        for path, bad in ((f"/assistant/trips/{other.id}/turn", {"photos": self.ids, "turns": 1}), ("/turn", {"photos": self.ids, "turns": 5}), ("/turn", {"photos": self.ids, "turns": True}), ("/turn", {"photos": [], "turns": 1}), ("/turn", {"photos": list(range(60)), "turns": 1})):
            self.ask(path, bad, status=400)
        self.assertEqual(set(Media.objects.values_list("orientation", flat=True)), {1})

    def test_importing_again(self):
        self.photos(5)
        s = self.trip.sources.get()
        self.ask("/import", {"source": s.id})
        self.assertIn("current task", self.ask("/import", {"source": s.id}, status=400)["error"])
        self.run_jobs()
        self.assertEqual(self.trip.media.count(), 5)
        self.assertEqual(self.ask("")["tasks"][-1]["added"], 1)
        self.assertEqual([(line["kind"], line["source"], line["can_undo"]) for line in self.settings_say()["log"]], [("import", "Test", False)])

    def test_stopping_an_import(self):
        self.photos(5)
        s = self.trip.sources.get()
        waiting = self.ask("/import", {"source": s.id})["task"]
        self.assertEqual(self.ask("/stop", {"task": waiting})["state"], Job.STOPPED)
        self.assertIsNone(worker.next_job())
        running = Job.objects.create(trip=self.trip, kind="import", params={"source": s.id}, state=Job.RUNNING)
        self.assertEqual(self.ask("/stop", {"task": running.id})["state"], Job.STOPPING)
        self.assertEqual(self.ask("/stop", {"task": running.id})["state"], Job.STOPPING)
        self.assertEqual([(t["state"]) for t in self.ask("")["tasks"]], [Job.STOPPING, Job.STOPPED])
        self.assertIn("current task", self.ask("/import", {"source": s.id}, status=400)["error"])
        self.assertEqual([line["kind"] for line in self.settings_say()["log"]], ["stop", "stop", "import"])

    def test_it_stops_only_imports_of_that_trip(self):
        other = Trip.objects.create(name="Other")
        source = Source.objects.create(trip=other, kind=Source.CARD, location="x", label="X")
        jobs = [Job.objects.create(trip=self.trip, kind="finish", state=Job.RUNNING), Job.objects.create(trip=other, kind="import", state=Job.RUNNING, params={"source": source.id})]
        for j in jobs:
            self.ask("/stop", {"task": j.id}, status=404)
        self.assertEqual(set(Job.objects.values_list("state", flat=True)), {Job.RUNNING})
        self.assertFalse(AssistantChange.objects.exists())

    def test_only_the_owner_carries_on_with_a_phone_that_was_stopped(self):
        phone = Source.objects.create(trip=self.trip, kind=Source.PHONE, location="iPhone", label="iPhone")
        Job.objects.create(trip=self.trip, kind="import", state=Job.STOPPED, params={"source": phone.id})
        self.assertIn("Only the owner", self.ask("/import", {"source": phone.id}, status=400)["error"])

    def test_it_cant_choose_where_to_import_from(self):
        elsewhere = Source.objects.create(trip=Trip.objects.create(name="Other"), kind=Source.FOLDER, location=str(self.root), label="Everything")
        airdrop = Source.objects.create(trip=self.trip, kind=Source.AIRDROP, location=str(self.root), label="AirDrop")
        gone = Source.objects.create(trip=self.trip, kind=Source.FOLDER, location=str(self.root / "gone"), label="Gone")
        for data in ({"source": elsewhere.id}, {"source": airdrop.id}, {"source": gone.id}, {"kind": "folder", "location": str(self.root)}):
            self.assertNotIn(str(self.root), self.ask("/import", data, status=400)["error"])
        self.assertFalse(Job.objects.exists())

    def test_finishing_and_undoing_it(self):
        self.assertIn("Nothing is marked", self.ask("/finish", {}, status=400)["error"])
        self.vote(["album", "reject"])
        self.assertEqual(self.ask("/finish", {"divide_by": "days"})["doing"]["album"], 1)
        self.run_jobs()
        self.assertEqual(self.ask("")["finishing"]["album_divided_by"], "days")
        self.assertEqual(Media.objects.filter(state=Media.REJECTED).count(), 1)
        line, = self.settings_say()["log"]
        self.assertTrue(line["can_undo"])
        self.settings_say({"action": "undo", "change": line["id"]})
        self.assertEqual(Media.objects.filter(state=Media.ACTIVE).count(), 4)
        self.assertFalse(self.ask("")["finished"])

    def test_it_can_undo_finishing_and_edited_files_stay(self):
        self.vote(["album"])
        finish.finish(self.trip, quiet)
        made = next((settings.PHOTO_TRIPS / "Lisbon" / "Album").iterdir())
        made.write_bytes(b"edited")
        said = self.ask("/undo", {})
        self.assertEqual(said, {"undone": True, "kept_because_edited": 1})
        self.assertEqual(made.read_bytes(), b"edited")
        self.ask("/undo", {}, status=400)

    def test_a_finish_the_owner_made_since_isnt_undone_from_the_log(self):
        self.vote(["album"])
        self.ask("/finish", {})
        self.run_jobs()
        self.sign_in()
        self.post(f"/api/trips/{self.trip.id}/finish", {})
        self.run_jobs()
        self.assertEqual([line["can_undo"] for line in self.settings_say()["log"]], [False])

    def test_nothing_it_does_unlocks_the_trash_or_a_camera(self):
        self.ask("/suggest", {"suggestions": [{"photo": i, "choice": "reject"} for i in self.ids]})
        self.vote(["album"])
        self.trip.album_verified_at = datetime.now()
        self.trip.save()
        self.ask("/finish", {})
        self.run_jobs()
        self.trip.refresh_from_db()
        self.assertIsNone(self.trip.album_verified_at)
        self.assertFalse(Media.objects.exclude(state=Media.ACTIVE).exists())


class NoDevicesTest(AssistantTest):
    def test_no_device_is_ever_made(self):
        Device.objects.all().delete()
        self.ask("/assistant/trips")
        self.assertFalse(Device.objects.filter(person=self.me).exists())
        self.assertEqual(auth.DeviceMiddleware(lambda r: mock.MagicMock())(RequestFactory().get("/api/trips", headers={"Authorization": f"Bearer {self.token}"})).status_code, 403)
