"""File operations. Every write goes to a new file and is checked before it counts.

Good to know:
- Compare paths and names with `same`, never with `==` or `casefold`: the disk ignores capitals, and an accent can be written in two ways.
- `give_name` never replaces a file that's there. An editor can save into the folders at any moment, and takes no lock.
- A move only counts once the disk has it, and saving that in the database doesn't wait for it. Call `settled` before the save that ends the need for a log.
- A file can be locked in Finder. `not_moved` says so, and the rest goes on.
- Cameras tag photos with rotations 1 to 8, and 2, 4, 5 and 7 are mirrored. `ROTATE`, `turn_box` and `turned` handle all of them.
- `open_photo` holds a share of the memory until its `with` ends, so never open one photo inside another. Pictures over 250 megapixels are refused by their
  stated size, before decoding.
- `shrunk` makes every preview smaller with Apple's Accelerate, which is 4 times as fast as Pillow and looks the same.
- The sRGB profile has a fixed date (`srgb_profile`). With today's, the same photo was a new file every time the app had been restarted, and Google got it
  twice.
"""
import ctypes
import errno
import fcntl
import hashlib
import io
import os
import re
import shutil
import stat
import struct
import sys
import unicodedata
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from django.conf import settings
from PIL import Image
from pillow_heif import register_heif_opener

from . import formats, raw, stop, system
from .formats import PHOTO, RAW, VIDEO, kind_of  # noqa: F401

register_heif_opener()
Image.MAX_IMAGE_PIXELS = formats.MOST_PIXELS

CHUNK = 4 << 20
PHONES = ("apple", "samsung", "google", "xiaomi", "redmi", "oneplus", "huawei", "honor", "oppo", "vivo", "realme", "motorola", "nothing", "asus", "lge", "hmd")
# How to show a photo upright, by the way its camera was held. 2, 4, 5 and 7 are also mirrored, as some front cameras do.
ROTATE = {2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180, 4: Image.Transpose.FLIP_TOP_BOTTOM, 5: Image.Transpose.TRANSPOSE,
          6: Image.Transpose.ROTATE_270, 7: Image.Transpose.TRANSVERSE, 8: Image.Transpose.ROTATE_90}


@contextmanager
def exclusive(wait=False):
    """Only one task may change trip files at a time, across the worker and the server. Yields False if busy."""
    with open(settings.DATA_DIR / "files.lock", "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True


def safe_name(name):
    name = re.sub(r'[/:\\\x00-\x1f]', "-", name).strip(" .")
    return name[:120] or "Trip"


def same(path):
    """Disks here ignore capitals and how accents are written, so paths are compared without them."""
    return unicodedata.normalize("NFC", str(path)).casefold()


def photo_dir(trip):
    return settings.PHOTO_TRIPS / safe_name(trip.name)


def video_dir(trip):
    return settings.VIDEO_TRIPS / safe_name(trip.name)


def one_folder(a, b):
    """Whether two trips have the same folder on this disk: by name, or because one leads to the other."""
    def one(p, q):
        try:
            return same(p) == same(q) or os.path.samefile(p, q)
        except OSError:
            return False
    return one(photo_dir(a), photo_dir(b)) or one(video_dir(a), video_dir(b))


def originals_dir(trip, kind):
    return photo_dir(trip) / "Originals" if kind == "photo" else video_dir(trip) / "Video" / "Media"


def rejects_dir(trip, kind):
    return (photo_dir(trip) if kind == "photo" else video_dir(trip)) / "Rejects"


def own(path):
    """Whether this is a real file in a trip's folders, or among the app's own. A link, or a file behind a linked folder, can be somewhere else, even on the card it came from."""
    p = Path(path)
    top = next((t for t in (settings.PHOTO_TRIPS, settings.VIDEO_TRIPS, settings.DATA_DIR) if p.is_relative_to(t)), None)
    try:
        return bool(top) and stat.S_ISREG(p.lstat().st_mode) and p.resolve(strict=True) == top.resolve() / p.relative_to(top)
    except OSError:
        return False


def free_path(folder, name, taken=os.path.lexists):
    """A path in folder that doesn't exist yet, keeping the name when possible. A link that leads nowhere is there too. `taken` knows more names, as `InUse.taken`."""
    stem, ext = os.path.splitext(name)
    out, n = folder / name, 2
    while taken(out):
        # Names have at most 255 letters, so a very long one makes room for the number.
        out, n = folder / f"{stem[:240]}-{n}{ext}", n + 1
    return out


def give_name(temp, path):
    """Rename a finished file, but never over another one: an editor can save there at any moment. Raises FileExistsError if something has the name."""
    try:
        system.rename_new(temp, path)
    except OSError as e:
        if e.errno not in (errno.ENOTSUP, errno.EINVAL, errno.ENOSYS):
            raise
        # A disk that can't do it in one step, like exFAT. Looking first is the best there is.
        if os.path.lexists(path):
            raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), str(path)) from None
        os.rename(temp, path)


def give_free_name(temp, folder, name, taken=os.path.lexists, before=lambda path: None):
    """Rename a file to a name that's free in this folder, and never over one that shows up in between. `before` hears each name just before it's tried."""
    while True:
        path = free_path(folder, name, taken)
        before(path)
        try:
            give_name(temp, path)
            return path
        except FileExistsError:
            continue


def hash_file(path):
    with open(path, "rb") as f:
        return hash_open(f)


def hash_on_disk(f):
    """The sum of an open file as it's on its disk now. macOS answers from memory for a file it read before, and then a disk that's failing looks fine."""
    f.seek(0)
    if not system.past_cache(f):
        raise OSError(errno.EIO, "It couldn't be read from the disk itself, only from this Mac's memory. Try again, or connect the disk again first")
    return hash_open(f)


def hash_open(f):
    h = hashlib.sha256()
    while b := f.read(CHUNK):
        h.update(b)
        stop.check()
    return h.hexdigest()


def part_of(path):
    """The hidden name a file has while it's being copied."""
    return path.with_name(f".{path.name[:240]}.part")


def save_stream(stream, folder, name, mtime=None, known=lambda sha: False, used=None, whole=lambda size: None):
    """Copy a stream to folder and re-read it from disk to verify. `used` knows which files belong to a photo, as an `InUse`. `whole` gets how much was
    copied and raises if that isn't all of it: comparing the copy only proves that it's what was read. Returns (path or None if known, sha, size)."""
    folder.mkdir(parents=True, exist_ok=True)
    part = part_of(folder / name)
    h, size = hashlib.sha256(), 0
    try:
        part.unlink(missing_ok=True)
        with open(part, "xb") as out:
            while b := stream.read(CHUNK):
                h.update(b)
                out.write(b)
                size += len(b)
                stop.check()
            out.flush()
            os.fsync(out.fileno())
        whole(size)
        sha = h.hexdigest()
        if known(sha):
            return None, sha, size
        if hash_file(part) != sha:
            raise OSError(f"{name} didn't copy correctly")
        if mtime:
            os.utime(part, (mtime, mtime))
        final = folder / name
        if not (used and (used.claimed(final) or used.others(final))) and own(final) and final.stat().st_size == size and hash_file(final) == sha:
            # Left by an import that was interrupted before it was recorded.
            return final, sha, size
        final = give_free_name(part, folder, name, used.taken if used else os.path.lexists)
        sync_folder(folder)
        return final, sha, size
    finally:
        part.unlink(missing_ok=True)


def sync_folder(folder, last=False):
    """Make a rename go to the disk before anything that's saved after it. A disk can keep both to itself for some seconds, so after the `last` one it's told to
    write all it has."""
    fd = os.open(folder, os.O_RDONLY)
    try:
        (system.settle if last else system.in_order)(fd)
    finally:
        os.close(fd)


def settled(*near):
    """Wait until the disk wrote everything that was moved, synced or saved so far, and doesn't only have it in its own memory. `near` are other folders where files moved.

    For before someone hears that it's safe, and before saving anything that says files moved for good, so that nobody looks in the log anymore: the database
    can be on the disk before the moves are, and after a power cut it would tell of ones that never happened."""
    # Usually one disk.
    for folder in {os.stat(d).st_dev: d for d in (settings.DATA_DIR, settings.WORKSPACE, *near) if os.path.isdir(d)}.values():
        sync_folder(folder, last=True)


def clone(src, dst):
    """Copy a file without using extra space when the disk supports it."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        raise FileExistsError(dst)
    if not system.clone(src, dst):
        shutil.copy2(src, dst)
    # "Locked" in Finder is copied too, and then not even its name could change.
    if flags := locks(dst):
        os.chflags(dst, os.lstat(dst).st_flags & ~flags)


def locks(path):
    """What keeps a file from being moved or changed because its owner said so in Finder. Nothing on Linux, which doesn't know this."""
    try:
        return getattr(os.lstat(path), "st_flags", 0) & (stat.UF_IMMUTABLE | stat.UF_APPEND)
    except OSError:
        return 0


def not_moved(path, error, so):
    """What to tell the owner about a file that couldn't be moved or removed. `so` says what that means."""
    if locks(path):
        return f"It's locked in Finder, so {so}. Unlock it there (File, Get Info) and try again"
    return f"{error.strerror or error}, so {so}"


def jpeg_size(b, i):
    """Dimensions of a JPEG starting at i, or None if it isn't one."""
    j = i + 2
    while j + 9 < len(b) and b[j] == 0xFF:
        marker = b[j + 1]
        if marker in (0xC0, 0xC1, 0xC2):
            # RAW data can look like the start of a JPEG by chance. A real one has 8 bits in 3 colors, or in 1 for gray.
            if (b[j + 2:j + 5], b[j + 9]) not in ((b"\x00\x11\x08", 3), (b"\x00\x0b\x08", 1)):
                return None
            return int.from_bytes(b[j + 7:j + 9], "big"), int.from_bytes(b[j + 5:j + 7], "big")
        if marker == 0xDA:
            return None
        j += 2 + int.from_bytes(b[j + 2:j + 4], "big")
    return None


def embedded_jpeg(path, min_width=0):
    """The largest JPEG inside a RAW file, or the smallest one at least min_width wide."""
    # Read in one go. Mapping it into memory instead fetches small pieces, which is 5 times slower for a trip that isn't cached.
    b = Path(path).read_bytes()
    found, i = [], b.find(b"\xff\xd8\xff")
    while i >= 0:
        size = jpeg_size(b, i)
        if size:
            found.append((size[0], i))
            if min_width and size[0] >= min_width:
                break
        i = b.find(b"\xff\xd8\xff", i + 3)
    if not found:
        return None
    start = next((i for w, i in sorted(found) if min_width and w >= min_width), max(found)[1])
    later = sorted(i for _, i in found if i > start)
    return b[start:later[0] if later else len(b)]


@contextmanager
def open_photo(path, min_width=0):
    """Open any supported photo unrotated, using a RAW file's own JPEG. It takes its share of the memory until it's closed."""
    from . import still
    with still.opened(path, min_width) as im:
        yield im


class Pixels(ctypes.Structure):
    """How Accelerate is told where an image is in memory."""
    _fields_ = [("data", ctypes.c_void_p), ("height", ctypes.c_ulong), ("width", ctypes.c_ulong), ("row", ctypes.c_size_t)]

    @classmethod
    def of(cls, a):
        return ctypes.byref(cls(a.ctypes.data, a.shape[0], a.shape[1], a.strides[0]))


# Part of macOS. Pillow does the same work anywhere else.
ACCELERATE = ctypes.CDLL("/System/Library/Frameworks/Accelerate.framework/Accelerate") if sys.platform == "darwin" else None
if ACCELERATE:
    ACCELERATE.vImageScale_ARGB8888.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32]
    ACCELERATE.vImageScale_ARGB8888.restype = ctypes.c_ssize_t
# Lanczos, on the thread that asked, because photos are already made several at a time.
HIGH_QUALITY, ONE_THREAD = 32, 16


def shrunk(im, longest):
    """An RGB image with its longest side at most this long. As good as Pillow's Lanczos in a quarter of the time."""
    scale = longest / max(im.size)
    if scale >= 1:
        return im
    w, h = (max(1, round(side * scale)) for side in im.size)
    if not ACCELERATE:
        return im.resize((w, h), Image.Resampling.LANCZOS)
    a, out = cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2RGBA), np.empty((h, w, 4), np.uint8)
    if ACCELERATE.vImageScale_ARGB8888(Pixels.of(a), Pixels.of(out), None, HIGH_QUALITY | ONE_THREAD):
        return im.resize((w, h), Image.Resampling.LANCZOS)
    return Image.fromarray(cv2.cvtColor(out, cv2.COLOR_RGBA2RGB))


def rotated(im, orientation):
    return im.transpose(ROTATE[orientation]) if orientation in ROTATE else im


def unrotated(im, orientation):
    """Undo rotated."""
    return rotated(im, {6: 8, 8: 6}.get(orientation, orientation))


def sideways(orientation):
    """Whether width and height swap when shown."""
    return orientation in (5, 6, 7, 8)


def with_exif(jpeg, exif):
    """The same JPEG with these details in it. The picture itself isn't encoded again."""
    detail = exif.tobytes()
    return jpeg[:2] + b"\xff\xe1" + (len(detail) + 2).to_bytes(2, "big") + detail + jpeg[2:]


def to_srgb(im):
    from PIL import ImageCms
    icc = im.info.get("icc_profile")
    if icc:
        try:
            im = ImageCms.profileToProfile(im, ImageCms.ImageCmsProfile(io.BytesIO(icc)), ImageCms.createProfile("sRGB"), outputMode="RGB")
        except ImageCms.PyCMSError:
            pass
    return im.convert("RGB")


SRGB = None


def srgb_profile():
    global SRGB
    if SRGB is None:
        from PIL import ImageCms
        made = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        # It says when it was made. With that left in, the same photo would be another file each time, and go to Google Photos again.
        SRGB = made[:24] + bytes.fromhex("07ea00010001000000000000") + made[36:]
    return SRGB


def read_exif(path):
    """Capture details from any photo. Missing values are left out."""
    kind = formats.what(path)
    try:
        main, detail, gps = raw.tags(path) if formats.is_raw(path) else still_tags(path, kind)
    except (OSError, SyntaxError, ValueError, TypeError, KeyError, struct.error):
        # Damaged details don't make a photo unreadable.
        main, detail, gps = {}, {}, {}
    tag = main.get(274)
    # These are already turned upright when opened.
    upright = kind in ("heif", "tiff", "jxl")
    out = {"orientation": tag if tag in ROTATE and not upright else 1, "live_id": live_id(detail.get(37500)), "camera": str(main.get(272, "")).strip("\x00 ")}
    # Phones always record how they were held, so what one says about its RAW files needs no check.
    out["phone"] = str(main.get(271, "")).strip("\x00 ").lower().startswith(PHONES)
    out["serial"] = serial(main, detail)
    stamp = detail.get(36867) or main.get(36867) or main.get(306)
    try:
        out["taken_at"] = datetime.strptime(str(stamp)[:19], "%Y:%m:%d %H:%M:%S")
        sub = str(detail.get(37521) or "").strip("\x00 ")
        if sub.isdigit():
            out["taken_at"] = out["taken_at"].replace(microsecond=int(sub.ljust(6, "0")[:6]))
    except ValueError:
        pass
    iso = detail.get(34855)
    iso = iso[0] if isinstance(iso, tuple) and iso else iso
    if isinstance(iso, (int, float)) and 0 < iso < 1 << 31:
        out["iso"] = int(iso)
    try:
        for key, ref, val, neg in (("latitude", 1, 2, "S"), ("longitude", 3, 4, "W")):
            d, m, s = map(float, gps[val])
            out[key] = (d + m / 60 + s / 3600) * (-1 if gps.get(ref) == neg else 1)
        # Phones without a position yet write zeros divided by zero.
        if not (abs(out["latitude"]) <= 90 and abs(out["longitude"]) <= 180):
            raise ValueError
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        out.pop("latitude", None)
        out.pop("longitude", None)
    return out


def still_tags(path, kind):
    """The same three lists of details as raw.tags, for a photo that isn't RAW."""
    if kind == "jxl":
        with open(path, "rb") as f:
            found = formats.inside(f, (0, formats.size_of(f)), b"Exif")
            data = formats.read(f, found[0]) if found else b""
        return raw.of_exif(raw.of_block(data[4 + int.from_bytes(data[:4], "big"):])) if data else ({}, {}, {})
    with Image.open(path, formats=formats.PILLOW) as im:
        return raw.of_exif(im.getexif())


def serial(main, detail):
    """The camera's own number, where it says one. Older Nikons only have it in their private notes."""
    found, note = detail.get(42033) or main.get(50735), detail.get(37500)
    if not found and isinstance(note, bytes) and note.startswith(b"Nikon\0\x02"):
        try:
            found = dict(raw.of_block(note[10:])).get(29)
        except Exception:
            found = None
    return "".join(c for c in str(found or "") if c.isprintable()).strip()[:60]


def live_id(note):
    """The ID an iPhone gives both halves of a Live Photo, from its private notes in the photo."""
    try:
        if not note.startswith(b"Apple iOS\0"):
            return ""
        for i in range(struct.unpack_from(">H", note, 14)[0]):
            tag, _, length, at = struct.unpack_from(">HHII", note, 16 + 12 * i)
            if tag == 17:
                return note[at:at + length].decode("ascii").strip("\0 ")
    except (AttributeError, struct.error, UnicodeDecodeError):
        pass
    return ""


def sidecar_orientation(xmp):
    m = re.search(r'tiff:Orientation(?:="|>)([1-8])', Path(xmp).read_text(errors="ignore"))
    return int(m[1]) if m else None


def look_of(st):
    """What tells one file from another, and whether it was written to."""
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns


def look_now(path):
    try:
        return look_of(os.lstat(path))
    except OSError:
        return None
