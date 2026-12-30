"""Puts the right time in a copy of a photo or video whose camera had a wrong clock. Never in an original.

Good to know:
- Only the letters and numbers of the times are replaced, by as many others. Nothing moves, and the picture isn't encoded again. `same_but` proves it: with
  the old ones put back, it has to be the original byte by byte.
- Google Photos sorts by the time inside a file. So without this, an exact copy of a JPEG or a video would stay under the wrong day there.
- Cameras that write their time zone are usually off because it was the wrong one, by whole quarters of an hour. Then the zone moves along, and the moment stays
  the same in every place. For anything else the zone was right.
- JPEG, HEIC, MP4, MOV and 3GP work. With others, or when the time is somewhere unknown, the answer is no, and the owner hears that the copy says the old one.
"""
import hashlib
import mmap
import os
import re
import stat
import struct
from datetime import datetime, timedelta, timezone

from . import files, formats

PHOTOS, VIDEOS = {"jpeg", "heif"}, {"mp4", "mov", "3gp"}
# When it was changed, taken and scanned, and the zones of the three.
TIMES, ZONES, DETAIL = (306, 36867, 36868), (36880, 36881, 36882), 34665
# Videos count from here.
START = datetime(1904, 1, 1, tzinfo=timezone.utc)
QUARTER, FARTHEST = timedelta(minutes=15), timedelta(hours=14)


def zone_after(zone, by):
    """What a time zone like +09:00 or +0900 becomes, or the same if it wasn't what was wrong."""
    old = timedelta(hours=int(zone[1:3]), minutes=int(zone[-2:])) * (-1 if zone[0] == "-" else 1)
    new = old + by
    if by % QUARTER or abs(by) > FARTHEST or not timedelta(hours=-12) <= new <= FARTHEST:
        return zone
    minutes = abs(new) // timedelta(minutes=1)
    return f"{'-' if new < timedelta(0) else '+'}{minutes // 60:02}{':' if ':' in zone else ''}{minutes % 60:02}"


def in_details(data, base, was, now):
    """[(where, old, new)] for the times in the details of a photo, which start at `base`. Those of another moment, like when it was edited, stay."""
    order = {b"II": "<", b"MM": ">"}[data[base:base + 2]]
    old, new, out = was.strftime("%Y:%m:%d %H:%M:%S").encode(), now.strftime("%Y:%m:%d %H:%M:%S").encode(), []

    def entries(at):
        count, = struct.unpack_from(order + "H", data, base + at)
        for i in range(count):
            tag, _, length, value = struct.unpack_from(order + "HHII", data, base + at + 2 + 12 * i)
            yield tag, length, value
    lists = [struct.unpack_from(order + "I", data, base + 4)[0]]
    for at in lists:
        for tag, length, value in entries(at):
            where = base + value
            if tag == DETAIL and len(lists) == 1:
                lists.append(value)
            elif tag in TIMES and length >= 19 and data[where:where + 19] == old:
                out.append((where, old, new))
            elif tag in ZONES and length >= 6 and re.fullmatch(rb"[+-]\d\d:\d\d", zone := data[where:where + 6]):
                out.append((where, zone, zone_after(zone.decode(), now - was).encode()))
    return out


def written_out(data, start, stop, was, now):
    """The same for times that are written like 2026-05-01T10:00:00+0200, as in the notes of editors and in videos."""
    old, new = was.strftime("%Y-%m-%dT%H:%M:%S").encode(), now.strftime("%Y-%m-%dT%H:%M:%S").encode()
    out = []
    for m in re.compile(re.escape(old) + rb"(?:\.\d+)?([+-]\d\d:?\d\d)?").finditer(data, start, stop):
        out.append((m.start(), old, new))
        if m[1]:
            out.append((m.start(1), m[1], zone_after(m[1].decode(), now - was).encode()))
    return out


def in_jpeg(data, was, now):
    at, out = 2, []
    while data[at] == 0xFF and data[at + 1] != 0xDA:
        size = int.from_bytes(data[at + 2:at + 4], "big")
        if data[at + 1] == 0xE1:
            if data[at + 4:at + 10] == b"Exif\0\0":
                out += in_details(data, at + 10, was, now)
            else:
                out += written_out(data, at + 4, at + 2 + size, was, now)
        at += 2 + size
    return out


def in_heif(data, was, now):
    out = written_out(data, 0, len(data), was, now)
    for m in re.finditer(rb"Exif\0\0(?=II\*\0|MM\0\*)", data):
        out += in_details(data, m.end(), was, now)
    return out


def in_video(data, f, was, now):
    """The time a video starts with, and the ones of its picture and sound. They're in the time of London, as seconds."""
    out, moov = [], formats.inside(f, (0, len(data)), b"moov")
    for a, b in moov:
        out += written_out(data, a, b, was, now)
    zone = next((new for _, _, new in out if len(new) in (5, 6)), None)
    moment = datetime.strptime(now.strftime("%Y-%m-%dT%H:%M:%S") + zone.decode(), "%Y-%m-%dT%H:%M:%S%z") if zone else now.astimezone()
    seconds = int((moment - START).total_seconds())
    whole = (0, len(data))
    for span in [*formats.inside(f, whole, b"moov", b"mvhd"), *formats.inside(f, whole, b"moov", b"trak", b"tkhd"), *formats.inside(f, whole, b"moov", b"trak", b"mdia", b"mdhd")]:
        wide = 8 if data[span[0]] == 1 else 4
        for at in (span[0] + 4, span[0] + 4 + wide):
            # Zero means that it doesn't say.
            if any(old := data[at:at + wide]) and 0 < seconds < 1 << 8 * wide:
                out.append((at, old, seconds.to_bytes(wide, "big")))
    return out


def same_but(path, changes):
    """(what's in the file, what would be in it with the old times), as sums."""
    now, before, at, left = hashlib.sha256(), hashlib.sha256(), 0, sorted(changes)
    with open(path, "rb") as f:
        while piece := f.read(files.CHUNK):
            old = bytearray(piece)
            for where, was, _ in left:
                for n, byte in enumerate(was):
                    if at <= where + n < at + len(piece):
                        old[where + n - at] = byte
            now.update(piece)
            before.update(old)
            at += len(piece)
    return now.hexdigest(), before.hexdigest()


def put(path, was, now):
    """Replace the time `was` by `now` in a file that the app just made. Returns what was replaced, or nothing if it isn't known where its time is, and then the file is as it was."""
    kind, st = formats.what(path), os.lstat(path)
    if kind not in PHOTOS | VIDEOS or not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or not st.st_size:
        return []
    try:
        with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
            found = in_video(data, f, was, now) if kind in VIDEOS else in_jpeg(data, was, now) if kind == "jpeg" else in_heif(data, was, now)
    except (IndexError, KeyError, ValueError, struct.error, OverflowError):
        return []
    # A photo has to say when it was taken, and not only when it was edited.
    if kind in PHOTOS and files.read_exif(path).get("taken_at", was).replace(microsecond=0) != was.replace(microsecond=0):
        return []
    changes = sorted({c for c in found if c[1] != c[2]})
    if not changes or any(len(old) != len(new) for _, old, new in changes) or any(a[0] + len(a[1]) > b[0] for a, b in zip(changes, changes[1:])):
        return []
    # An original that's read-only makes a copy that is too.
    os.chmod(path, st.st_mode | stat.S_IWUSR)
    try:
        with open(path, "r+b") as f:
            for where, _, new in changes:
                f.seek(where)
                f.write(new)
    finally:
        os.chmod(path, st.st_mode)
    if kind in PHOTOS and files.read_exif(path).get("taken_at", was).replace(microsecond=0) != now.replace(microsecond=0):
        write_back(path, changes, st.st_mode)
        return []
    return changes


def write_back(path, changes, mode):
    os.chmod(path, mode | stat.S_IWUSR)
    with open(path, "r+b") as f:
        for where, old, _ in changes:
            f.seek(where)
            f.write(old)
    os.chmod(path, mode)
