import subprocess
import tempfile
from pathlib import Path
from unittest import mock, skipUnless

from django.test import SimpleTestCase

from media import helper, system
from media.auth import UserError

from . import samples


@skipUnless(system.MAC, "The helper is only for a Mac")
class HelperTest(SimpleTestCase):
    def test_compiles_and_reports_bad_input(self):
        helper.build()
        self.assertTrue(helper.BINARY.exists())
        out = subprocess.run([helper.BINARY, "video", "/nope.mov", "/tmp", "2"], capture_output=True, text=True)
        self.assertIn("error", out.stdout)
        self.assertEqual(out.returncode, 1)

    def test_one_from_another_version_is_compiled_again(self):
        """The data folder of an older copy of the app can hold a helper that's newer than this source, and knows less."""
        with tempfile.TemporaryDirectory() as d:
            old = Path(d) / "helper"
            old.write_text("#!/bin/sh\n")
            with mock.patch.object(helper, "BINARY", old), mock.patch("media.helper.subprocess.run", side_effect=self.compile) as run:
                for _ in range(2):
                    helper.build()
                self.assertEqual((run.call_count, old.read_text()), (1, "new"))

    def test_what_looks_like_one_file_in_finder(self):
        with tempfile.TemporaryDirectory() as d:
            inside, plain = Path(d) / "Mine.photoslibrary/originals/A", Path(d) / "2026.05 Lisbon"
            inside.mkdir(parents=True)
            plain.mkdir()
            said = {out["key"]: out["inside"] for out in helper.run("packages", lines=map(str, (inside, plain, Path(d) / "gone")))}
        self.assertEqual(said, {str(inside): True, str(plain): False, str(Path(d) / "gone"): True})

    def test_a_conversation(self):
        """What `camera-free` needs: it's given a list first, and then waits for an answer to each thing it says."""
        with tempfile.TemporaryDirectory() as d:
            other = Path(d) / "helper"
            other.write_text("""#!/bin/sh
while read -r line && [ -n "$line" ]; do echo "{\\"key\\": \\"$line\\"}"; done
echo '{"key": "a", "path": "/a"}'; read answer; echo "{\\"key\\": \\"a\\", \\"heard\\": \\"$answer\\"}"
echo '{"error": "The camera was disconnected"}'; exit 1
""")
            other.chmod(0o755)
            heard = []
            with mock.patch.object(helper, "BINARY", other), mock.patch("media.helper.build"), self.assertRaisesMessage(UserError, "disconnected"):
                for out, answer in helper.talk("camera-free", lines=["one", "two"]):
                    heard.append(out)
                    if "path" in out:
                        answer("delete")
        self.assertEqual(heard, [{"key": "one"}, {"key": "two"}, {"key": "a", "path": "/a"}, {"key": "a", "heard": "delete"}])

    def compile(self, command, **how):
        Path(command[-1]).write_text("new")
        return subprocess.CompletedProcess(command, 0)

    def test_a_place_that_cant_be_read_has_no_name(self):
        self.assertEqual(helper.run("places", lines=["nowhere"]), [{"key": 0, "name": "", "area": "", "sight": ""}])

    def test_a_map_needs_real_places(self):
        """Nothing here asks Apple for a map, so the tests also pass without a connection."""
        for lines, words in (([], "no place"), (["95\t20"], "isn't a place"), (["nowhere"], "isn't a place")):
            with self.assertRaisesMessage(UserError, words):
                helper.run("map", "/nope.jpg", 400, 300, lines=lines)

    def test_vision_reads_an_image(self):
        from .base import picture
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.jpg"
            picture(1).save(p)
            out = helper.run("vision", lines=[f"0\t{p}"])[0]
            known = helper.run("vision", lines=[f"7\t{p}"])[0]
        self.assertEqual(set(out["faces"]), {"1", "8", "6"})
        self.assertEqual((known["path"], set(known["faces"])), (str(p), {"7"}))
        self.assertGreater(len(out["print"]), 1000)
        self.assertEqual(known["print"], out["print"])

    def test_faces_are_looked_for_in_every_file_it_can_open(self):
        from .base import picture
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.jpg"
            picture(1).save(p)
            out = helper.run("faces", lines=[p, f"{d}/nope.jpg"])
        self.assertEqual({o["path"]: o["faces"] for o in out}, {str(p): [], f"{d}/nope.jpg": []})

    def test_a_small_copy_doesnt_say_where_a_video_was_made(self):
        """Anyone who sorts can save it, and only the owner may know where that was."""
        with tempfile.TemporaryDirectory() as d:
            for name in ("a.mov", "a.mp4"):
                p = samples.clip(Path(d) / name, place=b"+10.5000-020.2500/")
                self.assertEqual(helper.run("video", p, d, 1)[-1]["location"], "+10.5000-020.2500/")
                copy = (Path(d) / "play.mp4").read_bytes()
                self.assertEqual([mark for mark in (b"+10.5", b"\xa9xyz", b"loci") if mark in copy], [], name)

    def test_a_video_cant_show_another_file(self):
        """A movie can say that its picture is in another file. One that's sent here could then show any video on this Mac."""
        with tempfile.TemporaryDirectory() as d:
            private = samples.clip(Path(d) / "private.mov")
            p = samples.elsewhere(Path(d) / "sent.mov", private)
            self.assertLess(p.stat().st_size, 3000)
            for command in (("video", p, d, 1), ("video-share", p, f"{d}/share.mov"), ("video-convert", p, f"{d}/copy.mp4", "full"), ("moments", p, d, 1)):
                with self.subTest(command[0]):
                    try:
                        out = helper.run(*command)[-1]
                    except UserError:
                        out = {}
                    self.assertFalse(out.get("frames") or out.get("proxy") or out.get("ok") or out.get("at"), out)
