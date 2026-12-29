"""Makes the best picture of a photo for a size that's smaller than it is. `platforms.py` has the sizes."""
import cv2
import numpy as np
from PIL import Image

from . import color, platforms

# How much finer detail is brought back after making a picture smaller, how wide it is in pixels, and how much of it is left alone because it's noise.
AMOUNT, RADIUS, NOISE = .5, .6, 1.5 / 255
# Part of what every photo for Instagram is made from. It goes up when they start coming out differently.
VERSION = 1
QUALITIES = (100, 98, 96, 94, 92, 90, 87, 84, 80, 75, 70, 60, 50)
LIGHT = color.decode(np.arange(256) / 255, None).astype(np.float32)


def resized(image, crop, size):
    """This part of a picture, (left, top, right, bottom), at this size. Mixed as light, because mixing the stored values makes fine bright detail darker."""
    part = image.convert("RGB").crop(tuple(round(v) for v in crop))
    if part.size == tuple(size):
        return part
    light = LIGHT[np.asarray(part)]
    # Not Lanczos: in light it puts dark rings around stars and lamps.
    light = np.stack([np.asarray(Image.fromarray(light[..., c]).resize(size, Image.Resampling.HAMMING)) for c in range(3)], -1)
    v = color.encode(np.clip(light, 0, 1)).astype(np.float32)
    if size[0] < part.width:
        v = sharpened(v)
    return Image.fromarray((np.clip(v, 0, 1) * 255 + .5).astype(np.uint8))


def sharpened(v):
    """A little sharper, only in brightness, so colors don't get edges. Differences as small as noise stay as they are."""
    bright = v @ np.float32([.2126, .7152, .0722])
    detail = bright - cv2.GaussianBlur(bright, (0, 0), RADIUS)
    return v + (AMOUNT * np.sign(detail) * np.maximum(np.abs(detail) - NOISE, 0))[..., None]


def photo(image, crop, target):
    w, h = crop[2] - crop[0], crop[3] - crop[1]
    return resized(image, crop, platforms.photo_size(target, w, h))


def save(image, path, target, **details):
    """The best JPEG that's under what the target takes."""
    for quality in QUALITIES:
        image.save(path, "JPEG", quality=quality, subsampling=0, **details)
        if path.stat().st_size <= platforms.LIMITS[target].bytes:
            return quality
    raise ValueError("This picture can't be made small enough")
