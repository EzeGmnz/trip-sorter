import base64
import json
import shutil
import subprocess
from pathlib import Path
from unittest import mock, skipUnless

import numpy as np
from django.test import override_settings
from PIL import Image

from media import helper
from media.auth import UserError
from media.models import Source
from media.system import linux

from .base import SorterTest, picture, write_jpeg

WITH_VIDEO = skipUnless(shutil.which("ffmpeg"), "FFmpeg isn't installed here. The Docker image has it")


def ask(*args, lines=()):
    return list(linux.stream(*args, lines=lines))


class LinuxTest(SorterTest):
    """The Linux side of `system`. Most of it also runs on a Mac."""

    def test_the_helper_asks_linux_anywhere_but_on_a_mac(self):
        with mock.patch("media.system.MAC", False), mock.patch("media.system.stream", linux.stream, create=True), mock.patch("media.helper.subprocess.Popen") as mac:
            self.assertEqual(helper.run("places", lines=["1\t2", "3\t4"]), [{"key": 0, "name": ""}, {"key": 1, "name": ""}])
            self.assertEqual(helper.run("camera-list"), [{"cameras": []}])
        mac.assert_not_called()

    def test_nothing_is_deleted_without_a_trash_or_a_camera(self):
        kept = write_jpeg(self.root / "kept.jpg")
        for command in (["trash"], ["camera-fetch", "x", "/tmp"], ["camera-check", "x", "/tmp"], ["camera-free", "x", "/tmp"], ["something-new"]):
            with self.assertRaises(UserError):
                ask(*command, lines=[str(kept)])
        self.assertTrue(kept.exists())

    def test_only_the_inbox_can_be_imported_from(self):
        inbox, other = self.root / "inbox", self.root / "inbox-not"
        write_jpeg(inbox / "day" / "a.jpg")
        write_jpeg(other / "b.jpg")
        (inbox / "way-out").symlink_to(other)
        self.sign_in()
        url = f"/api/trips/{self.trip.id}/import"
        with override_settings(INBOX=inbox), mock.patch("media.system.may_import", linux.may_import), mock.patch("media.system.choose", linux.choose):
            self.assertEqual(self.post("/api/choose").json(), {"path": str(inbox)})
            for bad in (other, inbox / ".." / "inbox-not", inbox / "way-out", "/etc"):
                self.assertEqual(self.post(url, {"kind": Source.FOLDER, "location": str(bad)}).status_code, 400)
            self.assertEqual(self.post(url, {"kind": Source.FOLDER, "location": str(inbox / "day")}).status_code, 200)
        with override_settings(INBOX=None):
            self.assertFalse(linux.may_import("/"))
            with self.assertRaisesMessage(UserError, "SORTER_INBOX"):
                linux.choose("folder")

    def test_vision_answers_like_the_mac(self):
        a, near, far = (self.root / f"{n}.jpg" for n in ("a", "near", "far"))
        picture(1).save(a)
        picture(1, blur=2).save(near)
        picture(2).save(far)
        (self.root / "bad.jpg").write_bytes(b"no")
        out = ask("vision", lines=[f"0\t{a}", f"7\t{near}", f"1\t{far}", f"1\t{self.root / 'bad.jpg'}"])
        self.assertEqual([set(o["faces"]) for o in out], [{"1", "8", "6"}, {"7"}, {"1"}, set()])
        self.assertEqual(out[0]["path"], str(a))
        self.assertNotIn("print", out[3])
        prints = [np.frombuffer(base64.b64decode(o["print"]), np.float32) for o in out[:3]]
        self.assertLess(np.linalg.norm(prints[0] - prints[1]), .2)
        self.assertGreater(np.linalg.norm(prints[0] - prints[2]), 1)

    def test_finding_people_gets_an_answer_for_every_photo(self):
        self.assertEqual(ask("faces", lines=["/a.jpg", "/b.jpg"]), [{"path": "/a.jpg", "faces": []}, {"path": "/b.jpg", "faces": []}])

    def test_a_flat_picture_has_a_fingerprint(self):
        self.assertFalse(np.isnan(np.frombuffer(linux.fingerprint(Image.new("RGB", (90, 60), "gray")), np.float32)).any())

    def test_times_without_a_zone_say_so(self):
        self.assertEqual(linux.created({"creation_time": "2026-05-01T10:00:00.000000Z"}), "2026-05-01T10:00:00Z")
        self.assertEqual(linux.created({"creation_time": "2026-05-01T10:00:00.000000Z", "com.apple.quicktime.creationdate": "2026-05-01T12:00:00+0200"}), "2026-05-01T12:00:00+0200")
        self.assertEqual(linux.created({}), "")

    def test_video_without_ffmpeg_says_so(self):
        with mock.patch("media.system.linux.subprocess.run", side_effect=FileNotFoundError), self.assertRaisesMessage(UserError, "isn't installed"):
            ask("video", "/a.mov", "/tmp", 6)


@WITH_VIDEO
class LinuxVideoTest(SorterTest):
    def clip(self, name="a.mov", *more, size="640x360"):
        """A made-up clip: 2 seconds at 10 frames a second, each frame lighter than the one before."""
        out = self.root / name
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=black:s={size}:r=10:d=2,format=yuv420p,geq=lum='16+N*10':cb=128:cr=128", "-f", "lavfi",
                        "-i", "sine=duration=2", "-c:v", "libx264", "-qp", "0", "-c:a", "aac", "-metadata", "location=+10.5-020.25/", "-metadata", "creation_time=2026-05-01T10:00:00Z",
                        "-movflags", "use_metadata_tags", "-metadata", "com.apple.quicktime.content.identifier=ABC", *more, str(out)], check=True)
        return out

    def turned(self):
        plain, out = self.clip(), self.root / "turned.mov"
        subprocess.run(["ffmpeg", "-v", "error", "-display_rotation", "90", "-i", str(plain), "-c", "copy", str(out)], check=True)
        return out

    def light(self, path):
        with Image.open(path) as im:
            return float(np.asarray(im.convert("L")).mean())

    def test_a_video_is_read_and_can_be_played(self):
        out = ask("video", self.clip(), self.root, 6)[0]
        self.assertEqual((out["width"], out["height"], out["created"], out["live_id"]), (640, 360, "2026-05-01T10:00:00Z", "ABC"))
        self.assertRegex(out["location"], r"^\+10\.50*-020\.250*/$")
        self.assertAlmostEqual(out["duration"], 2, delta=.1)
        lights = [self.light(p) for p in out["frames"]]
        self.assertEqual((len(lights), lights), (6, sorted(lights)))
        play = json.loads(subprocess.run(["ffprobe", "-v", "error", "-of", "json", "-show_format", "-show_streams", str(self.root / "play.mp4")], capture_output=True).stdout)
        self.assertEqual({s["codec_name"] for s in play["streams"]}, {"h264", "aac"})
        self.assertNotIn("location", play["format"].get("tags", {}))

    def test_a_turned_video_shows_upright(self):
        out = ask("video", self.turned(), self.root, 1)[0]
        self.assertEqual((out["width"], out["height"]), (360, 640))
        with Image.open(out["frames"][0]) as im:
            self.assertEqual(im.size, (360, 640))

    def test_the_picked_frame_is_the_one_that_was_shown(self):
        path = self.clip()
        listed = ask("moments", path, self.root, 30)[0]
        # Twenty frames for thirty places to look.
        self.assertEqual(len(listed["at"]), 20)
        for i in (0, 7, 19):
            ask("moment", path, self.root / "one.png", listed["at"][i])
            self.assertAlmostEqual(self.light(self.root / "one.png"), self.light(self.root / f"moment-{i}.jpg"), delta=2)
            with Image.open(self.root / "one.png") as im:
                self.assertEqual(im.size, (640, 360))

    def test_a_shared_video_leaves_out_the_place(self):
        out = self.root / "shared.mov"
        ask("video-share", self.turned(), out)
        said = subprocess.run(["ffprobe", "-v", "error", "-of", "json", "-show_format", "-show_streams", str(out)], capture_output=True).stdout.decode()
        for private in ("10.5", "2026-05-01", "ABC"):
            self.assertNotIn(private, said)
        self.assertIn('"rotation": 90', said)
        self.assertNotIn(b"+10.5-020.25", Path(out).read_bytes())

    def test_a_broken_video_is_a_clear_error(self):
        (self.root / "bad.mov").write_bytes(b"nothing")
        with self.assertRaisesMessage(UserError, "can't be read"):
            ask("video", self.root / "bad.mov", self.root, 6)
