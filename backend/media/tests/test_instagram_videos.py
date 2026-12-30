"""Videos for Instagram, read back the way FFprobe would, against every limit in `platforms.py`."""
import tempfile
from pathlib import Path
from unittest import mock

import av
import numpy as np
from django.test import SimpleTestCase

from media import analysis, arrange, clips, color, export, ffmpeg, files, finish, formats, instagram, looks, making, platforms, undo
from media.models import Arrangement, Lut, Media, Source, Trip

from . import samples
from .base import SorterTest, quiet
from .samples import CORNERS, seen
from .test_cube import film, table, text
from .test_formats import APPLE, near


def boxes(path):
    """The names of every box that says how a file is built, in order, with those inside moov."""
    with open(path, "rb") as f:
        top = [name for name, _, _ in formats.boxes(f, 0, formats.size_of(f))]
        inside = [name for t in formats.inside(f, (0, formats.size_of(f)), b"moov", b"trak") for name, _, _ in formats.boxes(f, *t)]
    return top, inside


def broken_limits(path, target):
    """Everything about a file that Instagram's limits don't allow. Nothing is good."""
    out, limit, (top, inside) = [], platforms.LIMITS[target], boxes(path)

    def need(fine, what):
        if not fine:
            out.append(what)
    need(top.index(b"moov") < top.index(b"mdat"), "moov isn't first")
    need(b"edts" not in inside, "has an edit list")
    need(Path(path).stat().st_size <= limit.video_bytes, "too many bytes")
    with av.open(str(path)) as f:
        v = f.streams.video[0]
        c, packets = v.codec_context, [p for p in f.demux(v) if p.size]
        times = sorted(p.pts for p in packets)
        rate, seconds = 1 / float(v.time_base) / np.median(np.diff(times)), len(times) / float(v.average_rate)
        need(len(set(np.diff(times))) == 1 and times[0] == 0, f"uneven {set(np.diff(times))} from {times[0]}")
        need(23 <= round(rate, 1) <= 60, f"{rate} frames a second")
        need(c.name in ("hevc", "h264") and c.codec_tag in ("hvc1", "avc1"), f"{c.name} {c.codec_tag}")
        need(c.pix_fmt in ("yuv420p", "yuv420p10le"), c.pix_fmt)
        need(c.width <= platforms.WIDEST, f"{c.width} across")
        need(limit.shortest - .1 <= seconds <= limit.longest + .1, f"{seconds} seconds")
        sizes = np.array([p.size * 8 for p in packets])
        need(sizes.sum() / seconds <= platforms.VIDEO_RATE, f"{sizes.sum() / seconds / 1e6:.1f} Mbps")
        # 19 and 20 start a group that needs nothing before it. 21 lets the frames shown first look back.
        kinds = {next(k for k in nals(bytes(p)) if k < 32) for p in packets if p.is_keyframe} if c.name == "hevc" else {19}
        need(kinds <= {19, 20}, f"open groups {kinds}")
        need(not any(k in (dict(f.metadata) | dict(v.metadata)) for k in ("location", "creation_time", "com.apple.quicktime.location.ISO6709")), "says where or when")
        for s in f.streams.audio:
            a = s.codec_context
            need(a.name == "aac" and a.sample_rate <= 48000 and a.channels <= 2, f"sound {a.name} {a.sample_rate} {a.channels}")
    with av.open(str(path)) as f:
        for s in f.streams.audio:
            total = sum(p.size for p in f.demux(s)) * 8
            need(total / seconds < platforms.SOUND_RATE * 1.1, f"sound {total / seconds}")
            need(abs(float(s.duration * s.time_base) - seconds) < .1, f"sound of {float(s.duration * s.time_base)} for {seconds}")
    with av.open(str(path)) as f:
        need(not next(f.decode(video=0)).interlaced_frame, "interlaced")
    return out


def nals(sample):
    at = 0
    while at + 5 < len(sample):
        yield sample[at + 4] >> 1 & 63
        at += 4 + int.from_bytes(sample[at:at + 4], "big")


class PaceTest(SimpleTestCase):
    def facts(self, **more):
        return {"size": [1080, 1920], "seconds": 10, "rate": 30, "hdr": False, "log": "", "bits": 8, "sound": True, "slow": False, **more}

    def test_rates_stay_as_shot_and_only_slow_motion_slows_down(self):
        for rate, slow, meant, want in ((23.976, None, False, (23.976, 1)), (25, None, False, (25, 1)), (29.97, None, False, (29.97, 1)), (29.1, None, False, (30, 1)), (59.94, None, False, (59.94, 1)), (50, None, False, (50, 1)),
                                        (120, None, False, (60, 1)), (240, None, False, (60, 1)), (240, None, True, (30, 8)), (240, False, True, (60, 1)), (120, True, False, (30, 4)), (100, None, False, (50, 1)), (100, True, False, (25, 4)),
                                        (12, None, False, (24, 1)), (60, True, False, (60, 1))):
            got = clips.pace(self.facts(rate=rate, slow=meant), slow)
            np.testing.assert_allclose([float(v) for v in got], want, rtol=1e-3, err_msg=str((rate, slow, meant)))

    def test_long_clips_are_cut_without_a_gap(self):
        for seconds, n in ((60, 1), (60.01, 1), (61, 2), (120, 2), (185, 4)):
            found = clips.pieces(self.facts(seconds=seconds, rate=29.97), "story")
            self.assertEqual((len(found), found[0][0], found[-1][1]), (n, 0, seconds))
            self.assertTrue(all(a[1] == b[0] for a, b in zip(found, found[1:])))
            self.assertLessEqual(max(b - a for a, b in found), 60.03)
        self.assertEqual(len(clips.pieces(self.facts(seconds=600), "reel")), 1)

    def test_lengths_that_dont_fit_are_said(self):
        self.assertEqual(clips.warnings(self.facts()), [])
        self.assertIn("under 3 seconds", clips.warnings(self.facts(seconds=2))[0])
        self.assertEqual(clips.warnings(self.facts(seconds=2, rate=240, slow=True)), [])
        self.assertIn("2 stories", clips.warnings(self.facts(seconds=90))[0])
        self.assertIn("over 15 minutes", clips.warnings(self.facts(seconds=901))[0])

    def test_bits_follow_the_length(self):
        self.assertEqual(clips.bits("story", 10, True), clips.bits("reel", 10, True))
        for target, seconds in (("story", 60), ("reel", 900)):
            self.assertLess((clips.bits(target, seconds, True) + platforms.SOUND_RATE) * seconds / 8, platforms.LIMITS[target].video_bytes)

    def test_never_enlarged(self):
        self.assertEqual(platforms.photo_size("feed", 4000, 5000), (1440, 1800))
        self.assertEqual(platforms.photo_size("feed", 480, 600), (480, 600))
        self.assertEqual(platforms.video_size("reel", 1215, 2160), (1080, 1920))
        self.assertEqual(platforms.video_size("reel", 607, 1080), (606, 1080))


class ShareTest(SimpleTestCase):
    """Small clips of each kind, through the encoder this computer has."""
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def share(self, p, target="story", crop=None, piece=None, slow=None, hdr=True, look=None, around=None):
        facts = ffmpeg.Video(p).about()
        crop = crop or instagram.crop_box(*facts["size"], (9, 16), [])[0]
        out = self.root / "out.mov"
        said = ffmpeg.share(p, out, clips.job(facts, target, crop, piece, slow, hdr, look, around))
        self.assertEqual([x for x in broken_limits(out, target) if not (x.endswith("seconds") and facts["seconds"] < 3)], [], p.name)
        with av.open(str(out)) as f:
            frame = next(f.decode(video=0))
            return frame, len([x for x in f.demux(video=0) if x.size]) + 0, said, float(f.streams.video[0].average_rate)

    def test_every_kind_keeps_the_limits(self):
        phone = {"color": (9, 18, 9), "tag": "hvc1"}
        for name, how, want in (("hdr.mov", {"codec": "libx265", "pixels": "yuv420p10le", "portrait": True, "sound": "aac", **phone}, ("yuv420p10le", 18)), ("silent.mp4", {}, ("yuv420p", 1)),
                                ("wide.mp4", {"size": (960, 540), "rate": 60, "sound": "aac"}, ("yuv420p", 1)), ("square.mp4", {"size": (600, 600), "rate": 25}, ("yuv420p", 1)), ("web.webm", {"codec": "libvpx-vp9", "sound": "libopus"}, ("yuv420p", 1))):
            frame, _, _, _ = self.share(samples.clip(self.root / name, seconds=3, **how))
            self.assertEqual((frame.format.name, int(frame.color_trc)), want, name)

    def test_hdr_can_be_plain(self):
        p = samples.clip(self.root / "a.mov", "libx265", "yuv420p10le", color=(9, 18, 9), tag="hvc1", seconds=1, frame=samples.bars([.5, .75]))
        frame, *_ = self.share(p, hdr=False, crop=(0, 0, 640, 480))
        self.assertEqual((int(frame.color_trc), int(frame.color_primaries)), (1, 1))
        kept, *_ = self.share(p, crop=(0, 0, 640, 480))
        # The very values of the clip, give or take the encoding.
        np.testing.assert_allclose([kept.reformat(format="gray16le", dst_color_range=2).to_ndarray()[240, x] / 65535 for x in (160, 480)], [.5, .75], atol=.02)

    def test_the_crop_is_of_the_picture_as_its_shown(self):
        p = samples.clip(self.root / "a.mov", portrait=True, seconds=1)
        whole, *_ = self.share(p, crop=(0, 0, 480, 640))
        turned = [CORNERS[2], CORNERS[0], CORNERS[3], CORNERS[1]]
        near(self, seen(whole.to_image()), turned, 14)
        corner, *_ = self.share(p, crop=(240, 320, 480, 640))
        self.assertEqual((corner.width, corner.height), (240, 320))
        near(self, seen(corner.to_image()), [CORNERS[1]] * 4, 14)

    def test_all_of_it_shows_with_its_color_around(self):
        p = samples.clip(self.root / "a.mp4", size=(960, 540), seconds=1)
        frame, *_ = self.share(p, crop=(0, 0, 960, 540), around="#5a2a10")
        self.assertEqual((frame.width, frame.height), (720, 1280))
        im = frame.to_image()
        near(self, seen(im.crop((0, 438, 720, 842))), CORNERS, 14)
        near(self, [im.getpixel((360, y)) for y in (200, 1100)], [(90, 42, 16)] * 2, 6)
        for transfer in (18, 16):
            p = samples.clip(self.root / "b.mov", "libx265", "yuv420p10le", color=(9, transfer, 9), tag="hvc1", seconds=1)
            for hdr in (True, False):
                frame, *_ = self.share(p, crop=(0, 0, 640, 480), around="#203a55", hdr=hdr)
                self.assertEqual(int(frame.color_trc), transfer if hdr else 1)
                got = frame.reformat(format="rgb48le").to_ndarray()[40:42, 300:302]
                # In HDR its values are others, but it looks the same.
                near(self, color.to_normal(got, 9, transfer)[0, 0] if hdr else got[0, 0] >> 8, (32, 58, 85), 7)

    def test_slow_motion_and_steady_rates(self):
        fast = samples.clip(self.root / "a.mov", rate=240, seconds=1, sound="aac")
        for slow, frames, rate, sound in ((None, 60, 60, True), (True, 240, 30, False)):
            _, n, _, got = self.share(fast, slow=slow)
            self.assertAlmostEqual(n, frames, delta=1)
            self.assertAlmostEqual(got, rate, 2)
            with av.open(str(self.root / "out.mov")) as f:
                self.assertEqual(bool(f.streams.audio), sound)

    def test_a_phone_that_meant_slow_motion(self):
        p = samples.clip(self.root / "a.mp4", rate=240, seconds=1)
        for said, slow in (({}, False), ({"com.apple.quicktime.full-frame-rate-playback-intent": "0"}, True), ({"com.apple.quicktime.full-frame-rate-playback-intent": "1"}, False), ({"com.android.capture.fps": "240.0"}, True)):
            v = ffmpeg.Video(p)
            with mock.patch.object(ffmpeg.Video, "file", mock.Mock(wraps=v.file, metadata=said, streams=v.file.streams, duration=v.file.duration), create=True):
                v.__dict__.pop("file")
                self.assertEqual(v.about()["slow"], slow, said)

    def test_pieces_fit_together(self):
        """Every frame is in exactly one of them. Each has its own brightness, so it can be told which it is."""
        p = self.root / "a.mkv"
        with av.open(str(p), "w") as out:
            s = out.add_stream("libx264", rate=30)
            s.codec_context.width, s.codec_context.height, s.codec_context.pix_fmt, s.codec_context.options = 180, 320, "yuv420p", {"crf": "5"}
            for i in range(240):
                f = av.VideoFrame.from_ndarray(np.full((320, 180, 3), 10 + i, np.uint8), format="rgb24")
                f.pts = i
                out.mux(s.encode(f))
            out.mux(s.encode())
        facts, seen_ = ffmpeg.Video(p).about(), []
        with mock.patch.object(platforms.LIMITS["story"], "longest", 4):
            found = clips.pieces(facts, "story")
            for piece in found:
                ffmpeg.share(p, self.root / "b.mov", clips.job(facts, "story", (0, 0, 180, 320), piece))
                with av.open(str(self.root / "b.mov")) as f:
                    seen_ += [round(float(x.to_ndarray(format="rgb24").mean())) for x in f.decode(video=0)]
        self.assertEqual((len(found), len(seen_)), (2, 240))
        # Close to its own brightness, and always a little brighter than the one before: none is missing, twice or in another place.
        self.assertLessEqual(np.abs(np.array(seen_) - np.arange(10, 250)).max(), 4)
        self.assertGreater(np.diff(np.convolve(seen_, np.ones(4) / 4, "valid")).min(), 0)

    def test_sound_is_as_loud_as_usual_and_never_clips(self):
        for volume, target in ((.02, "louder"), (.9, "quieter")):
            p = self.root / "a.mp4"
            samples.clip(p, seconds=4, sound="aac")
            quiet_ = self.root / "b.mov"
            with av.open(str(p)) as a, av.open(str(quiet_), "w") as b:
                v, s = b.add_stream_from_template(a.streams.video[0]), b.add_stream("pcm_f32le", rate=48000)
                s.codec_context.layout = "stereo"
                n = 0
                for packet in a.demux(a.streams.video[0]):
                    if packet.size:
                        packet.stream = v
                        b.mux(packet)
                for i in range(188):
                    t = np.arange(n, n + 1024) / 48000
                    n += 1024
                    f = av.AudioFrame.from_ndarray(np.repeat((volume * np.sin(2 * np.pi * 997 * t)).astype(np.float32)[None], 2, 0), format="fltp", layout="stereo")
                    f.sample_rate, f.pts = 48000, i * 1024
                    b.mux(s.encode(f))
                b.mux(s.encode())
            # A tone at 997 Hz on both sides is as loud as its level, by how the standard is made.
            loud, peak = ffmpeg.loudness(quiet_)
            self.assertAlmostEqual(loud, 20 * np.log10(volume), delta=.1)
            self.assertAlmostEqual(peak, 20 * np.log10(volume), delta=.1)
            _, _, said, _ = self.share(quiet_)
            after, top = ffmpeg.loudness(self.root / "out.mov")
            self.assertAlmostEqual(after, -14 if target == "quieter" else loud + ffmpeg.MOST_GAIN, delta=.7)
            self.assertLess(top, -.5)


class PhotoTest(SimpleTestCase):
    def test_light_is_kept_and_grays_dont_move(self):
        from PIL import Image
        dots = np.zeros((1600, 1280, 3), np.uint8)
        dots[::4, ::4] = 255
        small = export.photo(Image.fromarray(dots).resize((2560, 3200), Image.Resampling.NEAREST), (0, 0, 2560, 3200), "feed")
        # A sixteenth of the light. Mixing stored values would leave a tenth of that, and sharpening adds a little to a pattern as hard as this.
        self.assertAlmostEqual(float(export.LIGHT[np.asarray(small)].mean()), 1 / 16, delta=.025)
        flat = Image.new("RGB", (3000, 4000), (119, 119, 119))
        self.assertEqual(export.photo(flat, (0, 0, 3000, 3750), "feed").getcolors(), [(1440 * 1800, (119, 119, 119))])
        own = Image.fromarray(np.random.default_rng(1).integers(0, 255, (500, 400, 3), np.uint8))
        self.assertEqual(export.photo(own, (0, 0, 400, 500), "feed").tobytes(), own.tobytes())

    def test_the_best_jpeg_that_fits(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as temp:
            for picture, best in ((Image.new("RGB", (1440, 2560), "teal"), True), (Image.fromarray(np.random.default_rng(1).integers(0, 255, (2560, 1440, 3), np.uint8)), False)):
                out = Path(temp) / "a.jpg"
                quality = export.save(picture, out, "story")
                self.assertEqual(quality == 100, best)
                self.assertLessEqual(out.stat().st_size, 8_000_000)


class FinishTest(SorterTest):
    def setUp(self):
        super().setUp()
        self.base = files.photo_dir(self.trip)

    def bring(self, *names, **how):
        for name in names:
            (self.root / "in").mkdir(exist_ok=True)
            samples.clip(self.root / "in" / name, **{"seconds": 4, "sound": "aac", **how})
        self.bring_in(Source.FOLDER, self.root / "in", analyze=False)
        analysis.analyze(self.trip, quiet)
        self.vote(["share"] * self.trip.media.count())

    def finish(self, **how):
        result = finish.finish(Trip.objects.get(), quiet, **how)
        self.assertEqual(result["problems"], [])
        return {str(p.relative_to(self.base / "Share")): files.hash_file(p) for p in (self.base / "Share").rglob("*") if p.is_file()}

    def test_reels_and_stories(self):
        self.bring("a.mov", place=b"+1.5-2.5/")
        with mock.patch("media.making.video.share", side_effect=making.video.share) as shared:
            made = self.finish()
        # One encoding is enough for both, because it's short.
        self.assertEqual((set(made), len(set(made.values())), shared.call_count), ({"Reels/a.mov", "Stories/a.mov"}, 1, 1))
        for folder, target in (("Reels", "reel"), ("Stories", "story")):
            self.assertEqual(broken_limits(self.base / "Share" / folder / "a.mov", target), [])
        self.assertNotIn(b"+1.5", (self.base / "Share/Reels/a.mov").read_bytes())

    def test_a_video_goes_only_where_the_owner_wants_it(self):
        self.bring("b.mov", seconds=1)
        self.bring("a.mov", seconds=2)
        a, b = self.trip.media.order_by("filename").values_list("id", flat=True)
        arrange.pick(self.trip, "feed", 0, [a])
        arrange.pick(self.trip, "story", 1, [b])
        plan = finish.for_instagram(Trip.objects.get())
        self.assertEqual((plan["counts"], len(plan["clips"])), ({"feed": 0, "reels": 1, "stories": 1}, 2))
        self.assertEqual(set(self.finish()), {"Reels/a.mov", "Stories/b.mov"})
        self.assertEqual(finish.for_instagram(Trip.objects.get())["changed"], 0)
        arrange.pick(self.trip, "story", 2, [])
        self.assertEqual(set(self.finish()), {"Reels/a.mov"})

    def test_long_ones_become_several_stories(self):
        self.bring("a.mov")
        with mock.patch.object(platforms.LIMITS["story"], "longest", 3):
            self.assertEqual(set(self.finish()), {"Reels/a.mov", "Stories/a-1.mov", "Stories/a-2.mov"})

    def test_finishing_again_only_makes_what_changed_and_keeps_edits(self):
        self.bring("b.mov", rate=120, seconds=3)
        self.bring("a.mov", rate=120)
        self.finish()
        (self.base / "Share/Stories/b.mov").write_bytes(b"graded in Resolve")
        edited = files.hash_file(self.base / "Share/Stories/b.mov")
        with mock.patch("media.making.video.share", side_effect=making.video.share) as shared:
            again = self.finish()
            self.assertEqual((shared.call_count, again["Stories/b.mov"]), (0, edited))
            plan = finish.for_instagram(Trip.objects.get())
            self.assertEqual((plan["changed"], [(c["fast"], c["slow"]) for c in plan["clips"]]), (0, [(True, False)] * 2))
            Media.objects.filter(filename="a.mov").update(slow=True)
            self.assertEqual(finish.for_instagram(Trip.objects.get())["changed"], 1)
            slowed = self.finish()
        self.assertEqual({n for n in again if again[n] != slowed[n]}, {"Reels/a.mov", "Stories/a.mov"})
        self.assertEqual(slowed["Stories/b.mov"], edited)

    def test_hdr_is_the_owners_choice_and_stays_chosen(self):
        self.bring("a.mov", codec="libx265", pixels="yuv420p10le", color=(9, 18, 9), tag="hvc1")

        def kind():
            with av.open(str(self.base / "Share/Reels/a.mov")) as f:
                return int(next(f.decode(video=0)).color_trc)
        self.finish()
        self.assertEqual(kind(), 18)
        self.assertEqual(finish.for_instagram(Trip.objects.get(), hdr=False)["changed"], 1)
        self.finish(hdr=False)
        self.finish()
        self.assertEqual((kind(), finish.for_instagram(Trip.objects.get())["hdr"]), (1, False))
        # With a look it's never HDR.
        cube = self.root / "Hill_Rec709_G24.cube"
        cube.write_bytes(text(table(film)))
        looks.choose(self.trip, looks.add(cube), 100)
        self.finish(hdr=True)
        self.assertEqual((kind(), finish.for_instagram(Trip.objects.get())["clips"][0]["can_hdr"], Lut.objects.count()), (1, False, 1))

    def test_a_log_video_gets_its_colors(self):
        self.bring("a.mov", codec="prores_ks", pixels="yuv422p10le", color=(9, 2, 9), log=APPLE, frame=samples.bars([.488] * 2))
        self.finish()
        with av.open(str(self.base / "Share/Reels/a.mov")) as f:
            near(self, samples.grays(next(f.decode(video=0)).to_image(), 2), [118] * 2, 8)

    def test_what_will_be_made_is_said_first(self):
        self.bring("a.mov", seconds=2)
        self.sign_in()
        said = self.client.get(f"/api/trips/{self.trip.id}/instagram").json()
        self.assertEqual((said["hdr"], said["photos"], said["feed"], said["clips"][0]["size"], said["clips"][0]["says"]), (True, 0, [1440, 1800], [270, 480], ["is under 3 seconds, too short for Instagram"]))
        self.assertEqual(self.post(f"/api/trips/{self.trip.id}/instagram", {"id": said["clips"][0]["id"], "slow": "x"}).status_code, 400)
        self.assertEqual(self.post(f"/api/trips/{self.trip.id}/finish", {"hdr": "x"}).status_code, 400)

    def corner(self, path):
        """The colors a file shows in its corners."""
        with av.open(str(self.base / "Share" / path)) as f:
            return seen(next(f.decode(video=0)).to_image())

    def test_the_owners_crop_is_in_the_reel_and_the_story(self):
        self.bring("a.mov", size=(960, 540))
        self.bring("b.mov", size=(960, 540), rate=25)
        a, b = Media.objects.order_by("filename")
        self.finish()
        self.assertEqual(finish.for_instagram(Trip.objects.get())["changed"], 0)
        # A narrow part on the left for the reel, and one on the lower right for the story. The other one shows whole.
        arrange.crop(self.trip, a.id, "feed", {"x": .2, "y": .5, "z": 1, "o": 1})
        arrange.crop(self.trip, a.id, "story", {"x": .8, "y": .8, "z": 2, "o": 1})
        arrange.crop(self.trip, b.id, "story", {"whole": True})
        self.assertEqual((finish.for_instagram(Trip.objects.get())["changed"], arrange.changed(Trip.objects.get())), (2, True))
        with mock.patch("media.making.video.share", side_effect=making.video.share) as shared:
            self.finish()
            # The reel of the second one didn't change.
            self.assertEqual(shared.call_count, 3)
            self.finish()
            self.assertEqual(shared.call_count, 3)
        near(self, self.corner("Reels/a.mov"), [CORNERS[0], CORNERS[0], CORNERS[2], CORNERS[2]], 14)
        near(self, self.corner("Stories/a.mov"), [CORNERS[3]] * 4, 14)
        near(self, self.corner("Stories/b.mov")[0], list(bytes.fromhex(instagram.around(b.color)[1:])), 8)
        for folder, target in (("Reels", "reel"), ("Stories", "story")):
            for name in ("a", "b"):
                self.assertEqual(broken_limits(self.base / "Share" / folder / f"{name}.mov", target), [])
        self.assertEqual((finish.for_instagram(Trip.objects.get())["changed"], arrange.changed(Trip.objects.get())), (0, False))

    def test_a_long_one_in_an_order_and_an_edited_reel(self):
        self.bring("a.mov")
        self.bring("b.mov", rate=25)
        a, b = (m.id for m in Media.objects.order_by("filename"))
        one = {"layout": "", "lines": None, "gap": True}

        def order(*ids):
            seen_ = Arrangement.objects.first()
            arrange.order(self.trip, seen_.revision if seen_ else 0, posts=[[i] for i in ids], stories=[{"photos": [i], **one} for i in ids])
        with mock.patch.object(platforms.LIMITS["story"], "longest", 3), mock.patch("media.making.video.share", side_effect=making.video.share) as shared:
            order(b, a)
            self.assertEqual(set(self.finish()), {"Reels/01 b.mov", "Reels/02 a.mov", "Stories/01 b-1.mov", "Stories/01 b-2.mov", "Stories/02 a-1.mov", "Stories/02 a-2.mov"})
            made = shared.call_count
            (self.base / "Share/Reels/01 b.mov").write_bytes(b"graded in Resolve")
            (self.base / "Share/Stories/01 b-2.mov").write_bytes(b"shorter")
            order(a, b)
            again = self.finish()
            # Every piece follows its story, also those that were edited, and nothing is encoded again.
            self.assertEqual(set(again), {"Reels/a.mov", "Reels/b.mov", "Stories/a-1.mov", "Stories/a-2.mov", "Stories/b-1.mov", "Stories/b-2.mov"})
            self.assertEqual(((self.base / "Share/Reels/b.mov").read_bytes(), (self.base / "Share/Stories/b-2.mov").read_bytes()), (b"graded in Resolve", b"shorter"))
            self.assertEqual(shared.call_count, made)
            # Stopped anywhere, neither is lost or there twice, and the next time everything is right.
            order(b, a)
            for step in range(1, 9):
                with mock.patch("media.finish.files.give_name", side_effect=self.stopping(step)), self.assertRaises(KeyboardInterrupt):
                    finish.finish(Trip.objects.get(), quiet)
                kept = [p.read_bytes() for p in self.base.rglob("*.mov")]
                self.assertEqual((kept.count(b"graded in Resolve"), kept.count(b"shorter")), (1, 1), step)
            self.assertEqual(set(self.finish()), {"Reels/01 b.mov", "Reels/02 a.mov", "Stories/01 b-1.mov", "Stories/01 b-2.mov", "Stories/02 a-1.mov", "Stories/02 a-2.mov"})
            self.assertEqual((self.base / "Share/Reels/01 b.mov").read_bytes(), b"graded in Resolve")
        kept = undo.undo_last(Trip.objects.get())["kept_edited"]
        self.assertEqual({p.read_bytes() for p in (self.base / "Share").rglob("*.mov")}, {b"graded in Resolve", b"shorter"})
        self.assertEqual(kept, [])

    def stopping(self, step):
        """Names files as usual, until the app is closed right before this one."""
        real, seen_ = files.give_name, []

        def give(temp, path):
            seen_.append(path)
            if len(seen_) == step:
                raise KeyboardInterrupt
            return real(temp, path)
        return give

    def test_the_preview_gets_a_small_hdr_copy(self):
        self.bring("a.mov", codec="libx265", pixels="yuv420p10le", color=(9, 18, 9), tag="hvc1", place=b"+1.5-2.5/")
        self.bring("b.mov")
        a, b = Media.objects.order_by("filename")
        self.sign_in()
        answer = self.client.get(f"/files/{a.id}/hdr")
        data = b"".join(answer.streaming_content)
        (self.root / "got.mov").write_bytes(data)
        with av.open(str(self.root / "got.mov")) as f:
            frame = next(f.decode(video=0))
            self.assertEqual((int(frame.color_trc), frame.width, frame.height, answer["Content-Type"]), (18, 640, 480, "video/mp4"))
        self.assertNotIn(b"+1.5", data)
        self.assertEqual(self.client.get(f"/files/{b.id}/hdr").status_code, 404)
        # With a look its copies are plain, so the preview is too.
        cube = self.root / "Hill_Rec709_G24.cube"
        cube.write_bytes(text(table(film)))
        looks.choose(self.trip, looks.add(cube), 100)
        self.assertEqual(self.client.get(f"/files/{a.id}/hdr").status_code, 404)
