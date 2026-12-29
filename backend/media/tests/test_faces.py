"""Faces here are made-up numbers and boxes. No real face is ever part of a test."""
import io
import logging
from unittest import mock

import numpy as np
from django.core.management import call_command
from PIL import Image

from media import analysis, faces, files
from media.models import Face, Job, Look, Lookalike, Media, Trip

from .base import SorterTest, quiet


def face(person, seed=0, alike=.8, at=0):
    """A face of a pretend person. Two of the same one are `alike`, and of different ones not at all."""
    vector = np.zeros(128)
    vector[person] = np.sqrt(alike)
    vector[20 + (person * 37 + seed) % 100] = np.sqrt(1 - alike)
    return [.1 + .3 * at, .2, .1, .15], vector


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

    def look(self, path):
        return self.shown.get(int(path.parent.name), [])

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
        self.shown[new] = [([.1, .1, .1, .1], between)]
        self.find()
        self.assertIsNone(Face.objects.get(media=new).who)

    def test_two_faces_in_one_photo_are_never_one_person(self):
        self.show([1, 1], [1], [1], [1])
        self.find()
        self.assertEqual(len(set(Face.objects.filter(media=self.ids[0]).values_list("who", flat=True)) - {None}), 1)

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
        self.shown[a] = [(analysis.turn_box(analysis.unturn_box(before.box, 1), 6), face(1, 50)[1])]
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
        self.assertEqual(set(answers[0].json()["people"][0]), {"id", "name", "media", "faces"})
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

        def look(path):
            order.append("look")
            if order.count("look") == 2:
                Job.objects.create(trip=self.trip, kind="analyze")
            # Finishing or undoing a trip never waits for it.
            with files.exclusive() as free:
                self.assertTrue(free)
            return real(path)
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
