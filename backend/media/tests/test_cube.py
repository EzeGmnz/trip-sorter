"""Whether a look gives the right colors. FFmpeg's own lut3d is the second opinion."""
import tempfile
from pathlib import Path
from unittest import mock

import av
import numpy as np
from av.filter import Graph
from django.test import SimpleTestCase
from PIL import Image

from media import color, cube, formats
from media.cube import APPLE, REC709, SRGB, Broken, Cube, Look, Shot

from . import samples
from .test_formats import APPLE as APPLE_LOG


def film(v):
    """A made-up look: more contrast, warm in the light and cool in the dark. Smooth, like real ones."""
    v = np.asarray(v, np.float64)
    s = v + .12 * np.sin((v - .5) * 2 * np.pi) * v * (1 - v) * 4
    y = s @ [.2126, .7152, .0722]
    return np.clip(s + np.stack([.05 * y, .01 * y, .04 * (1 - y) - .03 * y], -1), 0, 1).astype(np.float32)


def table(f, n=33, low=0., high=1.):
    return Cube(np.asarray(f(cube.grid(n) * (high - low) + low), np.float32).reshape(n, n, n, 3), [low] * 3, [high] * 3)


def text(c, *head):
    """A .cube file as others write it."""
    rows = c.flat if not c.curves else c.table
    kind = "1D" if c.curves else "3D"
    lines = [*head, f"LUT_{kind}_SIZE {c.points}", "DOMAIN_MIN %g %g %g" % tuple(c.low), "DOMAIN_MAX %g %g %g" % tuple(c.high)]
    return "\n".join([*lines, *("%.7f %.7f %.7f" % tuple(r) for r in rows)]).encode()


def by_ffmpeg(rgb, *steps):
    """The same colors through FFmpeg's filters, in decimals so nothing is rounded on the way."""
    h, w = rgb.shape[:2]
    frame = av.VideoFrame(w, h, "gbrpf32le")
    # Planes come in the order green, blue, red.
    for plane, channel in zip(frame.planes, (1, 2, 0)):
        a = np.zeros((h, plane.line_size // 4), np.float32)
        a[:, :w] = rgb[..., channel]
        plane.update(a.tobytes())
    graph = Graph()
    chain = [graph.add("buffer", f"video_size={w}x{h}:pix_fmt=gbrpf32le:time_base=1/25:pixel_aspect=1/1"), *(graph.add(*s) for s in steps),
             graph.add("format", "gbrpf32le"), graph.add("buffersink")]
    for a, b in zip(chain, chain[1:]):
        a.link_to(b)
    graph.configure()
    frame.pts = 0
    graph.push(frame)
    out = graph.pull()
    planes = [np.frombuffer(p, np.float32).reshape(h, -1)[:, :w] for p in out.planes]
    return np.stack([planes[2], planes[0], planes[1]], -1)


def chart(seed=1):
    """Random colors, all grays, every pure color getting darker, and the corners of the space."""
    rng = np.random.default_rng(seed)
    ramp = np.linspace(0, 1, 256, dtype=np.float32)[:, None]
    pure = np.concatenate([ramp * np.float32(c) for c in np.ndindex(2, 2, 2)])
    return np.concatenate([rng.random((14336, 3), np.float32), pure]).reshape(128, 128, 3)


class InterpolationTest(SimpleTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)

    def test_the_same_numbers_as_ffmpeg(self):
        noise = np.random.default_rng(3).random
        for name, c in (("smooth", table(film)), ("65 points", table(film, 65)), ("2 points", table(film, 2)), ("noise", table(lambda v: noise(v.shape), 17))):
            file = self.folder / "a.cube"
            file.write_bytes(text(c))
            theirs = by_ffmpeg(chart(), ("lut3d", f"file={file}:interp=tetrahedral"))
            self.assertLess(np.abs(theirs - c.at(chart())).max(), 2e-6 if name != "noise" else 2e-5, name)

    def test_curves_are_the_same_as_ffmpeg(self):
        ramp = np.linspace(0, 1, 100, dtype=np.float32)[:, None]
        c = Cube(np.concatenate([ramp ** 1.2, ramp, ramp ** .8], 1), [0] * 3, [1] * 3)
        file = self.folder / "a.cube"
        file.write_bytes(text(c))
        self.assertLess(np.abs(by_ffmpeg(chart(), ("lut1d", f"file={file}")) - c.at(chart())).max(), 2e-6)

    def test_the_range_it_is_for_counts(self):
        # The same look written for another range gives the same colors. A straight one shows any error at once.
        def straight(v):
            return v * .8 + .1
        for low, high in ((0, 1), (-.25, 1.5), (0, 2), (.1, .9)):
            c = cube.read(text(table(straight, 17, low, high)))
            np.testing.assert_allclose(c.at(chart()), straight(np.clip(chart(), low, high)), atol=1e-6)
            # FFmpeg gets one written again from 0 to 1.
            theirs = by_ffmpeg(chart(), *Look(c, REC709).steps(self.folder, Shot()))
            np.testing.assert_allclose(theirs, straight(np.clip(chart(), low, high)), atol=1e-3 if low > 0 else 2e-6)

    def test_red_comes_first(self):
        c = cube.read(b"LUT_3D_SIZE 2\n0 0 0\n1 0 0\n0 1 0\n1 1 0\n0 0 1\n1 0 1\n0 1 1\n1 1 1\n")
        np.testing.assert_allclose(c.at([[.9, .2, .4]]), [[.9, .2, .4]], atol=1e-6)

    def test_every_look_gives_a_video_what_it_gives_a_picture(self):
        """The filters FFmpeg gets against the same steps worked out exactly. What's left is from the table that brings HDR and log to normal."""
        cubes = {"cube": table(film), "wide": table(film, 33, -.1, 1.2), "curves": Cube(film(np.repeat(np.linspace(0, 1, 64)[:, None], 3, 1)), [0] * 3, [1] * 3)}
        worst = {}
        shots = {"normal": Shot(), "P3": Shot(1, 12), "HLG": Shot(formats.HLG, 9), "PQ": Shot(formats.PQ, 9), "log": Shot(2, 9, "apple"), "log 2": Shot(2, 9, "apple2")}
        # Every kind of video with everything a look can take, then every kind of look and both strengths on some of them. All with all would take
        # minutes and find nothing more, because a chain is one step for the video, one for the look and one back.
        ways = [("cube", takes, kind, 70 if takes == REC709 else 100) for takes in (REC709, SRGB) for kind in shots]
        ways += [("cube", REC709, "normal", 100), ("cube", SRGB, "normal", 70), ("cube", REC709, "log", 100), ("cube", APPLE, "log", 100), ("cube", APPLE, "log", 70)]
        ways += [(look, takes, kind, 100) for look in ("wide", "curves") for takes, kind in ((REC709, "normal"), (SRGB, "normal"), (REC709, "log"), (SRGB, "HLG"))] + [("wide", APPLE, "log", 100)]
        # Every gray, and colors about as strong as in most pictures. The strongest ones are cut to what a screen can show, and tables blur where that starts.
        ramp = np.repeat(np.linspace(0, 1, 256, dtype=np.float32)[None, :, None], 3, 2)
        mild = np.clip(ramp + np.random.default_rng(5).uniform(-.05, .05, (64, 256, 3)).astype(np.float32), 0, 1)
        both = np.concatenate([ramp, mild])
        for look, takes, kind, strength in ways:
            made, shot = Look(cubes[look], takes, strength), shots[kind]
            every = np.abs(by_ffmpeg(both, *made.steps(self.folder, shot)) - made.on_frame(both, shot)) * 255
            for name, off in (("gray", every[:1]), ("color", every[1:])):
                said = (look, takes, kind, strength, name)
                key = "normal" if shot.plain else name
                worst[key] = max(worst.get(key, (0,)), (round(float(off.max()), 2), round(float(np.percentile(off, 99)), 2), round(float(off.mean()), 3), said))
                self.assertLess(float(off.max()), (.01 if takes == REC709 and look == "cube" else .5) if shot.plain else 3 if name == "gray" else 20, said)
                self.assertLess(float(np.percentile(off, 99)), 3, said)
                self.assertLess(float(off.mean()), .3, said)
        for name, found in worst.items():
            print(f"{name:8} off by at most {found[0]} of 255 levels, {found[1]} in 99 of 100, {found[2]} on average, with {found[3]}")


class NeutralTest(SimpleTestCase):
    """A look that changes nothing has to change nothing."""
    same = table(lambda v: v)

    def test_every_color_of_a_photo_stays(self):
        for takes in (REC709, SRGB):
            for c in (self.same, table(lambda v: v, 65), table(lambda v: v, 17, -.5, 1.5)):
                self.assertTrue(np.array_equal(Look(c, takes).table(), np.arange(1 << 24, dtype=np.uint32)))

    def test_no_strength_is_no_look(self):
        self.assertTrue(np.array_equal(Look(table(film), REC709, 0).table(), np.arange(1 << 24, dtype=np.uint32)))

    def test_a_video_stays_what_the_app_makes_of_it_without_a_look(self):
        v = chart()
        np.testing.assert_allclose(Look(self.same, REC709).on_frame(v, Shot()), v, atol=1e-6)
        np.testing.assert_allclose(Look(self.same, SRGB).on_frame(v, Shot()), v, atol=1e-5)
        for shot in (Shot(formats.HLG, 9), Shot(formats.PQ, 12), Shot(2, 9, "apple"), Shot(2, 9, "apple2")):
            usual = color.encode(color.light(color.decode(v, shot.transfer).astype(np.float32), shot.primaries, shot.transfer))
            for takes in (REC709, SRGB):
                np.testing.assert_allclose(Look(self.same, takes).on_frame(v, shot), usual, atol=1e-5)


class ColorTest(SimpleTestCase):
    def test_a_photo_is_converted_to_what_the_look_takes(self):
        # Worked out by hand for middle gray, 119 in sRGB: 18.4% light, which gamma 2.4 stores as .494. This look makes it .6, so 29.3% light, or 147.
        light = ((119 / 255 + .055) / 1.055) ** 2.4
        self.assertAlmostEqual(light ** (1 / 2.4), .4943, 3)
        up = table(lambda v: np.clip(v + (.6 - light ** (1 / 2.4)), 0, 1), 65)
        made = Look(up, REC709).table()[119 | 119 << 8 | 119 << 16]
        self.assertEqual(int(made) & 255, round((1.055 * .6 - .055) * 255))
        # The same look on the same numbers, if it were made for sRGB, is another color.
        self.assertNotEqual(int(Look(up, SRGB).table()[119 | 119 << 8 | 119 << 16]) & 255, int(made) & 255)

    def test_an_image_gets_what_each_of_its_colors_gets(self):
        a = np.random.default_rng(1).integers(0, 256, (90, 701, 3), np.uint8)
        # Most of a photo is colors that it has more than once.
        a[:60] = a[60:62].repeat(30, 0)
        for takes, strength in ((REC709, 100), (SRGB, 35)):
            look = Look(table(film), takes, strength)
            apart = (look.on_photo(a.astype(np.float32) / 255) * 255 + .5).astype(np.uint8)
            with mock.patch.object(look, "on_photo", side_effect=look.on_photo) as worked:
                np.testing.assert_array_equal(np.asarray(look.on_image(Image.fromarray(a))), apart)
            self.assertEqual(sum(len(call.args[0]) for call in worked.call_args_list), len(np.unique(a.reshape(-1, 3), axis=0)))

    def test_strength_mixes_in_the_values_of_the_look(self):
        c, v = table(film, 65), chart()
        full, none = Look(c, REC709).on_frame(v, Shot()), v
        np.testing.assert_allclose(Look(c, REC709, 70).on_frame(v, Shot()), none + .7 * (full - none), atol=1e-6)

    def test_mixing_two_pictures_on_screen_looks_the_same(self):
        # The app shows a strength by laying one picture over the other, so it changes at once.
        c, v = table(film, 65), chart()
        for strength in (30, 50, 70):
            shown = v + strength / 100 * (Look(c, REC709).on_photo(v) - v)
            self.assertLess(np.abs(shown - Look(c, REC709, strength).on_photo(v)).max() * 255, 1.5)

    def test_a_look_for_apple_log_gets_the_log_itself(self):
        v, seen = chart(), []
        c = table(film, 33)
        real = c.at
        c.at = lambda rgb: seen.append(np.array(rgb)) or real(rgb)
        out = Look(c, APPLE).on_frame(v, Shot(2, 9, "apple"))
        np.testing.assert_array_equal(seen[0], v)
        # What it gives is video with a gamma of 2.4, which goes on the curve of the app's other converted videos.
        np.testing.assert_allclose(out, color.encode(real(v) ** 2.4), atol=1e-5)

    def test_grays_stay_smooth(self):
        """No step is larger than the look's own slope and rounding explain, and none goes back."""
        even = table(lambda v: np.repeat((np.asarray(v) @ [.2126, .7152, .0722])[..., None] ** 1.1, 3, -1), 33)
        gray = np.arange(256, dtype=np.uint32)
        for c in (even, table(film)):
            for takes in (REC709, SRGB):
                look = Look(c, takes)
                out = look.table()[gray | gray << 8 | gray << 16].view(np.uint8).reshape(-1, 4)[:, :3].astype(int)
                exact = look.on_photo(np.repeat(np.linspace(0, 1, 256, dtype=np.float32)[:, None], 3, 1)) * 255
                self.assertLessEqual(np.abs(out - exact).max(), .501)
                self.assertTrue((np.diff(out, axis=0) >= 0).all())
                self.assertLessEqual(np.diff(out, axis=0).max(), np.ceil(np.diff(exact, axis=0).max()) + 1)
        gray = Look(even, REC709).table()[gray | gray << 8 | gray << 16].view(np.uint8).reshape(-1, 4)[:, :3]
        self.assertEqual(np.ptp(gray.astype(int), axis=1).max(), 0)


class ReadTest(SimpleTestCase):
    def test_what_is_wrong_with_a_file_is_said(self):
        good = text(table(film, 3))
        for data, problem in ((b"\x89PNG\0\0", "isn't a .cube"), (b"", "doesn't say how many"), (b"hello there\n", "doesn't say how many"), (good[:-40], "cut off or damaged"), (good + b"\n0 0 0", "has 28"),
                              (good.replace(b"SIZE 3", b"SIZE 500"), "from 2 to 129"), (good.replace(b"SIZE 3", b"SIZE 1"), "from 2 to 129"), (good.replace(b"SIZE 3", b"SIZE -3"), "from 2 to"),
                              (good.replace(b"SIZE 3", b"SIZE 99999999999999"), "from 2 to"), (good.replace(b"DOMAIN_MAX 1 1 1", b"DOMAIN_MAX 0 1 1"), "range"),
                              (good.replace(b"DOMAIN_MAX 1 1 1", b"DOMAIN_MAX nan 1 1"), "range"), (good.replace(b"DOMAIN_MIN 0 0 0", b"LUT_IN_VIDEO_RANGE"), "LUT_IN_VIDEO_RANGE"),
                              (b"LUT_1D_SIZE 2\n" + good, "two tables"), (b"LUT_3D_SIZE 3\n" + good, "twice"), (b"LUT_1D_SIZE 2\n0 0 0\n1 1 1 1", "three numbers"),
                              (b"LUT_1D_SIZE 2\n0 0 0\n1 1 1x", "isn't a number"), (b"LUT_1D_SIZE 2\n0 0 0\n1 1 1e39", "no sense"), (b"LUT_1D_SIZE 2\n0 0 0\n1 1 1e5", "no sense"),
                              (b"x" * (cube.MOST_BYTES + 1), "far larger")):
            with self.assertRaisesRegex(Broken, problem):
                cube.read(data)

    def test_random_damage_never_escapes(self):
        rng, good = np.random.default_rng(0), bytearray(text(table(film, 3), 'TITLE "x"'))
        for _ in range(300):
            data = bytearray(good)
            for at in rng.integers(0, len(data), 3):
                data[at] = rng.integers(256)
            try:
                self.assertTrue(np.isfinite(cube.read(bytes(data)).at(chart())).all())
            except Broken:
                pass

    def test_ways_others_write_them(self):
        want = table(film, 3)
        for data in (text(want).replace(b"\n", b"\r\n"), b"\xef\xbb\xbf" + text(want), text(want, "# a note", "", 'TITLE "A look"'), text(want).replace(b"DOMAIN_MIN 0 0 0\nDOMAIN_MAX 1 1 1", b"LUT_3D_INPUT_RANGE 0.0 1.0")):
            np.testing.assert_allclose(cube.read(data).table, want.table, atol=1e-6)

    def test_what_a_look_says_it_takes(self):
        for name, notes, title, takes in (("a", ["Rec.709 Gamma 2.4 in and out. Creative only. No CST or diffusion."], "", REC709), ("01_Hill_Rec709_G24_v2", [], "", REC709),
                                          ("AppleLog_Haze_v2", [], "", APPLE), ("x", [], "Apple Log to Rec.709", APPLE), ("AppleLog2_to_Rec709", [], "", "other"), ("SLog3_to_Rec709", [], "", "other"),
                                          ("V-Log Film", [], "", "other"), ("Photo look sRGB", [], "", SRGB), ("Warm", [], "", ""), ("Warm_Rec709", [], "", ""), ("Rec709_G22", [], "", ""),
                                          ("a", ["For Rec.709 gamma 2.4, not Apple Log"], "", ""), ("a", ["sRGB or Rec.709 gamma 2.4"], "", ""), ("Catalog", [], "", ""), ("a", ["Trilinear"], "Analog sunset", "")):
            c = Cube(np.eye(3, dtype=np.float32), [0] * 3, [1] * 3, title, notes)
            self.assertEqual(cube.says(c, f"{name}.cube")[0], takes, (name, notes, title))
        self.assertIn("but not which gamma", cube.says(c, "Warm_Rec709.cube")[1])


class VideoTest(SimpleTestCase):
    """The whole way through a real file, with its compression."""
    def test_a_look_on_every_kind_of_video(self):
        from media import ffmpeg
        with tempfile.TemporaryDirectory() as temp:
            temp = Path(temp)
            c = table(film, 33)
            (temp / "a.cube").write_bytes(text(c))
            values = [.1, .3, .488, .6, .8]
            for name, shot, takes, how in (("normal", Shot(), REC709, {}), ("normal", Shot(), SRGB, {}), ("log", Shot(2, 9, "apple"), REC709, {"color": (9, 2, 9), "log": APPLE_LOG}),
                                           ("log", Shot(2, 9, "apple"), APPLE, {"color": (9, 2, 9), "log": APPLE_LOG}), ("HLG", Shot(18, 9), REC709, {"color": (9, 18, 9)})):
                p = samples.clip(temp / "a.mov", "libx265" if how else "libx264", "yuv420p10le" if how else "yuv420p", frame=samples.bars(values), sound="aac", **({"tag": "hvc1", **how} if how else {}))
                ffmpeg.convert(p, temp / "b.mp4", {"about": {}, "look": {"path": str(temp / "a.cube"), "takes": takes, "strength": 70}})
                want = Look(c, takes, 70).on_frame(np.repeat(np.float32(values)[:, None], 3, 1), shot) * 255
                with av.open(str(temp / "b.mp4")) as f:
                    frame = next(f.decode(video=0))
                    self.assertEqual((int(frame.color_trc), int(frame.colorspace), bool(f.streams.audio)), (1, 1, True))
                    im = np.asarray(frame.to_image()).astype(int)
                got = np.array([im[im.shape[0] // 2, int((i + .5) * im.shape[1] / 5)] for i in range(5)])
                self.assertLess(np.abs(got - want).max(), 3, (name, takes, got, want))
