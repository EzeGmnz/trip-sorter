"""Reads what RAW files say about themselves, and finds the picture inside them. Nothing here decodes RAW data.

Good to know:
- NEFs contain a full-size JPEG. Previews and unedited album photos use it. Some other RAWs only hold a small one, like Sony's and Android's. macOS
  develops those, which takes about a second of work each.
"""
import io

from PIL import Image, TiffImagePlugin

from . import formats

# Pointers to more lists of tags, the camera's own shooting details, and its position.
SUB, DETAIL, GPS = 330, 34665, 34853
# Pictures made of color filters or of light, instead of ones ready to look at.
SENSOR = (32803, 34892)
MOST_LISTS = 40
CANON = bytes.fromhex("85c0b687820f11e08111f4ce462b6a48")


class Tiff(io.BytesIO):
    """The start of a RAW from Olympus, OM System or Panasonic, which are TIFFs under another first word."""


def as_tiff(f):
    """The file as something that reads like a TIFF, or None when it isn't one."""
    first = f.read(4)
    f.seek(0)
    if formats.sniff(first + bytes(4)) == "tiff":
        return f
    if first in (b"IIRO", b"IIRS", b"IIU\0", b"MMOR"):
        return Tiff(first[:2] + (b"*\0" if first[:2] == b"II" else b"\0*") + f.read()[4:])
    return None


def tags(path):
    """(main, detail, gps): the capture details of a RAW, each as {tag: value}."""
    with open(path, "rb") as f:
        first = f.read(16)
        f.seek(0)
        if first.startswith(b"FUJIFILM"):
            # Its JPEG holds everything the camera recorded.
            return of_exif(Image.open(io.BytesIO(fuji(f)), formats=formats.PILLOW).getexif())
        if first[4:8] == b"ftyp":
            # Canon's newest keeps three lists of tags in boxes of their own, in one that starts with this ID.
            for start, stop in formats.inside(f, (0, formats.size_of(f)), b"moov", b"uuid"):
                if formats.read(f, (start, start + 16)) == CANON:
                    lists_in = [formats.inside(f, (start + 16, stop), name) for name in (b"CMT1", b"CMT2", b"CMT4")]
                    return tuple(dict(of_block(formats.read(f, found[0]))) if found else {} for found in lists_in)
            return {}, {}, {}
        tiff = as_tiff(f)
        exif = Image.Exif()
        if tiff:
            exif.load_from_fp(tiff)
            return of_exif(exif)
    # Something rarer, like Sigma's. Whatever its own JPEG says is all there is.
    from .files import embedded_jpeg
    data = embedded_jpeg(path)
    return of_exif(Image.open(io.BytesIO(data), formats=formats.PILLOW).getexif()) if data else ({}, {}, {})


def fuji(f):
    """The JPEG in a Fuji RAW, which says where it is. Searching for it can find one in the sensor data by chance."""
    f.seek(84)
    at, size = (int.from_bytes(f.read(4), "big") for _ in range(2))
    f.seek(at)
    return f.read(min(size, 100 << 20))


def of_exif(exif):
    return dict(exif), exif.get_ifd(DETAIL), exif.get_ifd(GPS)


def of_block(data):
    exif = Image.Exif()
    exif.load(data)
    return exif


def lists(f):
    """Every list of tags in a TIFF, including the ones inside others."""
    first = f.read(8)
    waiting, seen = [int.from_bytes(first[4:8], "little" if first.startswith(b"II") else "big")], set()
    while waiting and len(seen) < MOST_LISTS:
        at = waiting.pop(0)
        if not at or at in seen:
            continue
        seen.add(at)
        ifd = TiffImagePlugin.ImageFileDirectory_v2(first)
        f.seek(at)
        ifd.load(f)
        subs = ifd.get(SUB) or ()
        waiting += [ifd.next, *(subs if isinstance(subs, tuple) else (subs,))]
        yield ifd


def one(v):
    return v[0] if isinstance(v, tuple) and v else v


def look(path):
    """(the sensor's longest side in pixels or 0, where each JPEG meant for looking at is as (width, start, size)) for a RAW built like a TIFF."""
    longest, found = 0, []
    try:
        with open(path, "rb") as f:
            first = f.read(4)
            f.seek(0)
            tiff = as_tiff(f)
            for ifd in lists(tiff) if tiff else ():
                width, height, kind = (one(ifd.get(t)) or 0 for t in (256, 257, 262))
                if kind in SENSOR:
                    longest = max(longest, width, height)
                elif kind == 0 and tiff is not f:
                    # Panasonic has tags of its own for this.
                    longest = max(longest, one(ifd.get(2)) or 0, one(ifd.get(3)) or 0) if first == b"IIU\0" else longest
                elif one(ifd.get(259)) in (6, 7) and len(ifd.get(273) or ()) == 1 and ifd.get(279):
                    found.append((max(width, height), ifd[273][0], ifd[279][0]))
    except (OSError, SyntaxError, ValueError, TypeError, KeyError, IndexError):
        # The picture may still be fine. If it isn't, opening it says so.
        pass
    return longest, found


def picture(path, min_width=0):
    """The JPEG inside a RAW that shows the whole photo at a useful size, or None when it has to be developed."""
    from .files import embedded_jpeg
    longest, found = look(path)
    if formats.ending(path) == ".dng" and longest:
        # Parts of a DNG's sensor data can be JPEGs too, so only the ones it calls pictures count.
        good = [p for p in found if p[0] >= longest * .6]
        if not good:
            return None
        _, at, size = min((p for p in good if p[0] >= min_width), default=max(good)) if min_width else max(good)
        with open(path, "rb") as f:
            f.seek(at)
            return f.read(size)
    if formats.ending(path) == ".raf":
        with open(path, "rb") as f:
            return fuji(f)
    return embedded_jpeg(path, min_width)


def too_small(size, path):
    """Whether a RAW's own JPEG is only a small preview. Then the photo has far more to show."""
    longest = look(path)[0]
    if not longest and formats.ending(path) == ".cr2":
        # Canon's older ones only say how large the photo is among the shooting details.
        longest = max((v for v in map(tags(path)[1].get, (40962, 40963)) if isinstance(v, int)), default=0)
    return max(size) < longest * .6
