"""Tidying the folder in Google Drive a trip came from, against a stand-in that loses answers and changes things meanwhile."""
import io
import re
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from django.conf import settings
from django.core.management import call_command
from django.utils import timezone
from PIL import Image

from media import choices, files, finish, stop, tell, tidy
from media.models import Action, Decision, DriveFile, Finished, Job, Media, Trip, Vote
from media.sources.drive_changes import DriveChanges

from .fake_drive import CHANGING, READING, ROOT
from .test_drive import DriveCase


class TidyCase(DriveCase):
    """A finished trip from a folder in Drive with four photos: two were turned down and two kept."""
    def setUp(self):
        super().setUp()
        self.connect()
        self.made = self.fill(4)
        self.bring()
        self.items = list(self.trip.media.filter(still=None).order_by("id"))
        self.source = self.trip.sources.get()
        for m, choice in zip(self.items, (Vote.REJECT, Vote.REJECT, Vote.ALBUM, Vote.SHARE)):
            self.vote(m, choice)
        self.finish()
        self.allow()

    def vote(self, m, choice, person=None):
        Vote.objects.update_or_create(media=m, person=person or self.owner, defaults={"choice": choice})

    def finish(self):
        finish.finish(self.trip, lambda *a: None)
        self.trip.refresh_from_db()

    def allow(self):
        page = self.act("connect", **{"from": "http://localhost:3000"})["page"]
        q = {k: v[0] for k, v in parse_qs(urlsplit(page).query).items()}
        back = self.client.get("/api/drive/callback", {"state": q["state"], "code": self.drive.allow(q["code_challenge"], q["scope"])})
        self.assertEqual(back["Location"], f"http://localhost:3000/trips/{self.trip.id}/finish?drive=connected")

    def act(self, action, status=200, **more):
        r = self.post(f"/api/trips/{self.trip.id}/drive", {"action": action, **more})
        self.assertEqual(r.status_code, status, r.content)
        return r.json()

    def page(self):
        return self.client.get(f"/api/trips/{self.trip.id}/drive").json()

    def task(self, action, state=Job.DONE, **more):
        """Ask for something and let the worker do it."""
        id = self.act(action, **more)["job"]
        self.work_all()
        job = Job.objects.get(id=id)
        self.assertEqual(job.state, state, job.error)
        return job

    def work_all(self):
        with mock.patch("media.helper.build"), mock.patch("media.analysis.analyze", return_value={}):
            call_command("worker", once=True)

    def check(self, **more):
        return self.task("check", folder=self.source.id, **more).result

    def tidy(self, state=Job.DONE, **more):
        return self.task("trash", state, token=self.check(**more)["token"])

    def file(self, m, ending=""):
        return self.drive.files[m.in_drive.get(ending=ending).file]

    def trashed(self):
        return {f["name"] for f in self.drive.files.values() if f["trashed"]}

    def said(self):
        return [p["problem"] for p in tell.unseen(self.trip)]

    def stays(self, why, **more):
        """Nothing may go for the first photo, and the owner hears why."""
        out = self.check(**more)
        self.assertIn(why, {p["file"]: p["problem"] for p in out["problems"]}[self.items[0].filename])
        self.assertEqual(out["photos"], 1)

    def right_after_the_first(self, do):
        """Something that happens once the first file is in Drive's trash."""
        real, once = DriveChanges.trash, [do]

        def trash(drive, file):
            out = real(drive, file)
            while once:
                once.pop()()
            return out
        return mock.patch.object(DriveChanges, "trash", trash)

    def only(self, *items):
        self.assertEqual(self.trashed(), {m.filename for m in items})


class SigningInTest(TidyCase):
    def test_only_the_second_sign_in_may_change_anything(self):
        self.assertEqual({s for s in self.drive.refresh.values()}, {READING, CHANGING})
        self.assertEqual((settings.DATA_DIR / "drive-tidy-login.json").stat().st_mode & 0o777, 0o600)
        self.act("disconnect")
        self.assertFalse(self.page()["connected"])
        # The one that reads still works, because Google would have taken back both.
        self.assertTrue(self.account()["connected"])
        for action in ("check", "back", "add"):
            self.assertIn("Sign in to Google Drive first", self.act(action, 400, folder=self.source.id)["error"])

    def test_a_sign_in_without_the_permission(self):
        self.act("disconnect")
        self.drive.scopes = READING
        page = self.act("connect", **{"from": "http://localhost:3000"})["page"]
        state, challenge = re.search(r"state=([\w-]+)", page)[1], re.search(r"code_challenge=([\w-]+)", page)[1]
        self.assertTrue(self.client.get("/api/drive/callback", {"state": state, "code": self.drive.allow(challenge, CHANGING)})["Location"].endswith("drive=permissions"))
        self.assertFalse(self.page()["connected"])
        self.assertEqual(self.client.get("/api/drive/callback", {"state": "guess"}).status_code, 400)

    def test_no_code_can_delete_for_good_or_write_over_a_file(self):
        everything = {p: p.read_text() for p in (settings.BASE_DIR / "media").rglob("*.py") if "tests" not in p.parts}
        for p, code in everything.items():
            self.assertNotRegex(code, r"emptyTrash|files\.delete|files/trash", p)
        for name in ("drive.py", "drive_changes.py"):
            self.assertNotIn("DELETE", everything[settings.BASE_DIR / "media" / "sources" / name])
        # And nothing else asks Drive for a change.
        changing = [p.name for p, code in everything.items() if re.search(r"DriveChanges|drive_changes import", code) and p.name != "drive_changes.py"]
        self.assertEqual(sorted(changing), ["finished.py", "tidy.py", "tidy_views.py"])


class TrashTest(TidyCase):
    def test_what_was_turned_down_goes_after_a_yes_and_comes_back(self):
        out = self.check()
        self.assertEqual((out["photos"], out["files"], out["shared"], out["last"], out["problems"]), (2, 2, 0, 0, []))
        self.assertEqual(self.trashed(), set())
        job = self.trip.jobs.filter(kind="drive-check").latest("id")
        self.assertEqual(self.client.get(f"/api/trips/{self.trip.id}/drive?list={job.id}").json()["files"], [m.filename for m in self.items[:2]])
        done = self.task("trash", token=out["token"]).result
        self.assertEqual((done["photos"], done["files"], done["problems"]), (2, 2, []))
        self.only(*self.items[:2])
        folder = self.page()["folders"][0]
        self.assertEqual((folder["rejected"], folder["trash"]["photos"]), (0, 2))
        # Nothing is left to do, and what's in the trash isn't listed as something strange.
        self.assertEqual((self.check()["photos"], self.check()["problems"]), (0, []))
        self.assertEqual(self.task("back", folder=self.source.id).result["back"], 2)
        self.assertEqual(self.trashed(), set())
        self.assertEqual(self.page()["folders"][0]["rejected"], 2)
        self.assertEqual({id: f["data"] for id, f in self.drive.files.items() if id in self.made}, self.made)

    def test_a_yes_is_only_for_the_list_that_was_shown(self):
        token = self.check()["token"]
        self.assertIn("too old", self.act("trash", 400, token="made-up")["error"])
        self.assertIn("too old", self.act("trash", 400, token=token[:-2])["error"])
        job = self.trip.jobs.filter(kind="drive-check").latest("id")
        job.params["units"].popitem()
        job.save()
        self.assertIn("Something changed", self.act("trash", 400, token=token)["error"])
        token = self.check()["token"]
        self.finish()
        self.assertIn("Something changed", self.act("trash", 400, token=token)["error"])
        self.assertEqual(self.trashed(), set())

    def test_a_choice_made_since_counts(self):
        token = self.check()["token"]
        self.vote(self.items[0], Vote.ALBUM)
        self.assertEqual(self.task("trash", token=token).result["photos"], 1)
        self.only(self.items[1])
        self.assertEqual(len(self.said()), 1)

    def test_a_choice_made_while_it_goes_brings_it_back(self):
        token = self.check()["token"]
        with self.right_after_the_first(lambda: self.vote(self.items[0], Vote.ALBUM)):
            self.assertEqual(self.task("trash", token=token).result["photos"], 1)
        self.only(self.items[1])
        self.assertEqual(self.said(), [tidy.CHOSEN])

    def test_everything_else_stays(self):
        # Not sure, unsorted, and what the app doesn't know.
        self.vote(self.items[0], Vote.MAYBE)
        Vote.objects.filter(media=self.items[1]).delete()
        self.drive.add("notes.txt", b"hello", self.folder)
        out = self.check()
        self.assertEqual((out["photos"], out["problems"]), (0, []))
        self.assertIn("nothing to remove", self.act("trash", 400, token=out["token"])["error"])

    def test_a_split_deck_needs_the_owners_no_as_well(self):
        Trip.objects.filter(id=self.trip.id).update(mode=Trip.SPLIT)
        self.trip.refresh_from_db()
        for m in self.items[:2]:
            Decision.objects.create(media=m, choice=Vote.REJECT, person=self.owner, tag=choices.new_tag(), decided_at=timezone.now())
        Vote.objects.filter(media=self.items[0]).delete()
        self.stays("your own No")

    def test_no_after_the_finish_waits_for_the_next_one(self):
        self.vote(self.items[2], Vote.REJECT)
        out = self.check()
        self.assertEqual(out["photos"], 2)
        self.assertIn("Finish again first", out["problems"][0]["problem"])

    def test_changed_moved_or_missing_in_drive(self):
        f = self.file(self.items[0])
        was = dict(f)
        for change, why in (({"data": b"other"}, "was changed in Google Drive"), ({"parents": [ROOT]}, "isn't in that folder"), ({"trashed": True}, "isn't in that folder"),
                            ({"mine": False}, "belongs to somebody else"), ({"can": {"canTrash": False}}, "may not remove")):
            f.update(change)
            self.stays(why)
            f.update(was)
        del self.drive.files[f["id"]]
        self.stays("isn't in that folder")

    def test_changed_between_the_list_and_the_yes(self):
        token = self.check()["token"]
        self.drive.replace(self.file(self.items[0])["id"], b"other")
        self.assertEqual(self.task("trash", token=token).result["photos"], 1)
        self.only(self.items[1])
        self.assertIn("was changed in Google Drive", self.said()[0])

    def test_replaced_at_the_last_moment_comes_back(self):
        token, id = self.check()["token"], self.file(self.items[0])["id"]
        self.drive.meanwhile["files.update"] = [lambda: self.drive.replace(id, b"other")]
        self.task("trash", token=token)
        self.only(self.items[1])
        self.assertIn("just then", self.said()[0])

    def test_a_folder_that_was_moved_elsewhere(self):
        inner = self.drive.add("Day 2", None, self.folder)
        self.drive.files[self.file(self.items[0])["id"]]["parents"] = [inner]
        DriveFile.objects.filter(media=self.items[0]).update(folder=inner)
        token = self.check()["token"]
        # Right after everything was listed again, so only asking for that one shows it.
        real = tidy.here

        def moved(drive, unit):
            self.drive.files[inner]["parents"] = [ROOT]
            return real(drive, unit)
        with mock.patch("media.tidy.here", moved):
            self.assertEqual(self.task("trash", token=token).result["photos"], 1)
        self.only(self.items[1])

    def test_the_macs_copy_has_to_be_there_and_the_same(self):
        path = Path(Media.objects.get(id=self.items[0].id).path)
        was = path.read_bytes()
        path.write_bytes(was[:-1] + b"x")
        self.stays("isn't the same file")
        path.unlink()
        self.stays("isn't in the trip's folder on this Mac")

    def test_what_isnt_on_the_mac_only_goes_when_that_is_said(self):
        Media.objects.filter(id=self.items[0].id).update(state=Media.TRASHED)
        self.assertEqual((self.page()["folders"][0]["rejected"], self.page()["folders"][0]["gone"]), (1, 1))
        self.stays("can be the last")
        out = self.check(gone=True)
        self.assertEqual((out["photos"], out["last"]), (2, 1))
        self.task("trash", token=out["token"])
        self.only(*self.items[:2])

    def test_another_trip_uses_it(self):
        other = Trip.objects.create(name="Other")
        s = other.sources.create(kind="drive", location=self.folder)
        Media.objects.create(trip=other, source=s, filename="a.jpg", path="/nowhere/a.jpg", origin=Media.objects.get(id=self.items[0].id).origin, kind="photo", size=1, sha256="x")
        self.stays("Another photo or trip")

    def test_shared_with_others_is_said(self):
        self.file(self.items[0])["shared"] = True
        self.assertEqual(self.check()["shared"], 1)

    def test_two_folders_deep_and_a_whole_drive(self):
        self.source.location = "root"
        self.source.save()
        self.assertEqual(self.tidy().result["photos"], 2)
        self.only(*self.items[:2])

    def test_stopping(self):
        token = self.check()["token"]
        id = self.act("trash", token=token)["job"]

        def ask():
            Job.objects.filter(id=id).update(state=Job.STOPPING)
            stop.asked.set()
        with self.right_after_the_first(ask):
            self.work_all()
        job = Job.objects.get(id=id)
        self.assertEqual((job.state, job.result["photos"]), (Job.STOPPED, 1))
        self.assertEqual(len(self.trashed()), 1)
        self.assertFalse(tidy.open_ones(self.trip).exists())


class PowerTest(TidyCase):
    """After a power cut this Mac can have forgotten what it only had in memory, and Drive hasn't."""
    def test_what_is_asked_for_is_on_the_disk_first(self):
        token, order = self.check()["token"], []
        trashed, put, made = DriveChanges.trash, DriveChanges.upload, DriveChanges.make_folder

        def noted(name, real, known):
            def ask(drive, file, *more):
                self.assertTrue(known(file), name)
                order.append(name)
                return real(drive, file, *more)
            return ask
        with mock.patch("media.files.settled", lambda: order.append("written")), \
                mock.patch.object(DriveChanges, "trash", noted("trash", trashed, lambda f: any(f in a.details["asked"] for a in tidy.open_ones(self.trip)))), \
                mock.patch.object(DriveChanges, "upload", noted("upload", put, lambda f: Finished.objects.filter(file=f).exists())), \
                mock.patch.object(DriveChanges, "make_folder", noted("folder", made, lambda f: Finished.objects.filter(file=f).exists())):
            self.task("trash", token=token)
            self.task("add", folder=self.source.id)
        asked = [i for i, what in enumerate(order) if what != "written"]
        self.assertEqual([order[i] for i in asked], ["trash", "trash", "folder", "upload", "upload"])
        self.assertEqual([order[i - 1] for i in asked], ["written"] * 5)


class TroubleTest(TidyCase):
    def test_lost_answers_and_a_busy_drive(self):
        self.drive.lose = {"files.update": 1}
        self.drive.fail = {"files.get": [(403, "userRateLimitExceeded"), 500], "files.update": [429, 503]}
        self.assertEqual(self.tidy().result["photos"], 2)
        self.only(*self.items[:2])
        self.drive.lose = {"files.update": 1}
        self.assertEqual(self.task("back", folder=self.source.id).result["problems"], [])
        self.assertEqual(self.trashed(), set())

    def test_refused_for_one_file(self):
        self.drive.fail = {"files.update": [(403, "insufficientFilePermissions")]}
        self.assertEqual(self.tidy().result["photos"], 1)
        self.only(self.items[1])
        self.assertIn("may not change it", self.said()[0])

    def test_the_connection_ends_after_it_was_asked(self):
        token = self.check()["token"]
        self.drive.lose = {"files.update": 5}
        job = self.task("trash", Job.FAILED, token=token)
        self.assertIn("Can't reach Google Drive", job.error)
        self.assertEqual(self.page()["open"], 1)
        # It did go, and the owner still doesn't want it.
        self.only(self.items[0])
        self.task("settle")
        self.assertEqual((self.page()["open"], self.page()["folders"][0]["trash"]["photos"]), (0, 1))
        self.only(self.items[0])
        self.assertEqual(self.said(), [])

    def test_chosen_again_before_it_was_settled(self):
        token = self.check()["token"]
        self.drive.lose = {"files.update": 5}
        self.task("trash", Job.FAILED, token=token)
        self.vote(self.items[0], Vote.SHARE)
        # As when the app starts again.
        tidy.later()
        self.work_all()
        self.assertEqual(self.trashed(), set())
        self.assertIn("chosen just as it went", self.said()[0])
        self.assertEqual(self.page()["open"], 0)

    def test_what_somebody_else_trashed_isnt_brought_back(self):
        row = self.items[0].in_drive.get()
        Action.objects.create(trip=self.trip, kind=tidy.KIND, details={"source": self.source.id, "media": [self.items[0].id], "files": [[row.file, row.name, row.digest]], "asked": [], "gone": [], "done": False})
        self.drive.files[row.file]["trashed"] = True
        self.task("settle")
        self.only(self.items[0])

    def test_the_sign_in_ends_halfway(self):
        token = self.check()["token"]
        # Google takes the first question, and the sign-in is over by the second.
        with self.right_after_the_first(lambda: self.drive.end()):
            job = self.task("trash", Job.FAILED, token=token)
        self.assertIn("1 photo is in Drive's trash", job.error)
        self.assertEqual((len(self.trashed()), self.page()["connected"], self.page()["open"]), (1, False, 0))
        self.allow()
        self.task("back", folder=self.source.id)
        token = self.check()["token"]
        self.drive.fail = {"files.update": [401, 401]}
        job = self.task("trash", Job.FAILED, token=token)
        self.assertIn("connect it again", job.error)
        self.assertEqual((self.trashed(), self.page()["connected"], self.page()["open"]), (set(), False, 1))
        self.allow()
        self.task("settle")
        self.assertEqual((self.trashed(), self.page()["open"]), (set(), 0))

    def test_back_when_google_deleted_it_or_its_folder_is_in_the_trash(self):
        self.tidy()
        del self.drive.files[self.items[0].in_drive.get().file]
        self.drive.files[self.folder]["trashed"] = True
        out = self.task("back", folder=self.source.id).result
        self.assertEqual({p["file"]: p["problem"][:20] for p in out["problems"]}, {self.items[0].filename: "It isn't in Drive's ", self.items[1].filename: "The folder it was in"})
        self.drive.files[self.folder]["trashed"] = False
        # That one came out of it by itself, and there's nothing left to put back.
        self.task("back", folder=self.source.id)
        self.assertEqual((self.trashed(), self.page()["folders"][0]["trash"]["photos"]), (set(), 0))


class WholeTest(DriveCase):
    """A photo goes with all that belongs to it, or not at all."""
    vote, finish, allow, act, page, task, work_all, check, tidy, trashed, said = (TidyCase.__dict__[k] for k in ("vote", "finish", "allow", "act", "page", "task", "work_all", "check", "tidy", "trashed", "said"))

    def setUp(self):
        super().setUp()
        self.connect()
        self.first, self.second = self.fill(2)
        self.stem = Path(self.drive.files[self.first]["name"]).stem
        self.note = self.drive.add(f"{self.stem}.xmp", b"<x:xmpmeta/>", self.folder)
        self.bring()
        self.source = self.trip.sources.get()
        a, b = self.trip.media.order_by("id")
        self.photo = a if a.in_drive.filter(file=self.first).exists() else b
        self.vote(self.photo, Vote.REJECT)
        self.vote(b if self.photo is a else a, Vote.ALBUM)
        self.finish()
        self.allow()

    def test_all_of_it_goes(self):
        out = self.tidy().result
        self.assertEqual((out["photos"], out["files"]), (1, 2))
        self.assertEqual({i for i, f in self.drive.files.items() if f["trashed"]}, {self.first, self.note})

    def test_one_that_cant_go_keeps_all_of_it(self):
        self.drive.files[self.note]["can"] = {"canTrash": False}
        self.assertEqual(self.check()["photos"], 0)
        self.drive.files[self.note]["can"] = {}
        token = self.check()["token"]
        self.drive.fail = {"files.update": [(403, "insufficientFilePermissions")]}
        self.task("trash", token=token)
        self.assertEqual(self.trashed(), set())
        # The second of them, after the first one is in the trash.
        token = self.check()["token"]
        self.drive.meanwhile["files.update"] = [lambda: self.drive.fail.update({"files.update": []})]
        real, calls = DriveChanges.trash, []

        def second(drive, file):
            calls.append(file)
            if len(calls) == 2:
                self.drive.fail["files.update"] = [(403, "insufficientFilePermissions")]
            return real(drive, file)
        with mock.patch.object(DriveChanges, "trash", second):
            self.task("trash", token=token)
        self.assertEqual((len(calls), self.trashed()), (2, set()))

    def test_interrupted_between_two_files(self):
        token = self.check()["token"]
        real, calls = DriveChanges.trash, []

        def dies(drive, file):
            calls.append(file)
            if len(calls) == 2:
                raise KeyboardInterrupt
            return real(drive, file)
        id = self.act("trash", token=token)["job"]
        with mock.patch.object(DriveChanges, "trash", dies), self.assertRaises(KeyboardInterrupt):
            self.work_all()
        self.assertEqual(len(self.trashed()), 1)
        self.work_all()
        self.assertEqual(Job.objects.get(id=id).state, Job.FAILED)
        self.assertEqual((self.trashed(), self.page()["open"]), (set(), 0))
        self.assertIn("interrupted, so all of it is back", self.said()[0])

    def test_a_note_that_came_later_keeps_it(self):
        self.drive.add(f"{self.stem}.aae", b"<plist/>", self.folder)
        out = self.check()
        self.assertEqual(out["photos"], 0)
        self.assertIn("wasn't imported", out["problems"][0]["problem"])


class FinishedTest(TidyCase):
    def add(self, state=Job.DONE):
        return self.task("add", state, folder=self.source.id)

    def there(self):
        """{name: contents} in the app's folder in Drive."""
        top = Finished.objects.get(sha256="").file
        return {f["name"]: f["data"] for f in self.drive.files.values() if f["parents"] == [top] and not f["trashed"]}

    def album(self):
        return {f"{n:03} {p.name}": p.read_bytes() for n, p in enumerate(sorted((files.photo_dir(self.trip) / "Album").glob("*.jpg")), 1)}

    def test_they_go_in_a_folder_of_their_own_in_order(self):
        out = self.add().result
        self.assertEqual((out["added"], out["already"], out["count"], out["total"], out["problems"]), (2, 0, 2, 2, []))
        self.assertEqual(self.there(), self.album())
        top = self.drive.files[Finished.objects.get(sha256="").file]
        self.assertEqual((top["name"], top["parents"]), (self.trip.name, [self.folder]))
        self.assertEqual(self.page()["folders"][0]["finished"]["files"], 2)
        out = self.add().result
        self.assertEqual((out["added"], out["already"]), (0, 2))
        # The originals are all still there, and importing again doesn't bring back what the app made.
        self.assertEqual({i: self.drive.files[i]["data"] for i in self.made}, self.made)
        self.assertEqual(self.bring().result["added"], 0)

    def test_finishing_again_replaces_only_its_own(self):
        self.add()
        self.vote(self.items[2], Vote.REJECT)
        self.vote(self.items[0], Vote.ALBUM)
        self.finish()
        mine = self.drive.add("mine.jpg", b"mine", Finished.objects.get(sha256="").file)
        out = self.add().result
        self.assertEqual((out["count"], out["total"], out["problems"]), (2, 2, []))
        self.assertEqual(self.there(), {**self.album(), "mine.jpg": b"mine"})
        self.assertFalse(self.drive.files[mine]["trashed"])

    def test_one_somebody_changed_stays(self):
        self.add()
        row = Finished.objects.exclude(sha256="").first()
        self.drive.replace(row.file, b"edited there")
        out = self.add().result
        self.assertEqual((out["added"], out["count"]), (1, 2))
        self.assertIn("Somebody changed it", out["problems"][0]["problem"])
        self.assertEqual(self.drive.files[row.file]["data"], b"edited there")
        self.assertFalse(self.drive.files[row.file]["trashed"])

    def test_an_old_one_stays_when_drive_doesnt_say_whats_in_it(self):
        self.add()
        self.vote(self.items[2], Vote.REJECT)
        row = Finished.objects.get(name__endswith=f" {Path(self.items[2].filename).stem}.jpg")
        self.drive.replace(row.file, b"edited there")
        self.drive.files[row.file]["sums"] = "md5"
        self.finish()
        out = self.add().result
        self.assertFalse(self.drive.files[row.file]["trashed"])
        self.assertIn("doesn't say", " ".join(p["problem"] for p in out["problems"]))

    def test_a_folder_with_that_name_stays_as_it_is(self):
        theirs = self.drive.add(self.trip.name, None, self.folder)
        self.add()
        self.assertEqual([f for f in self.drive.files.values() if f["parents"] == [theirs]], [])
        self.assertEqual(self.page()["folders"][0]["finished"]["name"], f"{self.trip.name} (Trip Sorter)")

    def test_lost_answers_never_make_two(self):
        self.drive.lose = {"files.create": 1, "upload.start": 1, "upload.put": 1, "files.generateIds": 1}
        self.assertEqual(self.add().result["count"], 2)
        self.assertEqual(self.there(), self.album())
        self.assertEqual(sum(f["name"] == self.trip.name and f["parents"] == [self.folder] for f in self.drive.files.values()), 1)

    def test_it_arrives_damaged(self):
        self.drive.garble = 1
        self.assertEqual(self.add().result["count"], 2)
        self.assertEqual(self.there(), self.album())
        self.vote(self.items[0], Vote.ALBUM)
        self.finish()
        self.drive.garble = 9
        out = self.add().result
        self.assertIn("damaged twice", out["problems"][0]["problem"])
        self.assertEqual((out["count"], out["total"]), (2, 3))

    def test_a_large_file_in_parts_and_a_session_that_goes_on(self):
        with mock.patch("media.sources.drive_changes.PART", 256 << 10):
            big = io.BytesIO()
            Image.effect_noise((1400, 1400), 90).convert("RGB").save(big, "JPEG", quality=97)
            (files.photo_dir(self.trip) / "Album" / "zz.jpg").write_bytes(big.getvalue())
            self.assertGreater(len(big.getvalue()), 600 << 10)
            self.drive.lose, self.drive.fail = {"upload.put": 2}, {"upload.put": [503]}
            self.assertEqual(self.add().result["count"], 3)
        self.assertEqual(self.there(), self.album())

    def test_no_room_and_no_permission(self):
        self.drive.room = 10
        self.assertIn("storage is full", self.add(Job.FAILED).error)
        self.drive.room = None
        self.assertEqual(self.add().result["count"], 2)
        self.drive.files[Finished.objects.get(sha256="").file]["trashed"] = True
        self.drive.files[self.folder]["can"] = {"canAddChildren": False}
        self.assertIn("can't add anything", self.add(Job.FAILED).error)

    def test_interrupted_anywhere_it_goes_on(self):
        """Closed after each question to Drive in turn, and started again."""
        for n in range(1, 40):
            real, left = DriveChanges.persist, [n]

            def dies(drive, *a, **k):
                out = real(drive, *a, **k)
                left[0] -= 1
                if not left[0]:
                    raise KeyboardInterrupt
                return out
            self.act("add", folder=self.source.id)
            with mock.patch.object(DriveChanges, "persist", dies):
                try:
                    self.work_all()
                except KeyboardInterrupt:
                    pass
                else:
                    break
            self.work_all()
            out = self.add().result
            self.assertEqual((out["count"], out["problems"]), (len(self.album()), []), n)
            self.assertEqual(self.there(), self.album(), n)
            # Once more from the start, and with another order.
            self.vote(self.items[n % 2], Vote.ALBUM if n % 4 < 2 else Vote.REJECT)
            self.finish()
            if n % 3 == 0:
                self.drive.files[Finished.objects.get(sha256="").file]["trashed"] = True
        else:
            self.fail("It never got through")
