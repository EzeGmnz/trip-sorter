"""Makes the best picture of a photo for a size that's smaller than it is. `platforms.py` has the sizes."""
import math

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


def values(image, crop, size):
    """This part of a picture, (left, top, right, bottom), at this size, as values from 0 to 1. Mixed as light, because mixing the stored values makes fine bright detail darker."""
    left, top, right, bottom = crop
    if (round(right - left), round(bottom - top)) == tuple(size):
        # Its own pixels, because moving them by less than one would only blur them.
        left, top = min(max(round(left), 0), image.width - size[0]), min(max(round(top), 0), image.height - size[1])
        return np.asarray(image.convert("RGB").crop((left, top, left + size[0], top + size[1])), np.float32) / 255
    x, y = math.floor(left + .001), math.floor(top + .001)
    part = image.convert("RGB").crop((x, y, math.ceil(right - .001), math.ceil(bottom - .001)))
    box = max(left - x, 0), max(top - y, 0), min(right - x, part.width), min(bottom - y, part.height)
    # Not Lanczos: in light it puts dark rings around stars and lamps. One color at a time, because all of a photo as light takes 300 MB and four are drawn at once.
    light = np.stack([np.asarray(Image.fromarray(LIGHT[np.asarray(c)]).resize(size, Image.Resampling.HAMMING, box=box)) for c in part.split()], -1)
    v = color.encode(np.clip(light, 0, 1)).astype(np.float32)
    if size[0] < right - left:
        v = sharpened(v)
    return np.clip(v, 0, 1)


def resized(image, crop, size):
    """The same as a picture."""
    return Image.fromarray((values(image, crop, size) * 255 + .5).astype(np.uint8))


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
