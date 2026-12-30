"""The sums that bring a photo closer to a reference: what they may change, and what never."""
import cv2
import numpy as np
from django.test import SimpleTestCase
from PIL import Image

from media import cube, match


def scene(light=1., warm=0., color=1., seed=1, size=(600, 400)):
    """A sky, a gray wall, a face and some plants, with soft edges, brighter or warmer than usual."""
    w, h = size
    a = np.zeros((h, w, 3), np.float32)
    a[:h // 3] = np.linspace((.35, .55, .85), (.7, .8, .92), h // 3)[:, None]
    a[h // 3:] = (.5, .5, .5)
    a[h // 3:, :w // 4] = np.linspace((.08,) * 3, (.9,) * 3, h - h // 3)[:, None]
    a[2 * h // 3:, w // 2:] = (.25, .45, .15)
    cv2.circle(a, (w // 2, h // 2), h // 7, (.78, .56, .44), -1)
    a = cv2.GaussianBlur(a, (0, 0), 1.5)
    lab = match.lab_of(a)
    lab[..., 0] = np.clip(lab[..., 0] * light, 0, 1)
    lab[..., 1:] = lab[..., 1:] * color + np.float32((warm * .2, warm)) * (lab[..., :1] * (1 - lab[..., :1]) * 4)
    return match.as_picture(match.rgb_of(lab))


FACE = [[.42, .4, .16, .22]]
WANTED = {"warm": scene(1, .035), "cold": scene(.95, -.035, .7), "dark": scene(.7), "light": scene(1.2, .01, .6), "gray": scene(1, 0, 0)}


def values(im):
    return np.asarray(im, np.float32) / 255


def put_on(im, wanted, strength=1., glow=0., grain=0., faces=()):
    photo = match.feel(im, faces)
    return match.finished(values(im), photo, match.change(photo, match.feel(wanted)), strength, glow, grain, "a")


def lab_mean(v, box=(0, 0, 1, 1)):
    h, w = v.shape[:2]
    return match.lab_of(v[int(box[1] * h):int(box[3] * h), int(box[0] * w):int(box[2] * w)].copy()).reshape(-1, 3).mean(0)


class ChangeTest(SimpleTestCase):
    def test_a_picture_matched_to_itself_stays_as_it_is(self):
        for im in (scene(), *WANTED.values()):
            self.assertLess(np.abs(put_on(im, im) - values(im)).mean() * 255, 1.5)

    def test_photos_get_closer_to_the_reference_and_to_each_other(self):
        photos = [scene(l, w, c) for l, w, c in ((.8, -.03, 1.2), (1.1, .03, 1), (1, 0, .6), (.9, .02, 1.3))]

        def apart(means):
            return np.linalg.norm(np.array(means) - np.mean(means, 0), axis=1).mean()
        for name, wanted in WANTED.items():
            goal = lab_mean(values(wanted))
            before, after = [lab_mean(values(p)) for p in photos], [lab_mean(put_on(p, wanted)) for p in photos]
            with self.subTest(name):
                self.assertLess(np.linalg.norm(np.array(after) - goal, axis=1).mean(), .8 * np.linalg.norm(np.array(before) - goal, axis=1).mean())
                self.assertLess(apart(after), .85 * apart(before))

    def test_light_never_swaps_places_and_nothing_gets_steps(self):
        ramp = Image.fromarray(np.repeat(np.linspace(0, 255, 1200)[None, :, None], 200, 0).repeat(3, 2).astype(np.uint8))
        for name, wanted in WANTED.items():
            for im in (ramp, scene(.5), scene(1.3)):
                how = match.change(match.feel(im), match.feel(wanted))
                with self.subTest(name):
                    steps = np.diff(how.tone)
                    self.assertGreaterEqual(steps.min(), 0)
                    self.assertLess(steps.max() * match.STEPS, 2.2)
                    # From each level that a photo can have to the next one.
                    v = match.changed(np.arange(256, dtype=np.uint8)[None, :, None].repeat(3, 2), how)
                    self.assertLess(np.abs(np.diff(v[0], axis=0)).max() * 255, 2.4)

    def test_black_stays_dark_and_white_stays_light(self):
        ends = np.float32([[[0, 0, 0], [1, 1, 1]]])
        for name, wanted in WANTED.items():
            v = match.changed(ends, match.change(match.feel(scene()), match.feel(wanted)))[0]
            with self.subTest(name):
                self.assertLess(v[0].max(), .22)
                self.assertGreater(v[1].min(), .82)

    def test_skin_stays_skin(self):
        for name, wanted in WANTED.items():
            if name == "gray":
                continue
            for tone in ((.95, .78, .68), (.78, .56, .44), (.55, .37, .27), (.32, .21, .15)):
                a = values(scene()).copy()
                cv2.circle(a, (300, 200), 60, tone, -1)
                im = match.as_picture(a)
                before, after = (lab_mean(v, (.46, .44, .54, .56)) for v in (values(im), put_on(im, wanted, faces=FACE)))
                hue = [np.degrees(np.arctan2(c[2], c[1])) for c in (before, after)]
                with self.subTest(f"{name} {tone}"):
                    self.assertLess(abs(hue[1] - hue[0]), 14)
                    self.assertLess(abs(after[0] - before[0]), .1)

    def test_a_warm_subject_only_warms_so_much(self):
        """All wood, and a wall behind it that's gray. A gray wall gets some of that warmth, but a blue sky never turns orange, and white stays white."""
        a = np.full((400, 600, 3), (.62, .36, .16), np.float32)
        a[:, 400:] = np.linspace(.2, .8, 400)[:, None, None]
        after = put_on(scene(), match.as_picture(a))
        gray, sky = lab_mean(after, (.6, .4, .95, .6)), lab_mean(after, (0, 0, 1, .15))
        self.assertGreater(gray[2], .015)
        self.assertLess(np.hypot(*gray[1:]), .055)
        self.assertLess(sky[2], -.01)
        white = np.full((300, 300, 3), 1, np.float32)
        white[:, :150] = np.linspace(.1, .9, 300)[:, None, None]
        self.assertLess(np.hypot(*lab_mean(put_on(match.as_picture(white), match.as_picture(a)), (.6, 0, 1, 1))[1:]), .012)

    def test_a_color_the_reference_has_none_of_gets_calmer(self):
        """A lot of blue in one photo would stand out between others like a reference that's all sand."""
        sand = np.linspace((.3, .22, .14), (.9, .76, .58), 400)[:, None].repeat(600, 1).astype(np.float32)
        before, after = (np.hypot(*lab_mean(v, (0, 0, 1, .15))[1:]) for v in (values(scene()), put_on(scene(), match.as_picture(sand))))
        self.assertLess(after, .7 * before)

    def test_without_color_there_is_no_color(self):
        for photo in (scene(), scene(1, .05, 1.5), scene(1, -.05, 1.5)):
            v = put_on(photo, WANTED["gray"])
            self.assertLess((v.max(-1) - v.min(-1)).max(), .02)
        # And a photo that has none doesn't get painted.
        v = put_on(WANTED["gray"], WANTED["warm"])
        self.assertLess(np.hypot(*lab_mean(v)[1:]), .03)

    def test_a_toned_black_and_white_has_no_color_and_a_muted_picture_does(self):
        gray = values(WANTED["gray"])
        sepia = match.as_picture(gray ** np.float32((.85, 1, 1.25)))
        self.assertLess(match.colors_in(match.lab_of(values(sepia))), .008)
        v = put_on(scene(), sepia)
        blue, green = lab_mean(v, (0, 0, 1, .15)), lab_mean(v, (.6, .8, .95, .95))
        self.assertLess(np.linalg.norm(blue[1:] - green[1:]), .02)
        v = put_on(scene(), scene(.8, -.01, .3))
        self.assertGreater(np.linalg.norm(lab_mean(v, (0, 0, 1, .15))[1:] - lab_mean(v, (.6, .8, .95, .95))[1:]), .03)

    def test_sand_gets_the_reference_and_somebody_in_it_keeps_their_skin(self):
        """Both have the same color, and only a face says which is which."""
        a = np.full((600, 480, 3), (.72, .5, .42), np.float32) * np.linspace(.75, 1.2, 600)[:, None, None].astype(np.float32)
        im = match.as_picture(a)
        gold = np.full((400, 600, 3), (.8, .58, .2), np.float32) * np.linspace(.6, 1.15, 400)[:, None, None].astype(np.float32)
        before = values(im)
        after = put_on(im, match.as_picture(gold), faces=[[.1, .1, .12, .1]])
        there, away = (np.linalg.norm((lab_mean(after, b) - lab_mean(before, b))[1:]) for b in ((.12, .13, .2, .19), (.7, .1, .95, .3)))
        self.assertLess(there, .75 * away)
        # And there's no line where one ends.
        self.assertLess(np.abs(np.diff(after[150], axis=0)).max() * 255, 3)

    def test_a_night_stays_a_night(self):
        night = scene(.3)
        self.assertLess(lab_mean(put_on(night, WANTED["light"]))[0] - lab_mean(values(night))[0], .06)

    def test_strength_mixes_with_the_photo(self):
        im = scene()
        none, half, all_ = (put_on(im, WANTED["warm"], s) for s in (0, .5, 1))
        np.testing.assert_allclose(none, values(im), atol=1e-6)
        np.testing.assert_allclose(half, (values(im) + all_) / 2, atol=1e-5)

    def test_odd_pictures(self):
        for size in ((1, 1), (3, 900), (900, 3), (64, 64)):
            for color in ((0, 0, 0), (255, 255, 255), (255, 0, 0), (127, 127, 127)):
                v = put_on(Image.new("RGB", size, color), WANTED["warm"], 1, 1, 1)
                self.assertTrue(np.isfinite(v).all() and v.min() >= -.001 and v.max() <= 1.001, (size, color))
        put_on(scene(), Image.new("RGB", (64, 64)), 1, 1, 1)


def turned_by(before, after):
    """How far a color's hue moved, in degrees."""
    a, b = (np.degrees(np.arctan2(c[2], c[1])) for c in (before, after))
    return abs((a - b + 180) % 360 - 180)


def wood():
    """Warm and lively, like a negative of a room full of wood."""
    a = np.full((400, 600, 3), (.72, .42, .2), np.float32) * np.linspace(.4, 1.3, 400)[:, None, None].astype(np.float32)
    a[:, 400:] = (.95, .92, .86)
    return match.as_picture(np.minimum(a, 1))


class StrongTest(SimpleTestCase):
    """Colors that are something's own, and references that are nearly all one color."""

    def test_a_red_stays_red_and_strong(self):
        a = values(scene()).copy()
        a[280:380, 330:560] = (.8, .08, .1)
        im = match.as_picture(a)
        there = (.6, .75, .9, .92)
        for name, wanted in {"wood": wood(), "muted": scene(.8, -.01, .3), **{k: WANTED[k] for k in ("warm", "cold")}}.items():
            before, after = lab_mean(values(im), there), lab_mean(put_on(im, wanted), there)
            with self.subTest(name):
                self.assertLess(turned_by(before, after), 6)
                self.assertGreater(np.hypot(*after[1:]), .6 * np.hypot(*before[1:]))

    def test_a_red_or_purple_reference_doesnt_paint_what_is_gray(self):
        """A stage in red light, or a field of lilac. Snow, clouds and white walls would turn pink."""
        for color in ((.75, .05, .08), (.6, .05, .4), (.45, .2, .7)):
            wanted = match.as_picture(np.full((400, 600, 3), color, np.float32) * np.linspace(.1, 1.3, 400)[:, None, None].astype(np.float32))
            after = put_on(scene(), wanted)
            with self.subTest(color):
                self.assertLess(lab_mean(after, (.65, .4, .95, .6))[1], .025)

    def test_black_behind_something_stays_black(self):
        a = np.zeros((400, 600, 3), np.float32)
        cv2.circle(a, (300, 200), 110, (.75, .1, .08), -1)
        im = match.as_picture(a)
        for name, wanted in {"wood": wood(), "light": WANTED["light"]}.items():
            with self.subTest(name):
                self.assertLess(put_on(im, wanted)[:40, :40].mean() * 255, 14)

    def test_a_sepia_makes_sepias(self):
        gray = match.lab_of(values(WANTED["gray"]))
        gray[..., 1:] = np.float32((.012, .052)) * np.sin(gray[..., :1] * np.pi)
        after = match.lab_of(put_on(scene(1, 0, 1.4), match.as_picture(match.rgb_of(gray))))
        light = after[..., 0]
        middle = after[(light > .4) & (light < .6)]
        self.assertLess(middle[:, 1:].std(0).max(), .008)
        self.assertAlmostEqual(float(middle[:, 2].mean()), .05, delta=.012)

    def test_green_light_doesnt_turn_dark_skin_gray(self):
        for tone in ((.4, .27, .2), (.3, .2, .15), (.42, .31, .25)):
            a = values(scene()).copy()
            cv2.circle(a, (300, 200), 60, tone, -1)
            im, green = match.as_picture(a), match.lab_of(values(scene(.6)))
            green[..., 1:] = green[..., 1:] * .5 + np.float32((-.03, -.02))
            before, after = (np.hypot(*lab_mean(v, (.46, .44, .54, .56))[1:]) for v in (values(im), put_on(im, match.as_picture(match.rgb_of(green)), faces=FACE)))
            with self.subTest(tone):
                self.assertGreater(after, .65 * before)


class LayersTest(SimpleTestCase):
    def test_a_part_gets_the_same_as_all_of_it(self):
        """A copy is a part of a photo at full size, and its preview is all of it."""
        im = scene(size=(1800, 1200))
        photo = match.feel(im)
        how = match.change(photo, match.feel(WANTED["warm"]))
        whole = match.finished(values(im), photo, how, .8, .7, .5, "a")
        x, y, w, h = 540, 240, 720, 900
        part = match.finished(values(im)[y:y + h, x:x + w], photo, how, .8, .7, .5, "a", (x / 1800, y / 1200, (x + w) / 1800, (y + h) / 1200))
        self.assertLess(np.abs(part - whole[y:y + h, x:x + w]).max() * 255, 2)

    def test_glow_only_adds_light_and_mostly_near_it(self):
        a = np.full((400, 600, 3), .15, np.float32)
        cv2.circle(a, (300, 200), 25, (1, 1, 1), -1)
        im = match.as_picture(a)
        more = put_on(im, im, 0, 1) - values(im)
        self.assertGreaterEqual(more.min(), -1e-6)
        self.assertGreater(more[200, 340].mean(), 4 * more[200, 560].mean())
        self.assertGreater(more[200, 340].mean() * 255, 4)
        # It gets less with every step, so nothing goes around it like a ring.
        self.assertLess(np.diff(more[200, 330:].mean(-1)).max() * 255, .1)

    def test_the_controls_start_where_the_reference_is(self):
        a = np.full((600, 900, 3), .12, np.float32)
        cv2.circle(a, (450, 300), 60, (1, 1, 1), -1)
        im = match.as_picture(a).resize((1800, 1200))
        starts = [match.start_glow(match.feel(match.as_picture(put_on(im, im, 0, g)))) for g in (0, .4, .6)]
        self.assertEqual(starts[0], 0)
        self.assertGreater(starts[2], starts[1])
        self.assertGreater(starts[1], 0)
        plain = Image.new("RGB", (1800, 1200), (120,) * 3)
        starts = [match.start_grain(match.feel(match.as_picture(put_on(plain, plain, 0, 0, g)))) for g in (0, .3, .6)]
        self.assertEqual(starts[0], 0)
        self.assertLess(starts[1], starts[2])
        self.assertGreater(starts[1], 20)

    def test_grain_is_in_the_middle_tones_and_the_same_each_time(self):
        def rough(level, amount=1.):
            im = Image.new("RGB", (1440, 1800), (level,) * 3)
            return put_on(im, im, 0, 0, amount)
        dark, middle, white = (rough(n).std() for n in (12, 128, 253))
        self.assertGreater(middle, 5 * dark)
        self.assertGreater(middle, 20 * white)
        self.assertAlmostEqual(float(rough(128).mean()), 128 / 255, delta=.002)
        np.testing.assert_array_equal(rough(128), rough(128))
        self.assertNotEqual(match.start_of("a"), match.start_of("b"))
        # All three colors move together.
        self.assertLess(np.ptp(rough(128), axis=-1).max(), 1e-6)

    def test_grain_is_as_large_in_a_small_picture(self):
        im = Image.new("RGB", (1440, 1800), (128,) * 3)
        photo = match.feel(im)
        how = match.change(photo, photo)
        large = match.finished(values(im), photo, how, 0, 0, 1, "a")
        small = match.finished(np.full((900, 720, 3), 128 / 255, np.float32), photo, how, 0, 0, 1, "a")
        want = cv2.resize(large, (720, 900), interpolation=cv2.INTER_AREA)
        self.assertGreater(np.corrcoef(small[..., 0].ravel(), want[..., 0].ravel())[0, 1], .9)

    def test_a_photo_with_grain_gets_no_more_than_the_reference_has(self):
        im = Image.new("RGB", (1440, 1800), (128,) * 3)
        amount = .4
        grainy = match.as_picture(put_on(im, im, 0, 0, amount))
        found = match.feel(grainy).grain
        self.assertAlmostEqual(found, amount, delta=.08)
        self.assertLess(put_on(grainy, im, 0, 0, amount).std(), 1.15 * values(grainy).std())


def outside(sky=(.45, .6, .85), low=(.7, .78, .9), size=(600, 400), branches=True):
    """A sky that gets lighter further down, sand under it, and thin branches in front of both."""
    w, h = size
    a = np.zeros((h, w, 3), np.float32)
    line = h * 6 // 10
    a[:line] = np.linspace(sky, low, line)[:, None]
    a[line:] = (.6, .42, .3) + np.random.default_rng(1).normal(0, .03, (h - line, w, 1))
    if branches:
        for x in range(20, w, 45):
            cv2.line(a, (x, 0), (x + 90, line + 20), (.15, .11, .08), 2, cv2.LINE_AA)
    return match.as_picture(a)


class EveryColorTest(SimpleTestCase):
    def test_every_hue_has_a_change(self):
        # OpenCV says 360 degrees for these pinks, and not 0. One such pixel stopped the whole photo.
        pinks = np.uint8([[(211, 86, 132), (233, 78, 139)]])
        photo = match.feel(scene(1))
        out = match.finished(pinks.astype(np.float32) / 255, photo, match.change(photo, match.feel(WANTED["warm"])), 1, 0, 0)
        whole = match.changed(pinks, match.change(photo, match.feel(WANTED["warm"])))
        self.assertTrue(np.isfinite(out).all() and np.isfinite(whole).all())
        np.testing.assert_allclose(out, whole, atol=.01)


class ClipTest(SimpleTestCase):
    """A video gets a table of colors, so what a photo's map says about people and sky isn't there."""
    def change(self, frames, faces=(), wanted="warm"):
        return match.change(match.feel_of_clip(frames, faces), match.feel(WANTED[wanted]))

    def test_it_looks_like_a_photo_of_the_same_thing(self):
        im = scene(.8)
        v, photo = np.asarray(im, np.float32) / 255, match.feel(im)
        for wanted in WANTED:
            with self.subTest(wanted):
                one = match.finished(v, photo, match.change(photo, match.feel(WANTED[wanted])), 1, 0, 0)
                points = match.table(self.change([im] * 3, wanted=wanted), 1).reshape(*[match.POINTS] * 3, 3)
                other = cube.Cube(points, [0] * 3, [1] * 3).at(v)
                self.assertGreater(np.abs(one - v).mean(), 2 * np.abs(one - other).mean())
                self.assertLess(np.abs(one - other).mean() * 255, 6)

    def test_one_change_for_all_that_happens_in_it(self):
        dark, light = scene(.4), scene(1.3)
        both = self.change([dark, light])
        steps = np.diff(both.tone)
        self.assertGreaterEqual(steps.min(), 0)
        apart = [match.lab_of(np.asarray(im))[..., 0].mean() for im in (dark, light)]
        after = [match.lab_of(match.changed(np.asarray(im), both))[..., 0].mean() for im in (dark, light)]
        # What gets darker while it's filmed still does.
        self.assertGreater(after[1] - after[0], .5 * (apart[1] - apart[0]))
        np.testing.assert_array_equal(both.tone, self.change([light, dark]).tone)

    def test_skin_is_spared_wherever_it_goes_once_a_face_is_seen(self):
        im, skin = scene(1), np.float32([[(.78, .58, .46), (.45, .3, .22)]])

        def moved(faces):
            how = self.change([im] * 2, faces, "cold")
            return np.linalg.norm((match.lab_of(match.changed(skin, how)) - match.lab_of(skin))[..., 1:], axis=-1).mean()
        self.assertLess(moved(FACE), moved([]))

    def test_at_nothing_it_changes_nothing(self):
        np.testing.assert_allclose(match.table(self.change([scene(1)]), 0, 9), cube.grid(9), atol=1e-6)


class SkyTest(SimpleTestCase):
    PALE = outside((.78, .93, .92), (.86, .95, .93))

    def test_a_sky_is_found_and_only_a_sky(self):
        found = match.feel(outside())
        self.assertGreater(found.sky[:60, 5:-5, 0].mean(), .9)
        self.assertLess(found.sky[-60:, :, 0].max(), .05)
        # Nothing smooth at the top, a sunset, a night, and a wall behind somebody's face.
        rough = Image.fromarray(np.random.default_rng(1).integers(90, 200, (400, 600, 3), np.uint8))
        for im in (rough, outside((.9, .6, .3), (.95, .75, .45)), outside((.03, .04, .1), (.08, .09, .16))):
            self.assertIsNone(match.feel(im).sky)
        self.assertIsNone(match.feel(Image.new("RGB", (600, 400), (178, 180, 182))).sky)
        wall = outside((.7, .7, .71), (.72, .72, .73), branches=False)
        self.assertIsNotNone(match.feel(wall).sky)
        self.assertIsNone(match.feel(wall, [[.4, .2, .2, .3]]).sky)

    def test_the_blue_part_of_a_sunset_is_not_a_sky(self):
        """It goes over into orange without an edge, so changing the blue alone would look like a cloud."""
        a = np.zeros((400, 600, 3), np.float32)
        a[:300] = np.linspace(0, 1, 300)[:, None, None] * np.float32((.95, .65, .35)) + np.linspace(1, 0, 300)[:, None, None] * np.float32((.45, .55, .68))
        a[300:] = .1
        found = match.feel(match.as_picture(a)).sky
        self.assertTrue(found is None or found[..., 0].max() < .1)

    def test_a_sky_thats_partly_burnt_out_has_no_patch(self):
        a = values(outside((.86, .88, .9), (.9, .91, .92), branches=False)).copy()
        a[:240] = np.minimum(1, a[:240] + np.linspace(0, .2, 600)[None, :, None])
        im = match.as_picture(a)
        photo = match.feel(im)
        for goal in (self.PALE, outside((.35, .36, .4), (.4, .4, .42))):
            row = match.finished(values(im), photo, match.change(photo, match.feel(goal)), 1, 0, 0)[100]
            # The photo itself goes up by two levels at once in places.
            self.assertLess(np.abs(np.diff(row, axis=0)).max() * 255, 4)

    def test_a_clear_sky_has_no_line_across_it(self):
        """From a deep blue to nearly white, under references with a sky that's darker, lighter and of another blue."""
        im = outside((.42, .6, .9), (.86, .92, .97), branches=False)
        photo = match.feel(im)
        for goal in (self.PALE, outside((.1, .4, .5), (.25, .5, .55)), outside((.2, .3, .5), (.9, .95, 1))):
            now, before = (match.lab_of(v)[2:230, 300, 0] for v in (match.finished(values(im), photo, match.change(photo, match.feel(goal)), 1, 0, 0), values(im)))
            # The change itself goes on evenly, whatever the photo does.
            self.assertLess(np.abs(np.diff(now - before)).max() * 255, 1.6)

    def test_sand_stays_warm_next_to_a_cyan_sky(self):
        """The light parts of a reference are its sky, and that's no reason to take the red out of sand."""
        wanted = outside((.75, .95, .95), (.85, .97, .96))
        sand = match.as_picture(np.full((400, 600, 3), (.93, .68, .52), np.float32) * np.linspace(.8, 1.05, 400)[:, None, None].astype(np.float32))
        light, a, b = lab_mean(put_on(sand, wanted))
        self.assertGreater(a, .012)
        self.assertGreater(b, .04)

    def test_a_sky_gets_closer_to_the_other_sky_and_what_is_in_front_of_it_doesnt(self):
        im, wanted = outside(), self.PALE
        photo, goal = match.feel(im), match.feel(wanted)
        how = match.change(photo, goal)
        with_sky = match.finished(values(im), photo, how, 1, 0, 0)
        how.sky = None
        without = match.finished(values(im), photo, how, 1, 0, 0)
        far = [np.linalg.norm(lab_mean(v, (0, 0, 1, .5)) - goal.sky_color) for v in (with_sky, without)]
        self.assertLess(far[0], .75 * far[1])
        # Branches and sand are the same to the level, so nothing has a halo.
        moved = np.abs(with_sky - without).max(-1) * 255
        self.assertLess(moved[260:].max(), 1)
        self.assertLess(moved[values(im).max(-1) < .2].max(), 1)
        self.assertGreater(moved[20:180, 20:-20].mean(), 5)

    def test_a_part_of_a_photo_has_the_same_sky_as_all_of_it(self):
        im = outside(size=(1200, 800))
        photo = match.feel(im)
        how = match.change(photo, match.feel(self.PALE))
        whole = match.finished(values(im), photo, how, 1, 0, 0)
        part = match.finished(values(im)[100:700, 300:900], photo, how, 1, 0, 0, box=(.25, .125, .75, .875))
        self.assertLess(np.abs(part - whole[100:700, 300:900]).max() * 255, 1.5)

    def test_a_sky_doesnt_get_more_contrast(self):
        """A little light around somebody's head stays as little as it was."""
        a = values(outside(branches=False)).copy()
        y, x = np.mgrid[:400, :600]
        a[:240] += (.05 * np.exp(-((np.hypot(x - 300, y - 110) / 60) ** 2)))[:240, :, None]
        im = match.as_picture(a)
        photo = match.feel(im)

        def rim(v):
            light = match.lab_of(v)[..., 0]
            return light[105:115, 295:305].mean() - light[105:115, 60:70].mean()
        for wanted in (self.PALE, WANTED["dark"], outside((.2, .3, .5), (.9, .95, 1))):
            self.assertLess(rim(match.finished(values(im), photo, match.change(photo, match.feel(wanted)), 1, 0, 0)), 1.12 * rim(values(im)))

    def test_without_a_sky_in_the_reference_or_the_photo_nothing_is_added(self):
        self.assertFalse(match.change(match.feel(outside()), match.feel(Image.new("RGB", (600, 400), (150, 100, 60)))).sky.any())
        self.assertIsNone(match.change(match.feel(Image.new("RGB", (600, 400), (150, 100, 60))), match.feel(self.PALE)).sky)
