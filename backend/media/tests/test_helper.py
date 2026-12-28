import subprocess
from pathlib import Path

from django.test import SimpleTestCase

from media import helper


class HelperTest(SimpleTestCase):
    def test_compiles_and_reports_bad_input(self):
        helper.build()
        self.assertTrue(helper.BINARY.exists())
        out = subprocess.run([helper.BINARY, "video", "/nope.mov", "/tmp", "2"], capture_output=True, text=True)
        self.assertIn("error", out.stdout)
        self.assertEqual(out.returncode, 1)

    def test_vision_reads_an_image(self):
        import tempfile

        from .base import picture
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.jpg"
            picture(1).save(p)
            out = helper.run("vision", lines=[p])[0]
        self.assertEqual(set(out["faces"]), {"1", "8", "6"})
        self.assertGreater(len(out["print"]), 1000)
