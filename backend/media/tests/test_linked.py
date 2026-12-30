"""Rejected originals that go to the Trash from the folder they're in. Everything here is about what must stay."""
import os
import shutil
from datetime import datetime
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core import signing

from media import choices, files, finish, importer, linked, space, tell, trash, undo
from media.auth import UserError
from media.models import Media, Rescue, Source, Trip, Vote
from media.system import linux

from .base import SorterTest, quiet, write_jpeg, write_nef


class LinkedTest(SorterTest):
    def setUp(self):
        super().setUp()
        self.folder = self.root.resolve() / "pictures"
        for p in (mock.patch("media.system.on_own_disk", lambda p: "drive" not in Path(p).parts), mock.patch("media.linked.in_package", mock.Mock(return_value=False)), mock.patch("media.helper.stream", self.trash)):
            p.start()
            self.addCleanup(p.stop)
        self.seen = {}
        self.bin, self.meanwhile = self.root / "bin", lambda path: None

    def trash(self, command, *args, lines=()):
        assert command == "trash"
        self.bin.mkdir(exist_ok=True)
        for p in list(lines):
            self.meanwhile(p)
            to = self.bin / f"{len(list(self.bin.iterdir()))}-{Path(p).name}"
            os.rename(p, to)
            yield {"trashed": p, "to": str(to)}

    def link(self, folder=None, trip=None):
        source = Source.objects.get_or_create(trip=trip or self.trip, kind=Source.FOLDER, managed=False, location=str(folder or self.folder), label="pictures")[0]
        return importer.run(source, quiet)

    def linked(self, *votes, n=4):
        """Photos in a folder on this Mac, chosen for and finished."""
        self.photos(n, self.folder)
        self.link()
        self.decide(*votes or ["album", "reject", "maybe", None])

    def decide(self, *votes):
        self.vote(votes)
        self.trip.refresh_from_db()
        finish.finish(self.trip, quiet)
        self.trip.refresh_from_db()

    def ids(self):
        """The photos on the list the owner sees now."""
        token = space.usage(self.trip)["linked_rejects"]["token"]
        self.seen = signing.loads(token, salt="linked")["seen"]
        return list(map(int, self.seen))

    def here(self):
        return sorted(p.name for p in self.folder.rglob("*") if p.is_file())

    def let_go(self, ids=None):
        """Says yes to these of the photos that were seen last. One that was never on a list is asked for all the same."""
        ids = self.ids() if ids is None else ids
        return trash.trash_linked(self.trip, trash.sign_linked(self.trip, {i: self.seen.get(str(i), "never") for i in ids}))

    def all_ids(self):
        return list(self.trip.media.values_list("id", flat=True))

    def test_only_rejects_go_and_only_the_ones_that_were_shown(self):
        self.linked("album", "reject", "reject", "maybe", None, n=5)
        self.assertEqual(self.here(), [f"DSC_000{i}.NEF" for i in range(5)])
        place, = space.usage(self.trip)["linked_rejects"]["places"]
        first, second = Media.objects.order_by("taken_at")[1:3]
        self.assertEqual((place["folder"], place["files"], place["size"], self.ids()), (str(self.folder), 2, first.size + second.size, [first.id, second.id]))
        self.assertEqual(trash.trash_rejects(self.trip), {"trashed": 0, "problems": []})
        self.assertEqual(self.let_go([first.id]), {"trashed": 1, "problems": []})
        self.assertEqual(self.here(), ["DSC_0000.NEF", "DSC_0002.NEF", "DSC_0003.NEF", "DSC_0004.NEF"])
        # Asking for all of them still only takes rejects.
        self.assertEqual(self.let_go(self.all_ids())["trashed"], 1)
        self.assertEqual(self.here(), ["DSC_0000.NEF", "DSC_0003.NEF", "DSC_0004.NEF"])
        self.assertEqual(files.hash_file(self.bin / "0-DSC_0001.NEF"), first.sha256)

    def test_through_the_page(self):
        self.linked()
        url, ids = f"/api/trips/{self.trip.id}/trash", space.usage(self.trip)["linked_rejects"]["token"]
        self.sign_in(self.friend)
        self.assertEqual(self.post(url, {"confirm": True, "linked": ids}).status_code, 403)
        self.sign_in()
        self.assertEqual(self.post(url, {"linked": ids}).status_code, 400)
        self.assertEqual(self.post(url, {"confirm": True}).json()["trashed"], 0)
        # The numbers on the page have to be the ones of now, and a list has to be one the app made.
        self.assertEqual(self.post(url, {"confirm": True, "count": 4}).status_code, 400)
        self.assertEqual(self.post(url, {"confirm": True, "linked": ids[:-2] + "xx"}).status_code, 400)
        self.assertEqual(self.post(url, {"confirm": True, "linked": ids}).json()["trashed"], 1)

    def test_everything_after_it_still_works(self):
        self.linked()
        self.let_go()
        undo.undo_last(self.trip)
        self.sign_in()
        self.assertEqual(len(self.client.get(f"/api/trips/{self.trip.id}/media").json()["media"]), 0)
        self.assertEqual(self.link(), {"added": 0, "duplicates": 0, "problems": []})
        self.decide("album")
        self.assertEqual(self.ids(), [])
        # Put back from the Trash by hand, or copied from somewhere else: it stays out, and the owner hears so.
        shutil.copy2(self.bin / "0-DSC_0001.NEF", self.folder / "DSC_0001.NEF")
        self.assertEqual(self.link(), {"added": 0, "duplicates": 0, "problems": [], "rejected_before": 1})
        shutil.copy2(self.bin / "0-DSC_0001.NEF", self.root / "copy.NEF")
        (self.root / "in").mkdir()
        (self.root / "copy.NEF").rename(self.root / "in/copy.NEF")
        self.assertEqual(self.bring_in(Source.FOLDER, self.root / "in")["rejected_before"], 1)

    def test_it_waits_for_a_finish_and_the_owners_own_no(self):
        self.photos(3, self.folder)
        self.link()
        a, b, c = self.trip.media.order_by("taken_at")
        self.vote(["album", "reject", "reject"])
        self.assertEqual((self.ids(), self.let_go(self.all_ids())["trashed"]), ([], 0))
        # Kept when the folders were made, and rejected since. They have to be made again first.
        self.decide("album", "album", "reject")
        self.vote(["album", "reject", "reject"])
        self.assertEqual(self.ids(), [c.id])
        # Rescued by someone else in a split deck.
        Rescue.objects.create(media=c, person=self.friend)
        self.assertEqual((self.ids(), self.let_go(self.all_ids())["trashed"]), ([], 0))
        Rescue.objects.all().delete()
        # Only the other person said no.
        choices.switch(self.trip, "split")
        Vote.objects.filter(media=c, person=self.owner).delete()
        self.assertEqual((self.ids(), self.let_go(self.all_ids())["trashed"]), ([], 0))
        self.assertEqual(len(self.here()), 3)

    def test_what_belongs_to_a_photo_goes_along(self):
        write_nef(self.folder / "P.NEF", 1)
        write_jpeg(self.folder / "P.JPG", 1)
        (self.folder / "P.xmp").write_text("<x/>")
        write_jpeg(self.folder / "K.JPG", 2, when=datetime(2026, 5, 2))
        self.link()
        photo, keep = self.trip.media.order_by("taken_at")
        clip = write_jpeg(self.folder / "P.MOV.jpg", 3, when=datetime(2026, 5, 3))
        self.link()
        Media.objects.filter(path=str(clip)).update(still=photo, kind=Media.VIDEO)
        self.decide("reject", "album")
        self.assertEqual((self.ids(), space.usage(self.trip)["linked_rejects"]["size"]), ([photo.id], sum(p.stat().st_size for p in self.folder.iterdir() if p.name != "K.JPG")))
        self.assertEqual(self.let_go(), {"trashed": 1, "problems": []})
        self.assertEqual(self.here(), ["K.JPG"])
        self.assertEqual(Media.objects.filter(state=Media.TRASHED).count(), 2)

    def test_all_of_it_stays_when_one_file_isnt_what_the_app_read(self):
        write_nef(self.folder / "P.NEF", 1)
        jpeg, note = write_jpeg(self.folder / "P.JPG", 1), self.folder / "P.xmp"
        note.write_text("<x/>")
        write_jpeg(self.folder / "K.JPG", 2, when=datetime(2026, 5, 2))
        self.link()
        self.decide("reject", "album")
        everything = self.here()
        note.write_text("<edited/>")
        said = self.let_go()
        self.assertEqual((said["trashed"], self.here()), (0, everything))
        self.assertIn("P.xmp was changed since the app read it, so all of it stays", said["problems"][0]["problem"])
        # Looking at the folder again reads it, and then it's the owner's choice.
        self.link()
        with mock.patch("media.trash.move_to_trash", return_value=("", {})) as moves:
            self.let_go()
        moves.assert_called_once()
        # From before it was noted what's in it.
        Media.objects.update(beside={})
        found = space.usage(self.trip)["linked_rejects"]
        self.assertEqual((found["places"], [s["count"] for s in found["stay"]]), ([], [1]))
        self.assertIn("Import the folder again", found["stay"][0]["why"])
        self.assertIn("since you saw the list", self.let_go([Media.objects.get(filename="P.NEF").id])["problems"][0]["problem"])
        self.link()
        jpeg.write_bytes(jpeg.read_bytes() + b"x")
        self.assertEqual((self.let_go()["trashed"], self.here()), (0, everything))
        self.link()
        (self.folder / "P.NEF").write_bytes(b"something else")
        self.assertEqual((self.let_go()["trashed"], self.here()), (0, everything))

    def test_a_crash_with_half_of_it_gone(self):
        """What went is noted at once, so it comes back and the photo is whole. Also one that somebody chose since."""
        write_nef(self.folder / "P.NEF", 1)
        write_jpeg(self.folder / "P.JPG", 1)
        (self.folder / "P.xmp").write_text("<x/>")
        write_jpeg(self.folder / "K.JPG", 2, when=datetime(2026, 5, 2))
        self.link()
        self.decide("reject", "album")
        everything, photo = self.here(), self.trip.media.get(filename="P.NEF")
        for stop, then, why in ((1, "reject", "was interrupted"), (2, "reject", "was interrupted"), (2, "album", "was interrupted"), (3, "album", "was chosen")):
            with self.subTest(stop=stop, then=then):
                self.vote(["reject", "album"])

                def dies(command, *args, lines=()):
                    for n, out in enumerate(self.trash(command, lines=lines), 1):
                        yield out
                        if n == stop:
                            raise KeyboardInterrupt
                with mock.patch("media.helper.stream", dies), self.assertRaises(KeyboardInterrupt):
                    self.let_go()
                self.assertEqual(len(self.here()), len(everything) - stop)
                self.vote([then, "album"])
                told, = trash.recover(self.trip)
                self.assertIn(f"{why}" if then == "reject" else "back where it was", told["problem"])
                tell.seen(self.trip, [told["id"]])
                photo.refresh_from_db()
                self.assertEqual((self.here(), photo.state, trash.recover(self.trip)), (everything, Media.ACTIVE, []))
        self.vote(["reject", "album"])
        self.assertEqual(self.let_go(), {"trashed": 1, "problems": []})

    def test_another_file_has_its_name_after_a_crash(self):
        self.linked("album", "reject")
        i, = self.ids()
        path = Path(Media.objects.get(id=i).path)

        def dies(command, *args, lines=()):
            yield from self.trash(command, lines=lines)
            raise KeyboardInterrupt
        with mock.patch("media.helper.stream", dies), self.assertRaises(KeyboardInterrupt):
            self.let_go()
        path.write_bytes(b"new")
        self.assertEqual(trash.recover(self.trip), [])
        self.assertEqual((Media.objects.get(id=i).state, path.read_bytes()), (Media.TRASHED, b"new"))

    def test_where_it_has_to_stay(self):
        """Other disks, links, folders of the app and what someone else uses. Asked at the page and again when it goes."""
        self.linked("album", "reject")
        other = Trip.objects.create(name="Porto")
        m, = Media.objects.filter(id__in=self.ids())
        path, away = Path(m.path), self.root.resolve()

        def at(new):
            new.parent.mkdir(parents=True, exist_ok=True)
            os.rename(path, new)
            Media.objects.filter(id=m.id).update(path=str(new))
            return lambda: (os.rename(new, path), Media.objects.filter(id=m.id).update(path=str(path)))

        def on_a_drive():
            return at(away / "drive/a.NEF")

        def behind_a_linked_folder():
            (away / "way").symlink_to(self.folder)
            Media.objects.filter(id=m.id).update(path=str(away / "way" / path.name))
            return lambda: ((away / "way").unlink(), Media.objects.filter(id=m.id).update(path=str(path)))

        def a_link():
            os.rename(path, away / "real.NEF")
            path.symlink_to(away / "real.NEF")
            return lambda: os.replace(away / "real.NEF", path)

        def in_a_folder_of_the_app():
            return at(settings.PHOTO_TRIPS.resolve() / "Old/Album/a.NEF")

        def in_a_library():
            linked.in_package.return_value = True
            return lambda: setattr(linked.in_package, "return_value", False)

        def also_in_another_trip():
            Source.objects.create(trip=other, kind=Source.FOLDER, managed=False, location=str(away / "x"))
            (away / "x").mkdir()
            os.link(path, away / "x/same.NEF")
            self.link(away / "x", other)
            return lambda: (shutil.rmtree(away / "x"), other.sources.all().delete())

        def in_a_folder_another_trip_reads():
            Source.objects.create(trip=other, kind=Source.FOLDER, managed=False, location=str(away))
            return lambda: other.sources.all().delete()

        def another_photo_has_it():
            extra = Media.objects.create(trip=self.trip, source=m.source, managed=False, filename="b", path=str(path), sha256="b")
            return extra.delete
        for case in (on_a_drive, behind_a_linked_folder, a_link, in_a_folder_of_the_app, in_a_library, also_in_another_trip, in_a_folder_another_trip_reads, another_photo_has_it):
            with self.subTest(case=case.__name__):
                back = case()
                used = space.usage(self.trip)["linked_rejects"]
                self.assertEqual((used["places"], [s["count"] for s in used["stay"]]), ([], [1]))
                said = self.let_go([m.id])
                self.assertEqual((said["trashed"], len(said["problems"]), self.bin.exists()), (0, 1, False))
                back()
        self.assertEqual(self.let_go([m.id])["trashed"], 1)

    def test_what_came_since_the_list_was_seen_keeps_all_of_it_there(self):
        """One more file next to it, one less, or another place."""
        self.linked()
        reject, = self.ids()
        m = Media.objects.get(id=reject)

        def one_more():
            write_jpeg(Path(m.path).with_suffix(".JPG"), 1, when=datetime(2026, 5, 1, 11))
            self.link()

        def one_less():
            Media.objects.filter(id=reject).update(companions=[], beside={})

        def moved():
            os.rename(m.path, self.folder / "other.NEF")
            Media.objects.filter(id=reject).update(path=str(self.folder / "other.NEF"))
        for change in (one_more, one_less, moved):
            with self.subTest(change=change.__name__):
                self.ids()
                change()
                here = self.here()
                said = self.let_go([reject])
                self.assertEqual((said["trashed"], self.here()), (0, here))
                self.assertIn("since you saw the list", said["problems"][0]["problem"])
        self.assertEqual(self.let_go()["trashed"], 1)

    def test_every_folder_that_loses_something_is_on_the_list(self):
        write_nef(self.folder / "A.NEF", 1)
        write_jpeg(self.folder / "K.JPG", 2, when=datetime(2026, 5, 2))
        self.link()
        other = self.root.resolve() / "Dropbox/more"
        other.mkdir(parents=True)
        shutil.copy2(self.folder / "A.NEF", other)
        jpeg = write_jpeg(other / "A.JPG", 1)
        self.link(other)
        self.decide("reject", "album")
        with mock.patch("media.linked.Path.home", return_value=self.root.resolve()):
            shown = space.usage(self.trip)["linked_rejects"]
        self.assertEqual({p["folder"]: (p["files"], p["synced"]) for p in shown["places"]}, {str(self.folder): (1, ""), str(other): (1, "Dropbox")})
        self.assertEqual((shown["count"], shown["size"]), (1, jpeg.stat().st_size + (self.folder / "A.NEF").stat().st_size))
        self.assertEqual((self.let_go()["trashed"], jpeg.exists(), (other / "A.NEF").exists()), (1, False, True))

    def test_a_server_never_has_an_own_disk(self):
        self.assertFalse(linux.on_own_disk(self.root))

    def test_a_choice_made_while_it_goes_keeps_it_there(self):
        self.linked()
        reject, = self.ids()

        def choose(_=None):
            choices.save(self.owner, {reject: choices.read_change({"choice": "album"})})
        # Between looking and moving, and while it moves: then it comes back.
        real = trash.to_trash

        def late(*args):
            choose()
            return real(*args)
        with mock.patch("media.trash.to_trash", late):
            self.assertIn("chosen again", self.let_go([reject])["problems"][0]["problem"])
        self.vote([None, "reject"])
        self.meanwhile = choose
        self.assertEqual(self.let_go([reject])["trashed"], 0)
        self.assertEqual((len(self.here()), Media.objects.filter(state=Media.TRASHED).count()), (4, 0))

    def test_one_that_changes_while_it_goes_stays(self):
        self.linked()
        m, real = Media.objects.get(id=self.ids()[0]), trash.to_trash

        def edited(*args):
            Path(m.path).write_bytes(b"edited")
            return real(*args)
        with mock.patch("media.trash.to_trash", edited):
            self.assertIn("changed just now", self.let_go()["problems"][0]["problem"])
        self.assertEqual(Path(m.path).read_bytes(), b"edited")

    def test_another_file_that_gets_the_name_at_the_last_moment_comes_back(self):
        """With all that belongs to the photo, whichever of its files it was."""
        write_nef(self.folder / "P.NEF", 1)
        write_jpeg(self.folder / "P.JPG", 1)
        write_jpeg(self.folder / "K.JPG", 2, when=datetime(2026, 5, 2))
        self.link()
        self.decide("reject", "album")
        for name in ("P.NEF", "P.JPG"):
            at, old, new = self.folder / name, self.root / f"old {name}", write_nef(self.root / f"new {name}", 50).read_bytes()

            def replace(path, at=at, old=old, new=new):
                if path == str(at) and not old.exists():
                    at.rename(old)
                    at.write_bytes(new)
            self.meanwhile = replace
            said = self.let_go()
            self.assertEqual((said["trashed"], self.here(), at.read_bytes()), (0, ["K.JPG", "P.JPG", "P.NEF"], new))
            self.assertIn("Another file had this name", said["problems"][0]["problem"])
            os.replace(old, at)
            self.meanwhile = lambda path: None
        self.assertEqual(self.let_go()["trashed"], 1)

    def test_a_crash_while_it_goes(self):
        self.linked("album", "reject", "reject")

        def dies(path):
            os.rename(path, self.root / Path(path).name)
            raise KeyboardInterrupt
        a, b = self.ids()
        for i, then in ((a, "reject"), (b, "album")):
            self.meanwhile = dies
            with self.assertRaises(KeyboardInterrupt):
                self.let_go([i])
            Vote.objects.filter(media=i).update(choice=then)
            problems = trash.recover(self.trip)
            m = Media.objects.get(id=i)
            self.assertEqual((m.state, len(problems)), (Media.TRASHED, 0) if then == "reject" else (Media.ACTIVE, 1))
        self.assertIn("Put it back from there into pictures", problems[0]["problem"])
        with self.assertRaisesMessage(UserError, "isn't available"):
            finish.finish(self.trip, quiet)
        os.rename(self.root / m.filename, m.path)
        # It's said until the owner has seen it, and not twice.
        self.assertEqual(trash.recover(self.trip), problems)
        tell.seen(self.trip, [p["id"] for p in problems])
        self.assertEqual(trash.recover(self.trip), [])

    def test_where_it_is_says_who_else_has_it(self):
        home = self.root.resolve() / "home"
        (home / "Library/Mobile Documents/com~apple~CloudDocs/Desktop").mkdir(parents=True)
        with mock.patch("media.linked.Path.home", return_value=home):
            for folder, service in (("Library/Mobile Documents/com~apple~CloudDocs/Trip", "iCloud Drive"), ("Desktop/Trip", "iCloud Drive"), ("Documents/Trip", ""), ("Library/CloudStorage/GoogleDrive-a@b.c/My Drive", "GoogleDrive"),
                                    ("Dropbox/Trip", "Dropbox"), ("OneDrive - Work/x", "OneDrive"), ("Boxes", ""), ("Pictures", "")):
                self.assertEqual(linked.synced(home / folder), service, folder)
