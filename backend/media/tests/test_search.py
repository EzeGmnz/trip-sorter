"""Searching by what photos show. The model is stood in for here, because it's large. The top of `search.py` says how well the real one does."""
import hashlib
import io
import struct
from unittest import mock

import numpy as np
from django.core.management import call_command
from PIL import Image

from media import analysis, search
from media.auth import UserError
from media.models import Gist, Job, Trip

from .base import SorterTest, quiet, without_early_previews

RED, BLUE, OTHER = np.eye(search.NUMBERS, dtype=np.float32)[:3]


class FakeEye:
    see = search.Eye.see

    def look(self, im):
        r, _, b = np.asarray(im.resize((1, 1))).reshape(3)
        return RED if r > 200 else BLUE if b > 200 else OTHER


class SearchTest(SorterTest):
    def setUp(self):
        super().setUp()
        self.photos(4)
        self.bring_in()
        self.ids = list(self.trip.media.order_by("taken_at").values_list("id", flat=True))
        for i, color in zip(self.ids, ("red", "blue", "red", "gray")):
            Image.new("RGB", (60, 40), color).save(analysis.folder(i) / "view.jpg", quality=95)
        for what, how in (("Eye", FakeEye), ("fetch", lambda *a: True), ("ready", lambda: True), ("read", lambda words=None: {"red door": RED, "azul": BLUE, "giraffe": np.eye(search.NUMBERS)[9]}.get(words))):
            p = mock.patch.object(search, what, how)
            p.start()
            self.addCleanup(p.stop)
        self.sign_in()
        self.url = f"/api/trips/{self.trip.id}/search"

    def learn(self, busy=lambda: False):
        Trip.objects.update(find_things=True)
        return search.learn(self.trip, quiet, busy)

    def look_for(self, words):
        return self.post(self.url, {"words": words}).json()

    def test_nothing_is_looked_at_before_the_owner_asks(self):
        search.later(self.trip)
        self.assertFalse(Job.objects.exists())
        self.assertEqual(self.look_for("red door"), {"on": False, "ids": [], "likely": 0, "left": 0})
        self.assertGreater(self.post(self.url, {"action": "on"}).json()["left"], 0)
        self.assertEqual([j.kind for j in Job.objects.all()], [Job.THINGS])

    def test_the_best_come_first_and_only_the_order_is_told(self):
        self.learn()
        found = self.look_for("red door")
        self.assertEqual((set(found["ids"][:2]), found["likely"], len(found["ids"])), ({self.ids[0], self.ids[2]}, 2, 4))
        self.assertEqual(found.keys(), {"on", "ids", "likely", "left"})
        self.assertEqual(self.look_for("azul")["ids"][0], self.ids[1])
        self.assertEqual(self.look_for("giraffe")["likely"], 0)

    def test_a_turned_photo_is_looked_at_again(self):
        self.learn()
        self.assertEqual(search.waiting(self.trip), [])
        analysis.rotate([self.trip.media.get(id=self.ids[0])], 1)
        self.assertEqual(search.waiting(self.trip), [self.ids[0]])
        self.look_for("azul")
        self.assertTrue(self.trip.jobs.filter(kind=Job.THINGS, state=Job.QUEUED).exists())

    def test_it_steps_aside_and_goes_on_later(self):
        without_early_previews(self)
        self.assertIsNone(self.learn(busy=lambda: True))
        self.assertEqual(Gist.objects.count(), 1)
        quiet_one = Job.objects.create(trip=self.trip, kind=Job.THINGS)
        other = Job.objects.create(trip=self.trip, kind="analyze")
        call_command("worker", once=True)
        self.assertEqual([Job.objects.get(id=j.id).state for j in (quiet_one, other)], [Job.DONE, Job.DONE])
        self.assertEqual(Gist.objects.count(), 4)

    def test_choices_never_change_and_a_voter_or_assistant_gets_nothing(self):
        self.vote(["album", None, "reject"])
        before = list(self.trip.media.values_list("id", "state", "votes__choice"))
        self.learn()
        self.look_for("red door")
        self.assertEqual(list(self.trip.media.values_list("id", "state", "votes__choice")), before)
        listed = self.client.get(f"/api/trips/{self.trip.id}/media").content
        self.assertNotIn(b"gist", listed)
        self.sign_in(self.friend)
        self.assertEqual(self.post(self.url, {"words": "red door"}).status_code, 403)

    def test_words_are_never_logged(self):
        self.learn()
        with mock.patch.object(search, "read", side_effect=ValueError("no")), self.assertLogs("media") as logs:
            self.assertEqual(self.post(self.url, {"words": "a secret"}).status_code, 400)
        self.assertNotIn("a secret", "".join(logs.output))

    def test_turning_it_off_deletes_everything_it_learned(self):
        self.learn()
        model = search.place("words")
        model.parent.mkdir(parents=True, exist_ok=True)
        model.write_bytes(b"model")
        self.assertFalse(self.post(self.url, {"action": "off"}).json()["on"])
        self.assertFalse(Gist.objects.exists() or model.exists())
        # One that was looking right then has nowhere to put it.
        m = self.trip.media.first()
        self.assertFalse(search.keep(m, RED[None]))


class Answer(io.BytesIO):
    status = 206


class FetchTest(SorterTest):
    def setUp(self):
        super().setUp()
        self.data = bytes(range(256)) * 40
        p = mock.patch.dict(search.FILES, {"pictures": ("a.onnx", len(self.data), hashlib.sha256(self.data).hexdigest())}, clear=True)
        p.start()
        self.addCleanup(p.stop)
        self.asked = []

    def fetch(self, data, busy=lambda: False):
        def opened(request, timeout):
            self.asked.append(request.headers["Range"])
            return Answer(data[int(request.headers["Range"][6:-1]):])
        with mock.patch("urllib.request.urlopen", opened), mock.patch.object(search, "CHUNK", 4096):
            return search.fetch(quiet, busy)

    def test_it_goes_on_where_it_was(self):
        self.assertFalse(self.fetch(self.data, busy=lambda: True))
        self.assertFalse(search.place("pictures").exists())
        self.assertTrue(self.fetch(self.data))
        self.assertEqual(search.place("pictures").read_bytes(), self.data)
        self.assertEqual(self.asked, ["bytes=0-", "bytes=4096-"])
        self.assertTrue(self.fetch(b""))
        self.assertEqual(len(self.asked), 2)

    def test_a_file_that_isnt_the_expected_one_is_never_used(self):
        with self.assertRaises(UserError):
            self.fetch(self.data[:-1] + b"!")
        self.assertEqual(list(search.place("pictures").parent.iterdir()), [])


class ReaderTest(SorterTest):
    def test_words_are_split_like_the_model_learned_them(self):
        def field(n, kind, body):
            return bytes([n << 3 | kind]) + (bytes([len(body)]) if kind == 2 else b"") + body
        pieces = [("<pad>", 0, 3), ("<eos>", 0, 3), ("d", -9, 1), ("o", -9, 1), ("g", -9, 1), ("do", -2, 1), ("og", -1, 1), ("▁", -9, 1), ("▁d", -3, 1), ("<0xC3>", 0, 6), ("<0xB1>", 0, 6)]
        place = search.place("pieces")
        place.parent.mkdir(parents=True)
        place.write_bytes(b"".join(field(1, 2, field(1, 2, t.encode()) + field(2, 5, struct.pack("<f", score)) + field(3, 0, bytes([kind]))) for t, score, kind in pieces))
        with mock.patch("cv2.dnn.readNetFromONNX"):
            reader = search.Reader()
        # "og" goes together before "do", and a letter it doesn't know becomes its bytes.
        self.assertEqual(reader.split("dog dñ"), [2, 6, 8, 9, 10])
