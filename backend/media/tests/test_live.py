import io
import itertools
import os
import shutil
import stat
import struct
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from unittest import mock, skipUnless

import cv2
import numpy as np
from django.conf import settings
from django.db import transaction
from PIL import Image

from media import analysis, choices, files, finish, helper, space, system, tell, trash, undo
from media.auth import UserError
from media.management.commands import worker
from media.models import Action, Media, Person, Source, Vote

from .base import SorterTest, exif_for, picture, quiet, write_jpeg

helper_stream = helper.stream
ID = "0A1B2C3D-0000-4000-8000-00000000000{}"
SHADES = range(20, 230, 7)


class Closed(BaseException):
    """The app ends right here."""


def home_of(path, folder):
    """Where a file is, there or in Rejects."""
    return path if Path(path).exists() else folder / Path(path).name


def apple_note(live_id):
    """The start of the private notes an iPhone writes, with only the Live Photo ID in them."""
    text = live_id.encode() + b"\0"
    return b"Apple iOS\0\0\1MM" + struct.pack(">HHHIII", 1, 17, 2, len(text), 32, 0) + text


def write_still(path, live_id, seed=0, orientation=1):
    path.parent.mkdir(parents=True, exist_ok=True)
    exif = exif_for(orientation=orientation)
    exif.get_ifd(34665)[37500] = apple_note(live_id)
    picture(seed).save(path, "JPEG", quality=92, exif=exif)
    return path


def write_clip(path, size=(320, 240)):
    """Three seconds at ten frames a second. Each frame has its own shade of gray, and a white top left corner."""
    frames = []
    for shade in SHADES:
        im = np.full((size[1], size[0], 3), shade, np.uint8)
        im[:size[1] // 4, :size[0] // 4] = 255
        frames.append(im)
    if not system.MAC:
        # OpenCV can't write H.264 there.
        subprocess.run(["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{size[0]}x{size[1]}", "-r", "10", "-i", "-",
                        "-pix_fmt", "yuv420p", str(path)], input=b"".join(f.tobytes() for f in frames), check=True)
        return path
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"avc1"), 10, size)
    for im in frames:
        out.write(im)
    out.release()
    return path


class LiveTest(SorterTest):
    """Real clips through the real helper. Only the ID is filled in, because nothing here can write one to a clip."""
    def setUp(self):
        super().setUp()
        self.phone = self.root / "phone"
        self.ids = {}
        real = helper.run

        def run(command, *args, lines=()):
            out = real(command, *args, lines=lines)
            if command == "video":
                out[-1]["live_id"] = self.ids.get(Path(args[0]).stem, "")
            return out
        p = mock.patch("media.helper.run", run)
        p.start()
        self.addCleanup(p.stop)

    def live(self, n=1, **k):
        self.ids[f"IMG_{n}"] = ID.format(n)
        write_still(self.phone / f"IMG_{n}.JPG", ID.format(n), n, k.pop("orientation", 1))
        write_clip(self.phone / f"IMG_{n}.MOV", **k)

    def test_a_reject_goes_with_its_clip_or_not_at_all(self):
        """Whichever of the two is locked in Finder, both to Rejects and from there to the Trash."""
        self.live()
        self.live(2)
        self.add()
        m, other = self.still(), self.trip.media.get(filename="IMG_2.JPG")
        Vote.objects.create(person=self.owner, media=m, choice="reject")
        Vote.objects.create(person=self.owner, media=other, choice="album")
        bin_ = self.root / "bin"
        bin_.mkdir()

        def bin_it(command, *args, lines=()):
            for p in lines:
                try:
                    os.rename(p, bin_ / Path(p).name)
                    yield {"trashed": p, "to": str(bin_ / Path(p).name)}
                except OSError as e:
                    yield {"key": p, "error": e.strerror}

        def now():
            for x in (m, m.clip):
                x.refresh_from_db()
            return [m.path, m.clip.path]

        def locked(path, what):
            os.chflags(path, stat.UF_IMMUTABLE)
            try:
                return what()
            finally:
                os.chflags(path, 0)
        paths = now()
        for path in paths:
            out = locked(path, lambda: finish.finish(self.trip, quiet))
            self.assertEqual([p["file"] for p in out["problems"]], [Path(path).name])
            self.assertEqual((now(), [Path(p).exists() for p in paths]), (paths, [True, True]))
            with mock.patch("media.helper.stream", bin_it):
                self.assertEqual(trash.trash_rejects(self.trip), {"trashed": 0, "problems": []})
        self.assertEqual(finish.finish(self.trip, quiet)["problems"], [])
        there = now()
        self.assertEqual({Path(p).parent.name for p in there}, {"Rejects"})
        for path in there:
            with mock.patch("media.helper.stream", bin_it):
                out = locked(path, lambda: trash.trash_rejects(self.trip))
            self.assertEqual((out["trashed"], len(out["problems"]), [Path(p).exists() for p in there], list(bin_.iterdir())), (0, 1, [True, True], []))
        with mock.patch("media.helper.stream", bin_it):
            self.assertEqual(trash.trash_rejects(self.trip), {"trashed": 1, "problems": []})
        now()
        self.assertEqual((m.state, m.clip.state, len(list(bin_.iterdir()))), (Media.TRASHED, Media.TRASHED, 2))

    def test_closed_at_every_step_while_a_live_photo_moves_to_rejects(self):
        """The photo, the note next to it and the clip, with the app closed right before and after each step. Then it's opened, and finished and undone, undone at once, or
        the rejects go to the Trash."""
        self.closed_at_every_step(locks=False)

    @skipUnless(system.MAC, "Only the Finder locks files")
    def test_closed_at_every_step_while_a_live_photo_comes_back(self):
        """The clip is locked, so the photo that moved already goes home again."""
        self.closed_at_every_step(locks=True)

    def closed_at_every_step(self, locks):
        self.live()
        self.live(2)
        (self.phone / "IMG_1.xmp").write_text("<x/>")
        self.add()
        m, other = self.still(), self.trip.media.get(filename="IMG_2.JPG")
        clip = m.clip
        Vote.objects.create(person=self.owner, media=m, choice="reject")
        Vote.objects.create(person=self.owner, media=other, choice="album")
        self.assertEqual(len(m.companions), 1)
        home = {p: Path(p).read_bytes() for p in (m.path, *m.companions, clip.path)}
        sums = sorted(files.hash_file(p) for p in home)
        folders = [files.rejects_dir(self.trip, k) for k in (Media.PHOTO, Media.VIDEO)]
        bin_, at_home = self.root / "bin", clip.path

        def bin_it(command, *args, lines=()):
            for p in lines:
                to = bin_ / Path(p).name
                os.rename(p, to)
                yield {"trashed": p, "to": str(to)}

        def rejects():
            return sorted(p.name for folder in folders if folder.exists() for p in folder.iterdir())

        def closing(at):
            """Everything the move writes, with the app closed at the nth moment before or after one of those."""
            left = [at]

            def tick():
                # From then on nothing is written, also not by what tidies up after an error.
                left[0] -= 1
                if left[0] <= 0:
                    raise Closed

            def around(real):
                def step(*args, **k):
                    tick()
                    out = real(*args, **k)
                    tick()
                    return out
                return step
            return [mock.patch(what, around(real)) for what, real in (("media.files.give_name", files.give_name), ("media.models.Action.save", Action.save), ("media.models.Media.save", Media.save), ("pathlib.Path.unlink", Path.unlink))]

        def as_it_was(told):
            for x in (m, clip):
                x.refresh_from_db()
            self.assertEqual(({p: Path(p).read_bytes() == b for p, b in home.items() if Path(p).exists()}, rejects(), told), (dict.fromkeys(home, True), [], []))
            self.assertEqual(({m.path, *m.companions, clip.path}, m.state, clip.state), (set(home), Media.ACTIVE, Media.ACTIVE))

        def finished():
            self.trip.refresh_from_db()
            return finish.finish(self.trip, quiet)["problems"]

        def undone():
            self.trip.refresh_from_db()
            out = undo.undo_last(self.trip) or {}
            return [*out.get("problems", []), *out.get("kept_edited", []), *out.get("stuck", [])]
        for ending in ("finish", "undo", "trash"):
            at, closed = 0, True
            while closed:
                at += 1
                with self.subTest(ending=ending, at=at):
                    closed = False
                    bin_.mkdir(exist_ok=True)
                    if locks:
                        os.chflags(at_home, stat.UF_IMMUTABLE)
                    patches = closing(at)
                    try:
                        for p in patches:
                            p.start()
                        finished()
                    except Closed:
                        closed = True
                    finally:
                        for p in patches:
                            p.stop()
                        if locks:
                            os.chflags(home_of(at_home, folders[1]), 0)
                    worker.recover()
                    # Nothing is ever anywhere but in its place or in Rejects.
                    self.assertEqual(sorted(files.hash_file(p) for folder in {*folders, *(Path(p).parent for p in home)} if folder.exists() for p in folder.iterdir() if p.stem == "IMG_1"), sums)
                    if ending == "trash":
                        with mock.patch("media.helper.stream", bin_it):
                            out = trash.trash_rejects(self.trip)
                        for x in (m, clip):
                            x.refresh_from_db()
                        gone = {p.name: p for p in bin_.iterdir()}
                        self.assertEqual((out["problems"], len(gone), m.state == Media.TRASHED, clip.state == Media.TRASHED), ([], *((3, True, True) if out["trashed"] else (0, False, False))))
                        for p in home:
                            if gone:
                                gone[Path(p).name].rename(p)
                        for x, paths in (m, [str(p) for p in home][:2]), (clip, [str(p) for p in home][2:]):
                            if gone:
                                Media.objects.filter(id=x.id).update(path=paths[0], companions=paths[1:], state=Media.ACTIVE)
                    elif ending == "finish":
                        self.assertEqual((finished(), rejects()), ([], sorted(Path(p).name for p in home)))
                        for x in (m, clip):
                            x.refresh_from_db()
                            self.assertEqual((x.state, Path(x.path).parent.name, files.hash_file(x.path) == x.sha256), (Media.REJECTED, "Rejects", True))
                    as_it_was(undone())
            self.assertGreater(at, 15)

    def add(self, managed=True):
        self.bring_in(Source.FOLDER, self.phone, managed=managed, analyze=False)
        result = analysis.analyze(self.trip, quiet)
        self.sign_in()
        return result

    def shown(self):
        return self.client.get(f"/api/trips/{self.trip.id}/media").json()["media"]

    def still(self):
        return Media.objects.get(kind=Media.PHOTO, still=None, filename="IMG_1.JPG")

    def pick(self, seconds, person=None):
        return self.post(f"/api/media/{self.still().id}/frame", {"seconds": seconds})

    def shade(self, path, where=(.5, .5)):
        """How bright it looks. Clips have a video color profile, which every viewer converts."""
        with Image.open(path) as im:
            return files.to_srgb(im).convert("L").getpixel((int(im.width * where[0]), int(im.height * where[1])))

    def test_both_halves_are_one_photo_to_sort(self):
        self.live()
        self.assertEqual(self.add()["live"], 1)
        self.assertEqual([(m["file"], m["live"], m["frame"]) for m in self.shown()], [("IMG_1.JPG", True, None)])
        self.assertEqual(self.client.get("/api/trips").json()["trips"][0]["total"], 1)
        self.assertEqual(self.client.get(f"/api/trips/{self.trip.id}").json()["sources"][0]["count"], 1)
        # Both files are still known, so adding the folder again copies nothing.
        self.assertEqual(self.bring_in(Source.FOLDER, self.phone, analyze=False)["added"], 0)

    def test_only_apples_id_joins_them(self):
        """A camera can give a photo and an ordinary video the same name. Hiding that video could lose it."""
        self.live()
        self.ids.clear()
        self.assertEqual(self.add()["live"], 0)
        self.assertEqual({(m["file"], m["live"]) for m in self.shown()}, {("IMG_1.JPG", False), ("IMG_1.MOV", False)})

    def test_halves_that_arrive_apart_still_meet(self):
        self.live()
        (self.phone / "IMG_1.JPG").rename(self.root / "later.jpg")
        self.add()
        self.assertEqual([m["file"] for m in self.shown()], ["IMG_1.MOV"])
        (self.root / "later.jpg").rename(self.phone / "IMG_1.JPG")
        self.assertEqual(self.add()["live"], 1)
        self.assertEqual([m["file"] for m in self.shown()], ["IMG_1.JPG"])

    def test_a_clip_someone_chose_stays_its_own(self):
        self.live()
        (self.phone / "IMG_1.JPG").rename(self.root / "later.jpg")
        self.add()
        Vote.objects.create(person=self.owner, media=Media.objects.get(), choice=Vote.SHARE)
        (self.root / "later.jpg").rename(self.phone / "IMG_1.JPG")
        self.assertEqual(self.add()["live"], 0)
        self.assertEqual(len(self.shown()), 2)

    def test_a_clip_only_an_assistant_chose_still_joins_its_photo(self):
        self.live()
        still = self.phone / "IMG_1.JPG"
        later = still.rename(self.root / still.name)
        self.add()
        Vote.objects.create(person=Person.objects.create(name="Assistant", role=Person.ASSISTANT), media=Media.objects.get(), choice=Vote.ALBUM)
        later.rename(still)
        self.add()
        self.assertEqual(Media.objects.get(kind=Media.VIDEO).still, self.still())

    def test_the_picked_frame_is_the_one_shown_and_used(self):
        self.live()
        self.add()
        url = f"/api/media/{self.still().id}/frame"
        listed = self.client.get(url).json()
        self.assertEqual((len(listed["at"]), listed["size"], listed["main"], listed["frame"]), (30, [320, 240], [900, 600], None))
        home = settings.CACHE_DIR / str(self.still().id)
        # Every frame differs from the next, so a near miss would show.
        shades = [self.shade(home / f"moment-{i}.jpg") for i in range(30)]
        self.assertEqual(shades, sorted(set(shades)))
        picked = shades[11]
        self.assertEqual(self.client.get(f"/files/{self.still().id}/moment-11").status_code, 200)

        before = self.still()
        m = self.pick(listed["at"][11]).json()["media"][0]
        self.assertEqual((m["w"], m["h"], m["v"], m["frame"]), (320, 240, before.version + 1, listed["at"][11]))
        self.assertAlmostEqual(self.shade(home / "view.jpg"), picked, delta=2)
        self.assertAlmostEqual(self.shade(analysis.full_image(self.still())), picked, delta=2)

        with Image.open(io.BytesIO(b"".join(self.client.get(f"/files/{self.still().id}/download").streaming_content))) as im:
            self.assertEqual((im.size, im.getexif().get_ifd(34665)[36867]), ((320, 240), "2026:05:01 10:00:00"))
            self.assertAlmostEqual(files.to_srgb(im).convert("L").getpixel((160, 120)), picked, delta=2)

        self.vote(["share"])
        result = finish.finish(self.trip, quiet)
        self.assertEqual((result["album"], result["problems"]), (1, []))
        base = files.photo_dir(self.trip)
        self.assertAlmostEqual(self.shade(base / "Album/IMG_1.jpg"), picked, delta=2)
        self.assertAlmostEqual(self.shade(base / "Share/Feed/IMG_1.jpg"), picked, delta=2)
        with Image.open(base / "Album/IMG_1.jpg") as im:
            self.assertEqual((im.size, im.getexif().get_ifd(34665)[36867]), ((320, 240), "2026:05:01 10:00:00"))
        self.assertEqual(self.shown()[0]["made"], ["share", 1, listed["at"][11], "", 0])

        # Back to the photo itself, exactly as it was. Neither original ever changed.
        m = self.pick(None).json()["media"][0]
        self.assertEqual((m["w"], m["h"], m["frame"]), (900, 600, None))
        finish.finish(self.trip, quiet)
        self.assertEqual((base / "Album/IMG_1.jpg").read_bytes(), (self.phone / "IMG_1.JPG").read_bytes())
        for x in Media.objects.all():
            self.assertEqual(files.hash_file(x.path), x.sha256)

    def test_a_frame_stands_the_same_way_as_its_photo_and_turns_with_it(self):
        self.live(orientation=6, size=(240, 320))
        self.add()
        self.pick(1.05)
        listed = lambda: self.client.get(f"/api/media/{self.still().id}/frame").json()
        self.assertEqual((listed()["size"], listed()["main"]), ([240, 320], [600, 900]))
        view = settings.CACHE_DIR / str(self.still().id) / "view.jpg"
        with Image.open(view) as im:
            self.assertGreater(im.height, im.width)
        self.assertGreater(self.shade(view, (.1, .1)), 240)
        analysis.rotate([self.still()], 1)
        with Image.open(view) as im:
            self.assertGreater(im.width, im.height)
        self.assertGreater(self.shade(view, (.9, .1)), 240)
        # So do the ones to pick from, and the photo itself beside them.
        self.assertEqual((listed()["size"], listed()["main"]), ([320, 240], [900, 600]))
        self.assertGreater(self.shade(view.parent / "moment-3.jpg", (.9, .1)), 240)
        with Image.open(view.parent / "still.jpg") as im:
            self.assertGreater(im.width, im.height)

    def test_the_clip_goes_where_its_photo_goes(self):
        for n in (1, 2):
            self.live(n)
        self.add()
        clip = lambda: Media.objects.get(filename="IMG_1.MOV")
        Vote.objects.create(person=self.owner, media=self.still(), choice=Vote.REJECT)
        Vote.objects.create(person=self.owner, media=Media.objects.get(filename="IMG_2.JPG"), choice=Vote.ALBUM)
        self.assertEqual(finish.finish(self.trip, quiet)["rejected"], 1)
        self.assertEqual((clip().state, Path(clip().path).parent.name), (Media.REJECTED, "Rejects"))
        self.assertEqual([p.name for p in (files.photo_dir(self.trip) / "Album").iterdir()], ["IMG_2.jpg"])
        self.assertEqual(space.usage(self.trip)["rejected_count"], 1)

        # A change of mind keeps both halves out of the Trash.
        Vote.objects.filter(media=self.still()).update(choice=Vote.ALBUM)
        self.assertFalse(trash.rejects(self.trip).exists())
        undo.undo_last(self.trip)
        self.assertEqual((clip().state, files.hash_file(clip().path)), (Media.ACTIVE, clip().sha256))
        Vote.objects.filter(media=self.still()).update(choice=Vote.REJECT)
        finish.finish(self.trip, quiet)

        def bin_it(command, *args, lines=()):
            for p in lines:
                Path(p).unlink()
                yield {"trashed": p}
        with mock.patch("media.helper.stream", bin_it):
            self.assertEqual(trash.trash_rejects(self.trip)["trashed"], 1)
        self.assertEqual((clip().state, self.still().state), (Media.TRASHED, Media.TRASHED))

    def test_linked_live_photos_are_only_read(self):
        self.live()
        before = {p: (p.read_bytes(), p.stat().st_mtime) for p in self.phone.iterdir()}
        self.add(managed=False)
        self.assertEqual(self.pick(1.05).status_code, 200)
        self.vote(["reject"])
        write_jpeg(self.root / "other/a.jpg", 9)
        self.bring_in(Source.FOLDER, self.root / "other")
        Vote.objects.create(person=self.owner, media=Media.objects.get(filename="a.jpg"), choice=Vote.ALBUM)
        finish.finish(self.trip, quiet)
        self.assertEqual({p: (p.read_bytes(), p.stat().st_mtime) for p in self.phone.iterdir()}, before)

    def test_what_cannot_be_picked(self):
        self.live()
        write_jpeg(self.phone / "plain.jpg", 5)
        self.add()
        plain = Media.objects.get(filename="plain.jpg")
        self.assertEqual(self.client.get(f"/api/media/{plain.id}/frame").json()["error"], "This isn't a Live Photo")
        for bad in (-1, 99, "1", True):
            self.assertEqual(self.pick(bad).status_code, 400)
        # The clip's drive is gone. Nothing changes, and finishing says so before touching anything.
        self.pick(1.05)
        clip = Media.objects.get(filename="IMG_1.MOV")
        Path(clip.path).rename(self.root / "away")
        self.assertIn("aren't available", self.pick(2.05).json()["error"])
        self.assertEqual(self.still().frame, 1.05)
        self.vote(["album"])
        with self.assertRaisesMessage(UserError, "1 original isn't available") as e:
            finish.finish(self.trip, quiet)
        self.assertEqual([p["file"] for p in e.exception.problems], ["IMG_1.MOV"])
        # The frame decides what's made, so only the owner picks it.
        self.sign_in(self.friend)
        self.assertEqual(self.pick(None).status_code, 403)


class HalvesTest(SorterTest):
    """A Live Photo whose two halves came in different ways or at different times. Both go to the Trash or neither, whatever was chosen before and since."""

    def setUp(self):
        super().setUp()
        self.folder, self.bin = self.root.resolve() / "pictures", self.root / "bin"
        self.bin.mkdir()
        self.stops, self.unheard = set(), set()
        for what, value in (("media.system.on_own_disk", lambda p: True), ("media.linked.in_package", mock.Mock(return_value=False)), ("media.helper.build", lambda: None), ("media.helper.stream", self.trash)):
            p = mock.patch(what, value)
            p.start()
            self.addCleanup(p.stop)
        write_jpeg(self.folder / "other.jpg", 9)
        self.bring_in(Source.FOLDER, self.folder)
        Vote.objects.create(person=self.owner, media=self.trip.media.get(), choice="album")

    def trash(self, command, *args, lines=()):
        for p in lines:
            to = self.bin / Path(p).name
            os.rename(p, to)
            if Path(p).suffix in self.unheard:
                raise Closed
            yield {"trashed": p, "to": str(to)}
            if Path(p).suffix in self.stops:
                raise Closed

    def half(self, suffix, managed):
        """One half, as an import leaves it once it was looked at."""
        source = Source.objects.get_or_create(trip=self.trip, kind=Source.FOLDER, managed=managed, location=str(self.folder), defaults={"label": "pictures"})[0]
        kind = Media.VIDEO if suffix == ".MOV" else Media.PHOTO
        p = (files.originals_dir(self.trip, kind) if managed else self.folder) / f"IMG_1{suffix}"
        p.parent.mkdir(parents=True, exist_ok=True)
        if suffix == ".MOV":
            p.write_bytes(b"the clip")
        else:
            write_still(p, ID.format(1), 1)
        return Media.objects.create(trip=self.trip, source=source, kind=kind, managed=managed, filename=p.name, path=str(p), size=p.stat().st_size, sha256=files.hash_file(p), live_id=ID.format(1), analyzed=True)

    @contextmanager
    def afresh(self):
        """Leaves nothing of the photo behind."""
        try:
            with transaction.atomic():
                yield
                transaction.set_rollback(True)
        finally:
            for p in self.root.rglob("*IMG_1*"):
                p.unlink()
            shutil.rmtree(settings.DATA_DIR / "to-trash", ignore_errors=True)

    def choose(self, m, choice):
        choices.save(self.owner, {m.id: choices.read_change({"choice": choice})})

    def finish(self):
        self.trip.refresh_from_db()
        self.assertEqual(finish.finish(self.trip, quiet)["problems"], [])
        self.trip.refresh_from_db()

    def all_to_trash(self):
        """Every button there is."""
        trash.trash_rejects(self.trip)
        return trash.trash_linked(self.trip, trash.linked_places(self.trip)["token"])

    def together(self, *halves):
        for m in halves:
            m.refresh_from_db()
        self.assertEqual({m.state == Media.TRASHED for m in halves}, {halves[0].state == Media.TRASHED})
        self.assertEqual({not Path(m.path).exists() for m in halves}, {halves[0].state == Media.TRASHED})
        return halves[0].state == Media.TRASHED

    def test_the_owner_changed_their_mind_after_finishing(self):
        """Both are read where they are. The button only takes what was there at the last finish and wasn't kept then, and a clip has no choice of its own: so a
        clip alone could go, without any interruption, while its photo stayed."""
        for first in ("album", "share", "reject", ""):
            for order in ("both", "clip first", "photo first"):
                with self.subTest(first=first, order=order), self.afresh():
                    halves = {}

                    def come(suffix):
                        halves[suffix] = self.half(suffix, False)
                        analysis.pair_live(self.trip)
                        if suffix == ".JPG" and first:
                            self.choose(halves[suffix], first)
                    for suffix in {"both": (".JPG", ".MOV"), "clip first": (".MOV",), "photo first": (".JPG",)}[order]:
                        come(suffix)
                    self.finish()
                    for suffix in {".JPG", ".MOV"} - halves.keys():
                        come(suffix)
                    photo, clip = halves[".JPG"], halves[".MOV"]
                    self.choose(photo, "reject")
                    self.all_to_trash()
                    self.assertEqual(self.together(photo, clip), order == "both" and first in ("reject", ""))
                    self.finish()
                    self.all_to_trash()
                    self.assertTrue(self.together(photo, clip))

    def test_one_half_is_the_apps_and_the_other_is_read_where_it_is(self):
        """An import with copies was cut off between the two, and the next one only read the folder."""
        for photo_managed in (True, False):
            with self.subTest(photo_managed=photo_managed), self.afresh():
                photo, clip = self.half(".JPG", photo_managed), self.half(".MOV", not photo_managed)
                self.assertEqual(analysis.pair_live(self.trip), {clip.id: photo.id})
                self.choose(photo, "reject")
                self.finish()
                found = trash.linked_places(self.trip)
                self.all_to_trash()
                self.assertFalse(self.together(photo, clip), "Only one of them could go")
                self.assertEqual((found["count"], [s["count"] for s in found["stay"]]), (0, [1]))
                self.assertIn("Live Photo", found["stay"][0]["why"])
                # Also when it was on a list from before.
                m = photo if clip.managed else clip
                trash.trash_linked(self.trip, trash.sign_linked(self.trip, {m.id: trash.snapshot([m])}))
                self.assertFalse(self.together(photo, clip))
                self.choose(photo, "album")
                self.finish()
                self.assertFalse(self.together(photo, clip))

    def test_every_order_of_importing_choosing_and_finishing(self):
        """The clip first or the photo first, the first one with or without a choice of its own, and finished in between or not."""
        for first, choice, between, managed in itertools.product((".MOV", ".JPG"), (None, "reject", "album"), (True, False), (True, False)):
            with self.subTest(first=first, choice=choice, between=between, managed=managed), self.afresh():
                a = self.half(first, managed)
                analysis.pair_live(self.trip)
                self.choose(a, choice)
                if between:
                    self.finish()
                b = self.half(".JPG" if first == ".MOV" else ".MOV", managed)
                analysis.pair_live(self.trip)
                photo, clip = (a, b) if first == ".JPG" else (b, a)
                clip.refresh_from_db()
                for last in ("album", "reject"):
                    self.choose(photo, last)
                    self.finish()
                    self.all_to_trash()
                    clip.refresh_from_db()
                    if clip.still_id:
                        self.assertEqual(self.together(photo, clip), last == "reject")
                    else:
                        photo.refresh_from_db()
                        self.assertEqual((photo.state == Media.TRASHED, clip.state == Media.TRASHED), (last == "reject", clip.votes.filter(choice="reject").exists()))

    def test_a_no_that_someone_said_to_the_clip_just_before_it_was_joined(self):
        """It was still shown as a video of its own on their phone. From then on only its photo's choice counts, also when the app closes while they move."""
        for managed in (True, False):
            for unheard in (set(), {".JPG"}, {".MOV"}):
                with self.subTest(managed=managed, unheard=unheard), self.afresh():
                    photo, clip = self.half(".JPG", managed), self.half(".MOV", managed)
                    analysis.pair_live(self.trip)
                    self.choose(clip, "reject")
                    self.choose(photo, "reject")
                    self.finish()
                    self.unheard = unheard
                    if unheard:
                        with self.assertRaises(Closed):
                            self.all_to_trash()
                    self.unheard = set()
                    self.choose(photo, "album")
                    trash.recover(self.trip)
                    self.all_to_trash()
                    photo.refresh_from_db()
                    clip.refresh_from_db()
                    if unheard:
                        self.assertNotEqual(clip.state, Media.TRASHED)
                        said = [p["problem"] for p in tell.unseen(self.trip) if p["file"] == f"IMG_1{[*unheard][0]}"]
                        self.assertTrue(said and "Put it back" in said[-1] or Path(clip.path).exists() and Path(photo.path).exists(), said)

    def test_the_helper_goes_on_for_a_moment_after_the_app_closed(self):
        """It has the clip in its hands when the app is already open again and settles what was left. Then the photo came back and its clip still went."""
        photo, clip = self.half(".JPG", True), self.half(".MOV", True)
        analysis.pair_live(self.trip)
        self.choose(photo, "reject")
        self.finish()
        script = self.root / "helper"
        script.write_text(f"""#!{sys.executable} -IS
import json, os, sys, time
paths = [json.loads(line) for line in sys.stdin]
for n, p in enumerate(paths):
    time.sleep(n)
    to = os.path.join({str(self.bin)!r}, os.path.basename(p))
    os.rename(p, to)
    if n:
        open(to + ".done", "w").close()
    print(json.dumps({{"trashed": p, "to": to}}), flush=True)
""")
        script.chmod(0o755)

        class Outlives(subprocess.Popen):
            """Nobody is left who could stop it."""
            def kill(self):
                pass

            def wait(self, timeout=None):
                return 0
        with mock.patch("media.helper.stream", helper_stream), mock.patch("media.helper.BINARY", script), mock.patch("media.helper.subprocess.Popen", Outlives), \
                mock.patch("media.trash.is_other", side_effect=Closed), self.assertRaises(Closed):
            trash.trash_rejects(self.trip)
        self.choose(photo, "album")
        trash.recover(self.trip)
        until = time.monotonic() + 10
        while not list(self.bin.glob("*.done")) and time.monotonic() < until:
            time.sleep(.02)
        self.assertFalse(self.together(photo, clip))
