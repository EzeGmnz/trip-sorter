import random
from unittest import mock

from django.test import TestCase

from media import parts
from media.models import Media, Trip

from . import made_up
from .base import quiet

# Not the ones the method was tuned on, which were 0 to 19.
SEEDS = range(100, 105)
# The least each made-up trip may score, as shares of the photos and of the activities. The rest have to be nearly perfect.
LEAST = {"no_gps_slowly": (.9, .7), "hike": (.9, .75), "anything": (.85, .6)}


class ActivitiesTest(TestCase):
    def scores(self, case):
        out = []
        for seed in SEEDS:
            plan = made_up.make(case, seed)
            trip, truth = made_up.store(plan)
            with mock.patch("media.parts.helper.stream", side_effect=made_up.apple(plan)):
                parts.find(trip, quiet)
            out.append(made_up.score(truth, dict(Media.objects.filter(trip=trip).values_list("id", "part_id"))))
        return {k: sum(s[k] for s in out) / len(out) for k in out[0]}

    def test_made_up_trips_with_known_activities(self):
        for case in made_up.CASES:
            with self.subTest(case.__name__):
                got, (photos, found) = self.scores(case), LEAST.get(case.__name__, (.95, .9))
                print(f"\n{case.__name__:38} photos {got['photos']:4.0%}  activities {got['activities']:4.0%}  too many {got['extra']:.1f}", end="")
                self.assertGreaterEqual(got["photos"], photos)
                self.assertGreaterEqual(got["activities"], found)
                self.assertLessEqual(got["extra"], 1 if case.__name__ not in LEAST else 3)

    def test_the_score_knows_good_from_bad(self):
        truth = {1: "a", 2: "a", 3: "b", 4: "b", 5: None}
        self.assertEqual(made_up.score(truth, {1: 7, 2: 7, 3: 8, 4: 8}), {"photos": 1, "activities": 1, "extra": 0})
        self.assertEqual(made_up.score(truth, dict.fromkeys(truth, 7)), {"photos": .4, "activities": 0, "extra": 0})
        self.assertEqual(made_up.score(truth, {1: 1, 2: 2, 3: 3, 4: 4, 5: 5}), {"photos": .4, "activities": 0, "extra": 3})
        self.assertEqual(made_up.score(truth, {}), {"photos": .2, "activities": 0, "extra": 0})

    def test_the_order_of_import_changes_nothing(self):
        """Bringing the camera in after the phone gives the same groups as both at once."""
        plan = made_up.make(made_up.camera_without_gps, 100)
        random.Random(1).shuffle(plan.shots)
        trip, truth = made_up.store(plan)
        late = Media.objects.filter(trip=trip, camera="camera")
        with mock.patch("media.parts.helper.stream", side_effect=made_up.apple(plan)):
            late.update(analyzed=False)
            parts.find(trip, quiet)
            late.update(analyzed=True)
            parts.find(Trip.objects.get(id=trip.id), quiet)
        self.assertGreaterEqual(made_up.score(truth, dict(Media.objects.filter(trip=trip).values_list("id", "part_id")))["photos"], .95)
