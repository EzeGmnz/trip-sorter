from pathlib import Path
from unittest import mock

from media import analysis, choices, deal, files, finish, space, trash, undo
from media.models import Decision, Group, Media, Person, Rescue, Trip, Vote

from .base import SorterTest, quiet
from .test_space import fake_trash


class SplitTest(SorterTest):
    def setUp(self):
        super().setUp()
        self.photos(4)
        self.bring_in()
        self.ids = list(self.trip.media.values_list("id", flat=True))
        deal.hands.clear()
        self.last = {}

    def split(self):
        choices.switch(self.trip, Trip.SPLIT)

    def send(self, person, i, choice, **more):
        self.sign_in(person)
        if not more.get("undo"):
            # Like the app, which names every choice and says which one an undo takes back.
            more.setdefault("tag", f"own-{person.id}-{len(self.last)}")
            self.last[person.id, i] = more["tag"]
            self.last[len(self.last), 0] = None
        return self.post(f"/api/media/{i}/vote", {"choice": choice, **more}).json()

    def swipe(self, person, i, choice, tag=None):
        """A choice made without knowing of any decision."""
        return self.send(person, i, choice, **({"tag": tag} if tag else {}))["split"]

    def change(self, person, i, choice, tag=None):
        """A choice made on purpose, over the decision there is."""
        return self.send(person, i, choice, seen=[Decision.objects.get(media=i).tag], **({"tag": tag} if tag else {}))["split"]

    def undo(self, person, i, back=None, choice=None):
        return self.send(person, i, choice, undo=True, tag=back, seen=[self.last.get((person.id, i), "never")])["split"]

    def decided(self):
        self.trip.refresh_from_db()
        return choices.decided(self.trip)

    def listed(self, person):
        self.sign_in(person)
        return {m["id"]: m for m in self.client.get(f"/api/trips/{self.trip.id}/media").json()["media"]}

    def changes(self, person, since, hold=None):
        self.sign_in(person)
        return self.client.get(f"/api/trips/{self.trip.id}/changes", {"since": since, **({} if hold is None else {"hold": ",".join(map(str, hold))})}).json()

    def put_in_rejects(self):
        finish.finish(self.trip, quiet)
        self.trip.refresh_from_db()

    def trash(self):
        with mock.patch("media.helper.stream", fake_trash):
            return trash.trash_rejects(self.trip)["trashed"]

    # Deciding

    def test_the_first_decision_stands_whoever_makes_it(self):
        a, b, *_ = self.ids
        self.split()
        self.assertEqual(self.swipe(self.friend, a, "reject", "t1"), {"decided": {"choice": "reject", "by": self.friend.id, "tag": "t1"}, "stuck": False, "kept": False})
        late = self.swipe(self.owner, a, "share")
        self.assertEqual((late["kept"], late["decided"]["choice"], late["decided"]["by"]), (True, "reject", self.friend.id))
        self.assertTrue(self.swipe(self.friend, a, "album")["kept"], "Not even their own, without meaning to")
        self.swipe(self.owner, b, "album")
        self.assertTrue(self.swipe(self.friend, b, "reject")["kept"])
        self.assertEqual(self.decided(), {a: "reject", b: "album"})

    def test_votes_sent_late_keep_what_was_decided(self):
        """The ones a phone kept while it was offline arrive together."""
        a, b, c, d = self.ids
        self.split()
        for i in (a, b):
            self.swipe(self.owner, i, "album")
        self.sign_in(self.friend)
        r = self.post("/api/votes", {"votes": [{"id": i, "choice": "reject", "tag": f"late-{i}"} for i in (a, b, c)] + [{"id": d, "choice": "maybe"}]}).json()
        self.assertEqual([r["split"][str(i)]["kept"] for i in self.ids], [True, True, False, False])
        self.assertEqual(self.decided(), {a: "album", b: "album", c: "reject"})
        # What they chose is still on record as their own vote.
        self.assertEqual(Vote.objects.filter(person=self.friend).count(), 4)

    def test_sending_a_choice_twice_changes_nothing(self):
        a = self.ids[0]
        self.split()
        self.swipe(self.friend, a, "reject", "t1")
        self.assertFalse(self.swipe(self.friend, a, "reject", "t1")["kept"])
        # The answer got lost, and the owner has changed it since.
        self.change(self.owner, a, "album", "t2")
        self.assertFalse(self.swipe(self.friend, a, "reject", "t1")["kept"])
        self.assertEqual((self.decided(), Decision.objects.get().tag), ({a: "album"}, "t2"))

    def test_changing_on_purpose_needs_the_decision_that_was_seen(self):
        a = self.ids[0]
        self.split()
        self.swipe(self.friend, a, "reject", "t1")
        self.assertFalse(self.change(self.owner, a, "album", "t2")["kept"])
        # The friend's phone still shows their own decision.
        self.assertTrue(self.send(self.friend, a, "share", seen=["t1"])["split"]["kept"])
        self.assertEqual(self.decided(), {a: "album"})

    def test_undo_takes_back_only_your_own_decision(self):
        a = self.ids[0]
        self.split()
        self.swipe(self.friend, a, "reject", "t1")
        self.assertTrue(self.undo(self.owner, a)["kept"])
        self.assertEqual(self.undo(self.friend, a), {"decided": None, "stuck": False, "kept": False})
        self.assertFalse(Decision.objects.exists() or Vote.objects.exists())

        self.swipe(self.friend, a, "reject", "t1")
        self.change(self.owner, a, "album", "t2")
        self.assertTrue(self.undo(self.friend, a)["kept"], "Somebody changed it since")
        self.assertEqual(self.decided(), {a: "album"})
        # Taking back the change brings back the decision from before it.
        self.undo(self.owner, a, "t1")
        self.assertEqual((self.decided(), Decision.objects.get().person), ({a: "reject"}, self.friend))
        self.undo(self.friend, a)
        self.assertEqual(self.decided(), {})

    def test_an_undo_that_overtook_the_choice_before_it(self):
        """Two choices and an undo made offline go out as one, so the first is only known from the undo."""
        a = self.ids[0]
        self.split()
        self.assertFalse(self.send(self.friend, a, "album", undo=True, tag="t1", seen=["t1", "t2"], **{"from": None})["split"]["kept"])
        self.assertEqual(Vote.objects.get().choice, "album")
        self.assertEqual((self.decided(), Decision.objects.get().tag), ({a: "album"}, "t1"))

    def test_an_undo_never_reaches_a_newer_choice(self):
        """The same person on two devices. The first one's undo was on its way when they chose again on the other."""
        for mode in (Trip.SPLIT, Trip.EVERYONE):
            choices.switch(self.trip, mode)
            for i, (before, undone) in zip(self.ids, (("album", "reject"), ("reject", "album"), (None, "reject"), ("album", "maybe"))):
                with self.subTest(mode=mode, before=before, undone=undone):
                    Vote.objects.all().delete()
                    Decision.objects.all().delete()
                    if before:
                        self.send(self.owner, i, before, tag="t0")
                    self.send(self.owner, i, undone, tag="t1", seen=["t0"])
                    self.send(self.owner, i, "share", tag="t2", seen=["t1", "t0"])
                    for _ in range(2):
                        self.send(self.owner, i, before, undo=True, tag="t0" if before and mode == Trip.SPLIT else None, seen=["t1"])
                        self.assertEqual((self.decided()[i], Vote.objects.get().choice), ("share", "share"))
                    # The undo of that one works, and so do the ones before it, one by one and when the answer got lost.
                    for _ in range(2):
                        self.send(self.owner, i, undone, undo=True, tag="t1" if undone != "maybe" and mode == Trip.SPLIT else None, seen=["t2"])
                        self.assertEqual(Vote.objects.get().choice, undone)
                    self.send(self.owner, i, before, undo=True, tag="t0" if before and mode == Trip.SPLIT else None, seen=["t1"])
                    self.assertEqual(list(Vote.objects.values_list("choice", flat=True)), [before] if before else [])
                    self.assertEqual(self.decided().get(i), before)

    def test_an_undo_of_choices_that_never_got_here(self):
        """They waited together, so only the undo arrives. It says what there was before them, and counts if that's still so."""
        a, b, *_ = self.ids
        for mode in (Trip.SPLIT, Trip.EVERYONE):
            choices.switch(self.trip, mode)
            for i, newer in ((a, False), (b, True)):
                with self.subTest(mode=mode, newer=newer):
                    self.send(self.owner, i, "share", tag=f"{mode}-0", seen=[d.tag for d in Decision.objects.filter(media=i)])
                    if newer:
                        self.send(self.owner, i, "reject", tag=f"{mode}-n", seen=[f"{mode}-0"])
                    self.send(self.owner, i, "album", undo=True, tag=f"{mode}-1" if mode == Trip.SPLIT else None, seen=[f"{mode}-0", f"{mode}-1", f"{mode}-2"], **{"from": "share"})
                    self.assertEqual((self.decided()[i], Vote.objects.get(media=i).choice), ("reject", "reject") if newer else ("album", "album"))

    def test_clearing_a_vote_can_be_undone(self):
        a = self.ids[0]
        for mode in (Trip.EVERYONE, Trip.SPLIT):
            choices.switch(self.trip, mode)
            Decision.objects.all().delete()
            self.send(self.owner, a, "album", tag="t1")
            self.send(self.owner, a, None, tag="t2", seen=["t1"])
            self.assertEqual(self.decided(), {})
            self.send(self.owner, a, "album", undo=True, tag="t1" if mode == Trip.SPLIT else None, seen=["t2"], **{"from": None})
            self.assertEqual((self.decided(), Vote.objects.get().choice), ({a: "album"}, "album"))

    def test_a_choice_that_arrives_again_after_a_newer_one(self):
        a = self.ids[0]
        self.split()
        self.swipe(self.owner, a, "reject", "t1")
        self.change(self.owner, a, "share", "t2")
        self.swipe(self.owner, a, "reject", "t1")
        self.assertEqual((self.decided(), Vote.objects.get().choice), ({a: "share"}, "share"))

    def test_a_vote_that_lost_can_still_be_taken_back(self):
        """Or the owner's No would go on counting as their agreement."""
        a = self.ids[0]
        self.split()
        self.swipe(self.friend, a, "reject")
        self.swipe(self.owner, a, "reject")
        self.undo(self.owner, a)
        self.assertFalse(Vote.objects.filter(person=self.owner).exists())

    def test_not_sure_passes_it_on_and_then_to_the_owner(self):
        a = self.ids[0]
        self.split()
        self.assertEqual(self.swipe(self.friend, a, "maybe"), {"decided": None, "stuck": False, "kept": False})
        self.assertFalse(self.listed(self.owner)[a]["stuck"])
        self.assertTrue(self.swipe(self.owner, a, "maybe")["stuck"])
        self.assertTrue(self.listed(self.friend)[a]["stuck"])
        self.assertEqual(self.decided(), {})
        self.assertFalse(self.swipe(self.owner, a, "album")["stuck"])
        self.assertEqual(self.decided(), {a: "album"})

    def test_not_sure_never_undoes_a_decision_unless_its_meant_to(self):
        a = self.ids[0]
        self.split()
        self.swipe(self.owner, a, "album", "t1")
        self.assertTrue(self.swipe(self.friend, a, "maybe")["kept"])
        self.assertEqual(self.decided(), {a: "album"})
        self.change(self.friend, a, "maybe")
        self.assertEqual(self.decided(), {})
        self.undo(self.friend, a, "t1")
        self.assertEqual(self.decided(), {a: "album"})

    def test_someone_alone_isnt_waiting_for_anyone(self):
        self.friend.delete()
        self.split()
        self.assertTrue(self.swipe(self.owner, self.ids[0], "maybe")["stuck"])

    def test_what_makes_no_sense_is_refused(self):
        self.sign_in()
        for bad in ({"choice": "nope"}, {}, {"choice": "album", "seen": "x"}, {"choice": "album", "seen": [1]}, {"choice": "album", "tag": "a b"}, {"choice": "album", "tag": "x" * 50}):
            self.assertEqual(self.post(f"/api/media/{self.ids[0]}/vote", bad).status_code, 400, bad)
        self.assertFalse(Vote.objects.exists())

    # Sets of similar shots

    def group(self):
        g = Group.objects.create(trip=self.trip)
        self.trip.media.update(group=g)
        return f"/api/trips/{self.trip.id}/groups/{g.id}"

    def test_settling_a_set_leaves_what_others_decided(self):
        a, b, c, d = self.ids
        self.split()
        url = self.group()
        self.swipe(self.friend, a, "reject")
        self.swipe(self.owner, b, "share", "mine")
        r = self.post(url, {"keep": [a, b]}).json()
        self.assertEqual(r["kept"], [a])
        self.assertEqual(self.decided(), {a: "reject", b: "share", c: "reject", d: "reject"})
        self.assertFalse(Vote.objects.filter(person=self.owner, media=a).exists())

        # The friend rescues one, so undoing the set leaves that one alone.
        self.change(self.friend, c, "album")
        self.sign_in()
        self.post(url, {"undo": r["undo"]})
        self.assertEqual(self.decided(), {a: "reject", b: "share", c: "album"})

    def test_a_set_is_settled_whole_or_not_at_all(self):
        self.split()
        url = self.group()
        self.sign_in()
        with mock.patch("media.choices.write_votes", side_effect=ValueError):
            self.assertEqual(self.post(url, {"keep": self.ids[:1]}).status_code, 400)
        self.assertEqual(self.decided(), {})

    # Switching

    def test_switching_starts_from_the_owners_votes(self):
        a, b, c, d = self.ids
        self.vote(["album", "maybe", None, None])
        self.vote(["reject", "share", "reject", "maybe"], self.friend)
        # Another trip keeps its own way of reviewing, and has no decisions because of this.
        other = Media.objects.create(trip=Trip.objects.create(name="PORTO"), source=self.trip.sources.first(), kind="photo", filename="x.jpg", path="x.jpg", sha256="x", size=1)
        Vote.objects.create(person=self.friend, media=other, choice="reject")
        before = list(Vote.objects.order_by("id").values_list("person", "media", "choice"))
        self.sign_in()
        url = f"/api/trips/{self.trip.id}/mode"
        self.assertEqual(self.client.get(url).json(), {"mine": 1, "theirs": 1, "unsure": 1})
        self.assertEqual(self.post(url, {"mode": "split"}).json(), {"mode": "split"})
        self.assertEqual(self.decided(), {a: "album", c: "reject"})
        self.assertFalse(Decision.objects.filter(media=other).exists())
        self.assertEqual(self.post(url, {"mode": "everyone"}).json(), {"mode": "everyone"})
        self.assertEqual(self.decided(), {a: "album", b: "maybe"})
        self.assertEqual(list(Vote.objects.order_by("id").values_list("person", "media", "choice")), before)
        self.assertEqual(self.post(url, {"mode": "x"}).status_code, 400)
        self.sign_in(self.friend)
        self.assertEqual((self.client.get(url).status_code, self.post(url, {"mode": "split"}).status_code), (403, 403))

    def test_switching_back_and_forth_loses_no_vote(self):
        a, b, c, _ = self.ids
        self.split()
        self.swipe(self.friend, a, "share")
        self.swipe(self.owner, b, "reject")
        self.change(self.friend, b, "album")
        self.swipe(self.owner, c, "maybe")
        votes = set(Vote.objects.values_list("person", "media", "choice"))
        choices.switch(self.trip, Trip.EVERYONE)
        self.assertEqual(self.decided(), {b: "reject", c: "maybe"})
        self.split()
        self.assertEqual(set(Vote.objects.values_list("person", "media", "choice")), votes)
        # The one that was rescued is still safe.
        self.assertEqual(self.decided(), {a: "share", b: "album"})

    # What people see

    def test_votes_stay_hidden_in_both_ways_of_reviewing(self):
        a, b, *_ = self.ids
        self.vote(["share", "reject"])
        start = self.trip.revision
        for since in (start, 0):
            answer = self.changes(self.friend, since)
            self.assertEqual({str(m["votes"]) for m in answer.get("media", [])} - {"{}"}, set())
        self.assertNotIn("decided", self.listed(self.friend)[a])
        self.split()
        seen = self.listed(self.friend)
        # Decisions are shared, because that's why the photo left their deck. The vote behind one isn't.
        self.assertEqual((seen[a]["decided"]["choice"], seen[a]["votes"]), ("share", {}))
        self.swipe(self.owner, self.ids[2], "maybe")
        self.assertEqual((self.listed(self.friend)[self.ids[2]]["votes"], self.listed(self.friend)[self.ids[2]]["decided"]), ({}, None))
        self.assertEqual(self.send(self.friend, b, "album")["votes"], {str(self.owner.id): "reject", str(self.friend.id): "album"})
        self.assertEqual(self.undo(self.friend, b)["decided"]["choice"], "reject")
        self.assertEqual(self.listed(self.friend)[b]["votes"], {})

    # Changes

    def test_only_what_changed_is_sent(self):
        a, b, *_ = self.ids
        self.split()
        self.trip.refresh_from_db()
        now = self.trip.revision
        self.assertEqual(self.changes(self.friend, now), {"revision": now})
        self.assertTrue(self.changes(self.friend, now - 1)["full"], "The mode changed since")
        self.swipe(self.owner, a, "album")
        r = self.changes(self.friend, now)
        self.assertEqual([(m["id"], m["decided"]["choice"]) for m in r["media"]], [(a, "album")])
        self.assertGreater(r["revision"], now)
        self.assertEqual(self.changes(self.friend, r["revision"]), {"revision": r["revision"]})
        analysis.rotate([Media.objects.get(id=b)], 1)
        self.assertEqual([(m["id"], m["o"]) for m in self.changes(self.friend, r["revision"])["media"]], [(b, 6)])
        self.assertTrue(self.changes(self.friend, 10**6)["full"])

    def test_photos_that_left_the_list_are_named(self):
        a = self.ids[0]
        self.trip.refresh_from_db()
        now = self.trip.revision
        Media.objects.filter(id=a).update(state=Media.TRASHED)
        choices.touch(self.trip.id, [a])
        self.assertEqual((self.changes(self.owner, now)["media"], self.changes(self.owner, now)["gone"]), ([], [a]))

    def test_each_person_is_dealt_different_photos(self):
        a, b, c, d = self.ids
        g = Group.objects.create(trip=self.trip)
        Media.objects.filter(id__in=[b, c]).update(group=g)
        self.split()
        now = Trip.objects.get().revision
        with mock.patch("media.deal.time.monotonic", return_value=100):
            self.assertEqual(self.changes(self.owner, now, [a, b])["others"], [])
            # The whole set goes with the one that's held.
            self.assertEqual(self.changes(self.friend, now, [])["others"], [a, b, c])
            self.assertEqual(self.changes(self.friend, now, [c, d])["others"], [a, b, c])
            self.assertEqual(self.changes(self.owner, now, [a])["others"], [d])
        # Someone who left lets go of theirs.
        with mock.patch("media.deal.time.monotonic", return_value=100 + deal.AWAY + 1):
            self.assertEqual(self.changes(self.friend, now, [c, d])["others"], [])

    # Folders and the Trash

    def test_the_folders_follow_the_decisions(self):
        a, b, c, d = self.ids
        self.split()
        self.swipe(self.friend, a, "album")
        self.swipe(self.owner, b, "share")
        self.swipe(self.friend, c, "reject")
        self.swipe(self.owner, d, "maybe")
        result = finish.finish(self.trip, quiet)
        self.assertEqual((result["album"], result["share"], result["rejected"]), (2, 1, 1))
        self.assertEqual([m["made"][0] for m in self.listed(self.owner).values()], ["album", "share", "reject", ""])
        self.assertEqual(undo.undo_last(self.trip), {"kept_edited": []})
        self.assertFalse(Media.objects.exclude(state=Media.ACTIVE).exists())
        # The same trip in the other mode has no choice by the owner except these.
        choices.switch(self.trip, Trip.EVERYONE)
        self.assertEqual(finish.finish(self.trip, quiet)["album"], 1)

    def test_an_interrupted_finish_can_be_undone(self):
        a, b, c, d = self.ids
        self.split()
        self.swipe(self.friend, a, "album")
        for i in (b, c, d):
            self.swipe(self.friend, i, "reject")
        real, n = files.give_name, []

        def dies(x, y):
            if "Rejects" in str(y):
                n.append(y)
                if len(n) == 2:
                    raise KeyboardInterrupt
            real(x, y)
        with mock.patch("media.files.give_name", dies), self.assertRaises(KeyboardInterrupt):
            finish.finish(self.trip, quiet)
        undo.undo_last(self.trip)
        self.assertEqual(len(list(files.originals_dir(self.trip, "photo").iterdir())), 4)
        self.assertTrue(all(Path(m.path).exists() for m in Media.objects.all()))
        self.assertEqual(self.decided(), {a: "album", b: "reject", c: "reject", d: "reject"})

    def test_what_only_the_other_person_rejected_never_goes_to_the_trash(self):
        a, b, c, _ = self.ids
        self.split()
        self.swipe(self.owner, a, "album")
        self.swipe(self.friend, b, "reject", "t1")
        self.swipe(self.owner, c, "reject")
        self.put_in_rejects()
        used = space.usage(self.trip)
        self.assertEqual((used["rejected_count"], used["rejected_unconfirmed"]), (1, 1))
        self.assertEqual(self.trash(), 1)
        self.assertEqual(Media.objects.get(id=b).state, Media.REJECTED)
        # The owner looks at it and says no too.
        self.change(self.owner, b, "reject")
        self.assertEqual(Decision.objects.get(media=b).person, self.friend)
        self.assertEqual((space.usage(self.trip)["rejected_count"], space.usage(self.trip)["rejected_unconfirmed"]), (1, 0))
        self.assertEqual(self.trash(), 1)

    def test_what_someone_opened_again_never_goes_to_the_trash(self):
        """The owner said no, and someone else isn't sure since. Nobody decided against it now, so the owner's old No isn't enough."""
        a, b, *_ = self.ids
        self.split()
        self.swipe(self.owner, a, "album")
        self.swipe(self.owner, b, "reject")
        self.put_in_rejects()
        self.change(self.friend, b, "maybe")
        self.assertEqual((self.decided(), Vote.objects.get(media=b, person=self.owner).choice), ({a: "album"}, "reject"))
        self.assertEqual((trash.rejects(self.trip).count(), self.trash()), (0, 0))

    def test_what_someone_rescued_never_goes_to_the_trash(self):
        a, b, *_ = self.ids
        self.split()
        self.swipe(self.owner, a, "album")
        self.swipe(self.owner, b, "reject")
        self.put_in_rejects()
        self.assertEqual(trash.rejects(self.trip).count(), 1)
        self.change(self.friend, b, "album")
        self.assertEqual((trash.rejects(self.trip).count(), self.trash()), (0, 0))
        # Not after going back to the owner's own votes either, though the owner once said no.
        choices.switch(self.trip, Trip.EVERYONE)
        self.assertEqual(self.decided()[b], "reject")
        self.assertEqual((self.trash(), space.usage(self.trip)["rejected_unconfirmed"]), (0, 1))
        # Undoing a change of mind isn't a second look.
        self.send(self.owner, b, "album")
        self.send(self.owner, b, "reject", undo=True, seen=[self.last[self.owner.id, b]])
        self.assertEqual(self.trash(), 0)
        # Nor is it up to anyone but the two of them.
        self.send(Person.objects.create(name="Third"), b, "reject")
        self.assertEqual(self.trash(), 0)
        self.send(self.owner, b, "reject")
        self.assertEqual(self.trash(), 1)

    def test_a_rescue_lasts_until_someone_says_no_again(self):
        """Not being sure, taking it back, a third person's No and changing how the trip is reviewed don't end it."""
        a, b, *_ = self.ids
        third = Person.objects.create(name="Third")

        def unsure():
            self.change(self.friend, b, "maybe")

        def undone():
            self.undo(self.friend, b, Decision.objects.get(media=b).earlier[-1][2], None)

        def third_says_no():
            self.change(third, b, "reject")

        def late_no():
            self.assertTrue(self.swipe(self.owner, b, "reject")["kept"])
        self.split()
        self.swipe(self.owner, a, "album")
        for then in (unsure, undone, third_says_no, late_no):
            for mode in (Trip.SPLIT, Trip.EVERYONE):
                with self.subTest(then=then.__name__, mode=mode):
                    choices.switch(self.trip, Trip.SPLIT)
                    Decision.objects.filter(media=b).delete()
                    self.swipe(self.owner, b, "reject")
                    self.put_in_rejects()
                    self.assertEqual(trash.rejects(self.trip).count(), 1)
                    self.change(self.friend, b, "album")
                    then()
                    choices.switch(self.trip, mode)
                    self.assertEqual((trash.rejects(self.trip).count(), self.trash()), (0, 0))
                    self.assertTrue(self.listed(self.owner)[b]["rescued"])
                    self.assertFalse(self.listed(self.friend)[b]["rescued"])
                    # The owner looks at it again.
                    known = Decision.objects.filter(media=b).first()
                    self.send(self.owner, b, "reject", seen=[known.tag] if known else [])
                    self.assertFalse(self.listed(self.owner)[b]["rescued"])
                    self.assertEqual(trash.rejects(self.trip).count(), 1)

    def test_whoever_rescued_it_can_say_no_too(self):
        a, b, *_ = self.ids
        self.split()
        self.swipe(self.owner, a, "album")
        self.swipe(self.owner, b, "reject")
        self.change(self.friend, b, "share")
        self.change(self.friend, b, "maybe")
        self.put_in_rejects()
        self.assertEqual(self.trash(), 0)
        self.swipe(self.friend, b, "reject")
        self.put_in_rejects()
        self.assertEqual(self.trash(), 1)

    def test_rescues_from_before_are_found_when_updating(self):
        from importlib import import_module

        from django.apps import apps
        me, them, at = self.owner.id, self.friend.id, "2026-05-01T10:00:00"
        for media, steps in zip(self.ids, ([[me, "reject"], [them, "album"], [them, ""]], [[them, "album"], [me, "reject"]], [[me, "reject"], [them, "share"]], [[me, "album"], [them, "reject"]])):
            steps = [[*s, f"t{n}", at] for n, s in enumerate(steps)]
            Decision.objects.create(media_id=media, person_id=steps[-1][0], choice=steps[-1][1], tag=steps[-1][2], decided_at=at, earlier=steps[:-1])
        import_module("media.migrations.0011_rescues_and_vote_tags").remember(apps, None)
        self.assertEqual(sorted(Rescue.objects.values_list("media", "person")), [(self.ids[0], them), (self.ids[2], them)])

    def test_one_that_is_rescued_while_the_trash_fills_stays(self):
        a, b, c, d = self.ids
        self.split()
        self.swipe(self.owner, a, "album")
        for i in (b, c, d):
            self.swipe(self.owner, i, "reject")
        self.put_in_rejects()

        real = trash.trash_one

        def rescued_meanwhile(trip, m, *more):
            # Not the last one, or no other reject is left that could be mistaken for it.
            last = Decision.objects.get(media=c)
            choices.save(self.friend, {c: choices.read_change({"choice": "album", "seen": [last.tag]})})
            return real(trip, m, *more)
        with mock.patch("media.trash.trash_one", rescued_meanwhile), mock.patch("media.helper.stream", fake_trash):
            result = trash.trash_rejects(self.trip)
        self.assertEqual((result["trashed"], [p["problem"] for p in result["problems"]]), (2, ["It was chosen again meanwhile, so it stays"]))
        self.assertEqual([Media.objects.get(id=i).state for i in (b, c, d)], [Media.TRASHED, Media.REJECTED, Media.TRASHED])

    def test_a_clip_follows_its_photo_here_too(self):
        a, b, c, _ = self.ids
        Media.objects.filter(id=c).update(still=b, kind=Media.VIDEO)
        self.split()
        self.swipe(self.owner, a, "album")
        self.swipe(self.friend, b, "reject")
        self.put_in_rejects()
        self.assertEqual(Media.objects.get(id=c).state, Media.REJECTED)
        self.assertFalse(trash.rejects(self.trip).exists())
        self.change(self.owner, b, "reject")
        self.assertEqual(set(trash.rejects(self.trip).values_list("id", flat=True)), {b, c})

    def test_everyone_reviewing_everything_stays_the_usual_way(self):
        self.assertEqual(Trip.objects.create(name="New").mode, Trip.EVERYONE)
        self.vote(["reject"], self.friend)
        self.assertEqual(self.decided(), {})
        self.assertEqual(Person.objects.count(), 2)
