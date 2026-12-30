"""Nearly every other test has one trip, so none would notice if something reached into another one. Here there are two, and only one of them is touched."""
from pathlib import Path
from unittest import mock

from django.apps import apps

from media import archive, arrange, choices, files, finish, space, trash, undo
from media.models import Device, Media, PairCode, Trip, Upload, Vote

from .base import SorterTest, quiet, write_nef
from .test_space import fake_trash


class TwoTripsTest(SorterTest):
    def make(self, name, first, picks):
        """A finished trip where the friend decided the last photo and somebody rescued the one before it."""
        self.trip = Trip.objects.create(name=name, mode=Trip.SPLIT)
        folder = self.root / name
        for i, _ in enumerate(picks):
            write_nef(folder / f"DSC_{i:04}.NEF", first + i)
        self.bring_in(location=folder)
        ids = list(self.trip.media.order_by("filename").values_list("id", flat=True))
        for i, choice in zip(ids, picks):
            self.choose(self.owner, i, choice)
        finish.finish(self.trip, quiet)
        self.choose(self.friend, ids[-2], "album")
        self.choose(self.friend, ids[-3], "maybe")
        arrange.crop(self.trip, ids[picks.index("share")], "story", {"x": .3, "y": .3, "z": 2, "o": 1})
        for m in self.trip.media.all():
            Upload.objects.create(trip=self.trip, name=f"{name}-{m.id}.jpg", sha256="x", google_id=f"{name}-{m.id}")
        self.trip.refresh_from_db()
        return self.trip

    def choose(self, person, i, choice):
        known = Media.objects.filter(id=i, decision__isnull=False).values_list("decision__tag", flat=True)
        choices.save(person, {i: choices.read_change({"choice": choice, "seen": list(known)})})

    def about(self, trip):
        """Everything the app says about a trip."""
        used = space.usage(trip)
        for k in ("free", "disk", "previews"):
            used.pop(k)
        used["linked_rejects"].pop("token")
        return {"decided": choices.decided(trip), "rejects": sorted(trash.rejects(trip).values_list("id", flat=True)), "left": [choices.left(p, trip) for p in (self.owner, self.friend)],
                "shown": choices.shown(self.owner, trip.media.all()), "start": choices.split_plan(trip), "space": used, "share": arrange.plan(trip).says(), "moved": arrange.changed(trip), "archive": archive.overview(trip)["sizes"]}

    def all_of(self, trip):
        """Every row and every file that isn't the first trip's."""
        rows = {(model.__name__, row["id"]): row for model in apps.get_app_config("media").get_models() if model not in (Device, PairCode)
                for row in model.objects.values() if (row["id"] if model is Trip else row.get("trip_id") or Media.objects.filter(id=row.get("media_id")).values_list("trip", flat=True).first()) == trip.id}
        return rows, {str(p): (files.hash_file(p), p.stat().st_mtime_ns) for p in sorted(files.photo_dir(trip).rglob("*")) if p.is_file()}

    def test_nothing_done_in_one_trip_reaches_the_other(self):
        madrid = self.make("MADRID", 0, ("album", "share", "reject", "reject", "reject", "reject"))
        alone = self.about(madrid)
        porto = self.make("PORTO", 20, ("share", "album", "reject", "reject", "reject", "reject", "reject"))
        self.assertEqual(self.about(madrid), alone, "The other trip counts in this one")
        before, asked = self.all_of(porto), []

        def bin_it(command, *args, lines=()):
            asked.extend(lines)
            return fake_trash(command, *args, lines=lines)

        def rejects():
            with mock.patch("media.helper.stream", bin_it):
                # Not the one that was rescued.
                self.assertEqual(trash.trash_rejects(madrid)["trashed"], 3)
        steps = {"back to the owner's votes": lambda: choices.switch(madrid, Trip.EVERYONE), "and to a split deck": lambda: choices.switch(madrid, Trip.SPLIT), "undo": lambda: undo.undo_last(madrid),
                 "finish": lambda: finish.finish(madrid, quiet), "the Trash": rejects, "every vote": lambda: choices.save(self.friend, {i: choices.read_change({"choice": "album"}) for i in alone["shown"]})}
        for name, step in steps.items():
            with self.subTest(name):
                madrid.refresh_from_db()
                step()
                self.assertEqual(self.all_of(porto), before)
        self.assertEqual({Path(p).is_relative_to(files.photo_dir(madrid)) for p in asked}, {True})
        self.assertEqual(Vote.objects.filter(media__trip=porto).count(), 9)
