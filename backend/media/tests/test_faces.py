"""Faces here are made-up numbers and boxes. No real face is ever part of a test."""
import io
import logging
from unittest import mock

import cv2
import numpy as np
from django.core.management import call_command
from django.db import connection
from django.test import TestCase
from PIL import Image

from media import analysis, faces, files
from media.models import Face, Job, Look, Lookalike, Media, Trip

from .base import SorterTest, quiet


def face(person, seed=0, alike=.8, at=0, quality=.6):
    """A face of a pretend person. Two of the same one are `alike`, and of different ones not at all."""
    vector = np.zeros(128)
    vector[person] = np.sqrt(alike)
    vector[20 + (person * 37 + seed) % 100] = np.sqrt(1 - alike)
    return [.1 + .3 * at, .2, .1, .15], vector, quality


class FacesTest(SorterTest):
    def setUp(self):
        super().setUp()
        self.photos(6)
        self.bring_in()
        self.ids = list(self.trip.media.values_list("id", flat=True))
        self.shown = {}
        self.sign_in()
        self.url = f"/api/trips/{self.trip.id}/who"
        p = mock.patch("media.faces.Finder", lambda: self)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch("media.helper.build")
        p.start()
        self.addCleanup(p.stop)

    def look(self, photos):
        for m in photos:
            yield m, self.shown.get(m.id, [])

    def show(self, *people):
        """Who is in each photo, in order."""
        self.shown = {i: [face(p, seed=i, at=k) for k, p in enumerate(who)] for i, who in zip(self.ids, people)}

    def find(self):
        Trip.objects.update(find_faces=True)
        return faces.find(self.trip, quiet)

    def groups(self):
        """The photos of each person."""
        return sorted(sorted(set(w.faces.values_list("media_id", flat=True))) for w in Lookalike.objects.all())

    def who(self, i):
        return Lookalike.objects.get(id=Face.objects.filter(media=i).exclude(who=None).first().who_id)

    def correct(self, action, **data):
        r = self.post(self.url, {"action": action, **data})
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_the_same_person_is_grouped_and_strangers_are_left_alone(self):
        a, b, c, d, e, f = self.ids
        self.show([1], [1, 2], [2, 1], [2], [3], [3])
        self.assertEqual(self.find(), {"looked": 6})
        # The third person is only in two photos, which is too few to be sure they matter.
        self.assertEqual(self.groups(), [[a, b, c], [b, c, d]])
        self.assertEqual(faces.find(self.trip, quiet), {"looked": 0})

    def test_a_face_between_two_people_belongs_to_neither(self):
        self.show([1], [1], [1], [2], [2], [2])
        self.find()
        between = np.zeros(128)
        between[1] = between[2] = np.sqrt(.5)
        self.photos(7)
        self.bring_in()
        new = self.trip.media.order_by("-taken_at").first().id
        self.shown[new] = [([.1, .1, .1, .1], between, .6)]
        self.find()
        self.assertIsNone(Face.objects.get(media=new).who)

    def test_two_faces_in_one_photo_are_never_one_person(self):
        self.show([1, 1], [1], [1], [1])
        self.find()
        self.assertEqual(len(set(Face.objects.filter(media=self.ids[0]).values_list("who", flat=True)) - {None}), 1)

    def test_two_new_faces_in_one_photo_are_never_given_to_one_person(self):
        self.show([1], [1], [1])
        self.find()
        self.photos(7)
        self.bring_in()
        new = self.trip.media.order_by("-taken_at").first().id
        # Both clearly look like the same person, so only the surer one can be.
        sure, less = np.mean([face(1, seed=i)[1] for i in self.ids[:3]], axis=0), face(1, 60)[1]
        self.shown[new] = [([.1, .1, .1, .1], less, .6), ([.5, .1, .1, .1], sure / np.linalg.norm(sure), .6)]
        self.find()
        self.assertEqual([f.box[0] for f in Face.objects.filter(media=new).exclude(who=None)], [.5])

    def test_a_face_that_shows_badly_has_to_be_more_alike(self):
        def shown(quality):
            return {i: [face(1, seed=i, alike=.55, quality=quality)] for i in self.ids}
        self.shown = shown(.1)
        self.find()
        self.assertEqual(self.groups(), [])
        self.shown = shown(.5)
        Look.objects.all().delete()
        self.find()
        self.assertEqual(self.groups(), [self.ids])

    def test_a_few_faces_have_to_be_more_alike_than_many(self):
        """Among hundreds of strangers with sunglasses or a helmet, three look somewhat alike by chance."""
        self.shown = {i: [face(1, seed=i, alike=.58)] for i in self.ids[:3]}
        self.find()
        self.assertEqual(self.groups(), [])
        # More photos of them make it less likely to be chance.
        self.shown = {i: [face(1, seed=i, alike=.58)] for i in self.ids}
        Look.objects.all().delete()
        self.find()
        self.assertEqual(self.groups(), [self.ids])
        # And three that are clearly alike are enough.
        Lookalike.objects.all().delete()
        self.shown = {i: [face(1, seed=i, alike=.68)] for i in self.ids[:3]}
        Look.objects.all().delete()
        self.find()
        self.assertEqual(self.groups(), [self.ids[:3]])

    def test_nobody_waits_while_faces_are_compared(self):
        """With thousands of faces that takes seconds, and a vote can't be saved during a transaction. A correction made meanwhile counts."""
        a, b, c, d, e, f = self.ids
        self.show([1], [1], [1], [2], [2], [2])
        within, compare, compared = len(connection.savepoint_ids), faces.cluster, []

        def slowly(*args):
            self.assertEqual(len(connection.savepoint_ids), within)
            if not compared:
                # The owner says that one isn't worth finding, right then.
                Face.objects.filter(media=a).update(ignored=True)
            compared.append(args)
            return compare(*args)
        with mock.patch("media.faces.cluster", slowly):
            self.find()
        # It was worked out again with that, so the other two of that person aren't enough, and look like someone who isn't wanted.
        self.assertEqual((len(compared), self.groups()), (2, [[d, e, f]]))
        self.assertEqual(Face.objects.filter(ignored=True).count(), 3)

    def test_many_faces_are_grouped_as_if_each_pair_was_looked_at(self):
        """`cluster` only remembers the best match of each. This is the slow way, which looks at all of them each time."""
        rng = np.random.default_rng(4)
        people = rng.normal(size=(6, 128))

        def slow(looks, photos, wary):
            groups = [[i] for i in range(len(looks))]
            total = looks @ looks.T - np.maximum(wary[:, None], wary)
            while True:
                pairs = [(total[np.ix_(p, q)].mean(), p, q) for n, p in enumerate(groups) for q in groups[n + 1:] if not {photos[i] for i in p} & {photos[i] for i in q}]
                alike, p, q = max(pairs, key=lambda x: x[0], default=(0, None, None))
                if alike < faces.SAME:
                    return sorted(map(sorted, groups))
                groups = [g for g in groups if g is not p and g is not q] + [p + q]
        for _ in range(8):
            looks = np.array([people[rng.integers(6)] + rng.normal(size=128) * .8 for _ in range(30)], np.float32)
            looks /= np.linalg.norm(looks, axis=1, keepdims=True)
            photos, wary = rng.integers(0, 20, 30).tolist(), np.where(rng.random(30) < .2, .1, 0.)
            self.assertEqual(sorted(map(sorted, faces.cluster(looks, photos, wary))), slow(looks, photos, wary))

    def test_a_group_that_may_be_someone_else_too_is_only_pointed_out(self):
        a, b, c, d, e, f = self.ids
        apart = np.zeros(128)
        apart[1], apart[2] = .72, np.sqrt(1 - .72 ** 2)

        def turned(i):
            vector = apart * np.sqrt(.9)
            vector[60 + i] = np.sqrt(.1)
            return [[.1, .2, .1, .15], vector, .6]
        self.shown = {i: [face(1, seed=n, alike=.9)] for n, i in enumerate((a, b, c))} | {i: [turned(n)] for n, i in enumerate((d, e, f))}
        # Alike as a whole, but no face alone is alike enough.
        with mock.patch("media.faces.SAME", .7), mock.patch("media.faces.JOIN", .8):
            self.find()
        self.assertEqual(self.groups(), [[a, b, c], [d, e, f]])
        self.correct("name", who=self.who(a).id, name="Ana")
        answer = {p["name"]: p["maybe"] for p in self.client.get(self.url).json()["people"]}
        self.assertEqual(answer, {"Ana": None, "": self.who(a).id})
        self.assertEqual({tuple(m["who"]) for m in self.listed()[3:]}, {()})
        # Two people in one photo are two people.
        moved = Face.objects.get(media=d)
        Face.objects.create(media_id=a, box=[.6, .2, .1, .1], vector=moved.vector, who=moved.who)
        self.assertEqual([p["maybe"] for p in self.client.get(self.url).json()["people"]], [None, None])

    def test_a_better_method_starts_over_but_keeps_every_correction(self):
        a, b, c, d, e, f = self.ids
        self.show([1, 2, 4], [1, 2, 4], [1, 2, 4], [3], [3], [3])
        with mock.patch("media.faces.METHOD", "0"):
            self.find()
        groups = {k: [Face.objects.get(media=i, box__0=face(0, at=k)[0][0]) for i in (a, b, c)] for k in range(3)}
        self.correct("name", who=groups[0][0].who_id, name="Ana")
        wrong = groups[1][2]
        self.correct("remove", faces=[wrong.id])
        ana, corrected, untouched, thirds = groups[0][0].who_id, wrong.who_id, groups[2][0].who_id, self.who(d).id
        # The better method sees that the last two weren't one person each.
        self.shown |= {i: [*self.shown[i][:2], face(5 + n, at=2)] for n, i in enumerate((a, b, c))}
        # Stopped halfway, it goes on where it was.
        order = iter([False, True])
        self.assertIsNone(faces.find(self.trip, quiet, lambda: next(order)))
        self.assertEqual(self.find(), {"looked": 4})
        self.assertEqual(sorted(Lookalike.objects.get(id=ana).faces.values_list("media", flat=True)), [a, b, c])
        self.assertEqual(sorted(Lookalike.objects.get(id=corrected).faces.values_list("media", flat=True)), [a, b])
        self.assertIsNone(Face.objects.get(id=wrong.id).who)
        self.assertFalse(Lookalike.objects.filter(id__in=[untouched, thirds]).exists())
        self.assertEqual(self.groups(), [[a, b], [a, b, c], [d, e, f]])
        # Nothing changes once it's done.
        before = set(Lookalike.objects.values_list("id", flat=True))
        self.find()
        self.assertEqual(set(Lookalike.objects.values_list("id", flat=True)), before)

    def test_corrections_survive_later_imports(self):
        a, b, c, d, e, f = self.ids
        self.show([1], [1], [1], [2], [2], [2])
        self.find()
        self.correct("name", who=self.who(a).id, name=" Ana ")
        self.correct("name", who=self.who(d).id, name="Ben")
        ana, ben = Lookalike.objects.get(name="Ana"), Lookalike.objects.get(name="Ben")
        wrong = Face.objects.get(media=c)
        self.correct("remove", faces=[wrong.id])
        moved = Face.objects.get(media=f)
        self.correct("move", faces=[moved.id], into=ana.id)

        self.photos(8)
        self.bring_in()
        g, h = list(self.trip.media.values_list("id", flat=True))[6:]
        self.shown |= {g: [face(1, 9)], h: [face(2, 9)]}
        self.find()
        self.assertEqual(self.groups(), sorted([[a, b, f, g], [d, e, h]]))
        self.assertIsNone(Face.objects.get(media=c).who)
        self.assertEqual({w.name for w in Lookalike.objects.all()}, {"Ana", "Ben"})
        self.assertEqual(Face.objects.get(media=g).who, ana)
        self.assertEqual(Face.objects.get(media=h).who, ben)

    def test_merging_splitting_and_giving_two_the_same_name(self):
        a, b, c, d, e, f = self.ids
        self.show([1], [1], [1], [2], [2], [2])
        self.find()
        self.correct("name", who=self.who(a).id, name="Ana")
        self.correct("merge", who=self.who(d).id, into=self.who(a).id)
        self.assertEqual(self.groups(), [self.ids])
        self.assertEqual(self.who(d).name, "Ana")
        self.correct("split", faces=list(Face.objects.filter(media__in=[d, e, f]).values_list("id", flat=True)))
        self.assertEqual((self.groups(), self.who(d).name), ([[a, b, c], [d, e, f]], ""))
        self.correct("name", who=self.who(d).id, name="ana")
        self.assertEqual(self.groups(), [self.ids])
        for bad in ({"action": "name", "who": self.who(a).id, "name": " "}, {"action": "merge", "who": self.who(a).id, "into": self.who(a).id}, {"action": "merge", "who": 999, "into": self.who(a).id}, {"action": "x"}, {"action": "split", "faces": "x"}):
            self.assertEqual(self.post(self.url, bad).status_code, 400, bad)

    def test_someone_the_owner_doesnt_want_stays_away(self):
        self.show([1], [1], [1], [2], [2], [2])
        self.find()
        self.correct("ignore", who=self.who(self.ids[0]).id)
        self.photos(9)
        self.bring_in()
        for i in list(self.trip.media.values_list("id", flat=True))[6:]:
            self.shown[i] = [face(1, i)]
        self.find()
        self.assertEqual(self.groups(), [self.ids[3:]])

    def test_turning_a_photo_looks_again_and_keeps_who_was_there(self):
        self.show([1], [1], [1])
        self.find()
        a = self.ids[0]
        self.correct("name", who=self.who(a).id, name="Ana")
        before = Face.objects.get(media=a)
        analysis.rotate([Media.objects.get(id=a)], 1)
        self.assertEqual([m.id for m in faces.waiting(self.trip)], [a])
        # The same face, where it is once the photo is turned.
        self.shown[a] = [(analysis.turn_box(analysis.unturn_box(before.box, 1), 6), face(1, 50)[1], .6)]
        self.find()
        after = Face.objects.get(media=a)
        self.assertEqual((after.id, after.who_id), (before.id, before.who_id))
        np.testing.assert_allclose(after.box, before.box, atol=1e-9)

        # It's gone from a look that misses it, unless the owner said who it is.
        self.shown[a] = []
        analysis.rotate([Media.objects.get(id=a)], 1)
        self.find()
        self.assertFalse(Face.objects.filter(media=a).exists())

    def test_people_are_only_filters_and_choose_nothing(self):
        self.show([1], [1], [1])
        self.find()
        self.assertEqual({tuple(m["who"]) for m in self.listed()}, {()})
        ana = self.who(self.ids[0]).id
        before = Trip.objects.get().revision
        self.correct("name", who=ana, name="Ana")
        self.assertEqual([m["who"] for m in self.listed()], [[ana]] * 3 + [[]] * 3)
        changed = self.client.get(f"/api/trips/{self.trip.id}/changes?since={before}").json()["media"]
        self.assertEqual([m["id"] for m in changed], self.ids[:3])
        self.assertFalse(self.trip.media.exclude(votes=None).exists() or self.trip.media.exclude(state="active").exists())
        self.sign_in(self.friend)
        self.assertEqual(self.client.get(f"/api/trips/{self.trip.id}").json()["who"], [{"id": ana, "name": "Ana"}])
        for r in (self.client.get(self.url), self.client.get(f"{self.url}/{ana}"), self.client.get(f"/api/faces/{Face.objects.first().id}"), self.post(self.url, {"action": "find"}), self.post("/api/faces", method="delete")):
            self.assertEqual(r.status_code, 403)

    def listed(self):
        return self.client.get(f"/api/trips/{self.trip.id}/media").json()["media"]

    def test_face_data_never_leaves_the_mac_or_reaches_a_log(self):
        self.show([1], [1], [1])
        with self.assertLogs(level=logging.DEBUG) as logged:
            logging.getLogger("test").debug("start")
            self.find()
            answers = [self.client.get(self.url), self.client.get(f"{self.url}/{self.who(self.ids[0]).id}"), self.client.get(f"/api/trips/{self.trip.id}/media")]
        self.assertEqual(len(logged.output), 1)
        self.assertEqual(set(answers[0].json()["people"][0]), {"id", "name", "media", "faces", "maybe"})
        self.assertEqual(set(answers[1].json()["faces"][0]), {"id", "media"})
        for r in answers:
            self.assertNotIn("vector", r.content.decode())
        r = self.client.get(f"/api/faces/{Face.objects.first().id}")
        self.assertEqual(r["Cache-Control"], "no-store")
        with Image.open(io.BytesIO(r.content)) as im:
            self.assertEqual((im.size, dict(im.getexif())), ((224, 224), {}))

    def test_all_of_it_can_be_deleted(self):
        self.show([1], [1], [1])
        self.find()
        self.correct("name", who=self.who(self.ids[0]).id, name="Ana")
        Job.objects.create(trip=self.trip, kind=Job.FACES)
        self.assertEqual(self.post("/api/faces", method="delete").status_code, 200)
        self.assertFalse(Face.objects.exists() or Look.objects.exists() or Lookalike.objects.exists() or Job.objects.exists())
        self.assertFalse(self.client.get(self.url).json()["on"])
        self.assertEqual({tuple(m["who"]) for m in self.listed()}, {()})
        # One that was being looked at just then doesn't come back.
        faces.keep(Media.objects.first(), [face(1)])
        faces.suggest(self.trip)
        faces.later(self.trip)
        self.assertFalse(Face.objects.exists() or Job.objects.exists())

    def test_it_runs_after_everything_else_and_steps_aside(self):
        self.show([1], [1], [1])
        self.assertEqual(self.post(self.url, {"action": "find"}).json()["job"]["state"], "queued")
        self.post(self.url, {"action": "find"})
        self.assertEqual(Job.objects.count(), 1)
        order = []

        def analyze(trip, progress):
            order.append("analyze")
            return {}
        real = self.look

        def look(photos):
            for each in real(photos):
                order.append("look")
                if order.count("look") == 2:
                    Job.objects.create(trip=self.trip, kind="analyze")
                # Finishing or undoing a trip never waits for it.
                with files.exclusive() as free:
                    self.assertTrue(free)
                yield each
        Job.objects.create(trip=self.trip, kind="analyze")
        with mock.patch("media.analysis.analyze", analyze), mock.patch.object(self, "look", look):
            call_command("worker", once=True)
        self.assertEqual(order, ["analyze", "look", "look", "analyze"] + ["look"] * 4)
        self.assertEqual(set(Job.objects.values_list("state", flat=True)), {"done"})
        self.assertEqual(self.groups(), [self.ids[:3]])
        # Finishing isn't held up either.
        Job.objects.create(trip=self.trip, kind=Job.FACES)
        self.assertEqual(self.post(f"/api/trips/{self.trip.id}/finish").status_code, 200)

    def test_it_stays_off_until_the_owner_asks(self):
        with mock.patch("media.analysis.analyze", lambda *a: {}):
            Job.objects.create(trip=self.trip, kind="analyze")
            call_command("worker", once=True)
        self.assertFalse(Job.objects.filter(kind=Job.FACES).exists())

    def test_a_model_that_isnt_the_expected_file_is_never_used(self):
        class Answer(io.BytesIO):
            pass
        with mock.patch("media.faces.urllib.request.urlopen", lambda *a, **k: Answer(b"something else")), self.assertRaisesMessage(faces.UserError, "didn't download correctly"):
            faces.model("yunet")
        self.assertFalse([p for p in (self.root / "data/models").iterdir()])
        with mock.patch("media.faces.urllib.request.urlopen", side_effect=OSError), self.assertRaisesMessage(faces.UserError, "couldn't be downloaded"):
            faces.model("sface")


class FinderTest(TestCase):
    """Which faces count. The models are replaced, because no real face is ever part of a test."""

    def setUp(self):
        self.finder = faces.Finder.__new__(faces.Finder)
        self.faces, self.path = [], io.BytesIO()
        Image.new("RGB", (2048, 1366), "gray").save(self.path, "JPEG")
        for name, fake in (("search", lambda *a: [np.array(b) for b in self.searched]), ("closer", self.closer), ("describe", lambda *a: np.ones(128))):
            p = mock.patch.object(self.finder, name, fake)
            p.start()
            self.addCleanup(p.stop)
        self.searched, self.sure = [], .95

    def closer(self, picture, box, turn):
        return [float(v) for v in box], np.array([0.] * 14 + [self.sure]), np.eye(2, 3)

    def found(self, *seen):
        return [[round(b[0] * 2048), quality] for b, _, quality in self.finder.faces(self.path, [[x / 2048, y / 1366, w / 2048, h / 1366, 0, q] for x, y, w, h, q in seen])]

    def test_a_small_face_counts_when_both_find_it(self):
        self.assertEqual(self.found((100, 100, 30, 30, .5)), [[100, .5]])
        self.assertEqual(self.found((100, 100, 15, 15, .5)), [])
        self.sure = .6
        self.assertEqual(self.found((100, 100, 30, 30, .5)), [])

    def test_one_that_vision_misses_has_to_be_large_and_sure(self):
        self.searched = [[100, 100, 30, 30], [500, 100, 80, 80]]
        self.assertEqual(self.found(), [[500, 0]])
        self.sure = .85
        self.assertEqual(self.found(), [])

    def test_a_face_found_several_times_is_one_face(self):
        self.searched = [[102, 100, 80, 80]]
        self.assertEqual(self.found((100, 100, 80, 80, .3), (98, 100, 84, 84, .7), (400, 100, 80, 80, .2)), [[98, .7], [400, .2]])


class TurnedTest(TestCase):
    def test_a_turned_face_keeps_its_place(self):
        """A square is cut upright around a face lying on its side, and what's found in it goes back to where it was."""
        finder = faces.Finder.__new__(faces.Finder)
        picture = np.zeros((900, 1200, 3), np.uint8)
        # Wider than tall, as a face on its side is.
        box = (600, 300, 120, 80)
        seen = []

        def detect(cut):
            seen.append(cut.shape)
            s = faces.CLOSE * faces.FILL / 120
            w, h = 80 * s, 120 * s
            face = np.zeros(15)
            face[:4] = (faces.CLOSE - w) / 2, (faces.CLOSE - h) / 2, w, h
            face[4:8], face[14] = (100, 120, 150, 120), .9
            return [face]
        with mock.patch.object(finder, "detect", detect):
            place, face, cut = finder.closer(picture, box, 90)
        np.testing.assert_allclose(place, box, atol=.01)
        self.assertEqual(set(seen), {(faces.CLOSE, faces.CLOSE, 3)})
        # The top of the head is on the left or right of the photo, not above.
        top = cv2.invertAffineTransform(cut) @ (faces.CLOSE / 2, 0, 1)
        self.assertAlmostEqual(top[1], 340, delta=.01)

    def test_a_neighbor_isnt_taken_for_the_face_in_the_middle(self):
        finder = faces.Finder.__new__(faces.Finder)
        near = np.zeros(15)
        near[:4], near[14] = (180, 60, 70, 90), .99
        with mock.patch.object(finder, "detect", lambda cut: [near]):
            self.assertIsNone(finder.closer(np.zeros((400, 400, 3), np.uint8), (100, 100, 80, 80), 0))
