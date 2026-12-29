"""Making a photo smaller for Instagram."""
import tracemalloc

import numpy as np
from django.test import SimpleTestCase
from PIL import Image

from media import color, export


class ResizeTest(SimpleTestCase):
    def test_each_color_is_mixed_as_light(self):
        rng = np.random.default_rng(1)
        image = Image.fromarray(rng.integers(0, 256, (90, 120, 3), np.uint8))
        for crop, size in (((0, 0, 120, 90), (40, 30)), ((3.4, 5.2, 99.7, 80.1), (31, 24)), ((10, 10, 40, 30), (90, 60))):
            left, top, right, bottom = (int(crop[0]), int(crop[1]), int(np.ceil(crop[2])), int(np.ceil(crop[3])))
            light = export.LIGHT[np.asarray(image)[top:bottom, left:right]]
            box = crop[0] - left, crop[1] - top, crop[2] - left, crop[3] - top
            light = np.stack([np.asarray(Image.fromarray(light[..., c].copy()).resize(size, Image.Resampling.HAMMING, box=box)) for c in range(3)], -1)
            want = color.encode(np.clip(light, 0, 1)).astype(np.float32)
            if size[0] < crop[2] - crop[0]:
                want = export.sharpened(want)
            want = (np.clip(want, 0, 1) * 255 + .5).astype(np.uint8)
            np.testing.assert_array_equal(np.asarray(export.resized(image, crop, size)), want)

    def test_a_large_photo_is_never_all_light_at_once(self):
        """Four are drawn at a time next to whoever is sorting, and all three colors of one as light take 12 bytes a pixel."""
        image = Image.new("RGB", (3000, 2000), (90, 120, 150))
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        export.resized(image, (0, 0, 3000, 2000), (300, 200))
        self.assertLess(tracemalloc.get_traced_memory()[1], 9 * 3000 * 2000)
