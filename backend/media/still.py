"""Opens any photo as a plain picture that looks right on a normal screen. Originals are only read."""
import io
import os
import sys
import threading
from contextlib import contextmanager

import cv2
import numpy as np
import pillow_heif
from django.conf import settings
from PIL import Image, UnidentifiedImageError

from . import color, files, formats, helper, raw


@contextmanager
def opened(path, min_width=0):
    with picture(path, min_width) as im:
        # A JPEG can be read at half its size, which is all a preview needs.
        light = im.format in ("JPEG", "MPO") and min_width and max(im.size) >= 2 * min_width
        with formats.room(im.size, .25 if light else 1):
            yield ready(im, path)


def picture(path, min_width):
    if not formats.is_raw(path):
        formats.whole(path)
        if formats.what(path) == "jxl":
            return by_mac(path)
        try:
            return Image.open(path, formats=formats.PILLOW)
        except UnidentifiedImageError:
            # A rarer kind of TIFF, say, with decimals instead of whole numbers.
            if not formats.what(path):
                raise
            return by_mac(path)
    data = raw.picture(path, min_width)
    small = Image.open(io.BytesIO(data), formats=formats.PILLOW) if data else None
    if small and (max(small.size) >= min_width > 0 or not raw.too_small(small.size, path)):
        return small
    try:
        return by_mac(path, developed=True)
    except Exception:
        # Better a small picture than none.
        if small:
            return small
        raise


def by_mac(path, developed=False):
    """Let macOS open it. The answer is upright, except for a RAW, whose rotation is the app's to decide."""
    if sys.platform != "darwin":
        raise formats.Unreadable("This kind of photo can only be opened on a Mac for now")
    out = settings.CACHE_DIR / f"still-{os.getpid()}-{threading.get_ident()}.tif"
    try:
        info = helper.run("still", path, out, formats.MOST_PIXELS)[-1]
        with Image.open(out, formats=("TIFF",)) as im:
            im.load()
            # A JPEG XL is already turned, whatever its details say, as its standard asks.
            return im if developed or formats.what(path) == "jxl" else files.rotated(im, info["orientation"])
    finally:
        out.unlink(missing_ok=True)


def ready(im, path):
    """The same picture with normal colors when it's HDR, and without see-through parts. The usual ones aren't touched, so they stay quick to open."""
    found = formats.cicp(im, path)
    if found:
        primaries, transfer = found
        if transfer in (formats.PQ, formats.HLG) or (primaries != 1 and primaries in color.PRIMARIES and not im.info.get("icc_profile")):
            return Image.fromarray(color.to_normal(pixels(im, path), primaries, transfer))
    if im.mode in ("RGB", "L", "CMYK", "YCbCr", "LAB") and "transparency" not in im.info:
        return im
    if im.mode.startswith("I"):
        return Image.fromarray((np.clip(np.asarray(im), 0, 65535) / 257 + .5).astype(np.uint8))
    if im.mode == "F":
        return Image.fromarray((color.encode(np.clip(np.asarray(im), 0, 1)) * 255 + .5).astype(np.uint8))
    icc, im = im.info.get("icc_profile"), im.convert("RGBA")
    out = Image.new("RGB", im.size, "white")
    out.paste(im, mask=im.getchannel("A"))
    out.info["icc_profile"] = icc
    return out


def pixels(im, path):
    """All the values an HDR photo has. In 8 bits its skies would show bands."""
    if im.format == "HEIF" and im.info.get("bit_depth", 8) > 8:
        out = np.asarray(pillow_heif.open_heif(path, convert_hdr_to_8bit=False))
    elif im.format == "PNG":
        out = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
        if out is None:
            raise OSError("broken data stream")
        out = out[..., [2, 1, 0]] if out.ndim == 3 else out
    else:
        out = np.asarray(im.convert("RGB"))
    return out[..., :3] if out.ndim == 3 else np.repeat(out[..., None], 3, 2)
