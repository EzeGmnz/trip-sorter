"""What a file really is, whatever its name says, and what can be done with it. FORMATS.md has the whole table.

Doesn't use Django, because `ffmpeg.py` runs on its own.

Good to know:
- What's inside a file decides what it is, never its name. `kind_of` only knows the name, so use `accept` or `what`.
- `room` limits how many pixels are being opened at once, and `ahead.MOST` how many are drawn. Always take `ahead`'s first, or they could wait for each
  other forever.
- Never show or share HDR or log pictures as they are.
"""
import re
import struct
import threading
import zlib
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from PIL import Image, UnidentifiedImageError

RAW = {".nef", ".nrw", ".arw", ".sr2", ".srf", ".cr2", ".cr3", ".crw", ".dng", ".gpr", ".raf", ".orf", ".rw2", ".rwl", ".pef", ".srw",
       ".3fr", ".fff", ".iiq", ".erf", ".kdc", ".dcr", ".mrw", ".x3f"}
PHOTO = RAW | {".jpg", ".jpeg", ".jpe", ".jfif", ".heic", ".heif", ".hif", ".heics", ".avif", ".jxl", ".png", ".gif", ".webp", ".tif", ".tiff", ".bmp", ".jp2"}
VIDEO = {".mov", ".qt", ".mp4", ".m4v", ".3gp", ".3g2", ".mkv", ".webm", ".avi", ".mts", ".m2ts", ".m2t", ".mpg", ".mpeg", ".wmv"}
SIDECARS = {".xmp", ".aae"}
# Pillow can open far more, like PostScript, which runs programs. Only what a camera, a phone or a Mac makes gets in.
PILLOW = ("JPEG", "PNG", "GIF", "TIFF", "WEBP", "AVIF", "HEIF", "JPEG2000", "BMP")
Image.init()
# How much of a file says what it is. MPEG has a mark every 188 or 192 bytes.
HEAD = 600
# Phones make up to 200 megapixels. A file that claims far more would fill the memory.
MOST_PIXELS = 250_000_000
# How many pixels may be open at once, which is about 3 GB.
ROOM = 400_000_000
PQ, HLG = 16, 18

# How to tell each kind by its first bytes, its ending, and whether it's a photo or a video.
ENDINGS = {"jpeg": ".jpg", "png": ".png", "gif": ".gif", "webp": ".webp", "avif": ".avif", "heif": ".heic", "tiff": ".tif", "jxl": ".jxl", "jp2": ".jp2",
           "bmp": ".bmp", "raw": "", "mp4": ".mp4", "mov": ".mov", "3gp": ".3gp", "mkv": ".mkv", "webm": ".webm", "avi": ".avi", "ts": ".mts", "mpg": ".mpg", "wmv": ".wmv"}
VIDEOS = {"mp4", "mov", "3gp", "mkv", "webm", "avi", "ts", "mpg", "wmv"}
# What Google Photos takes as it is, from its list of accepted files. It says "some RAW files", so those go as JPEGs.
GOOGLE = {"jpeg", "png", "gif", "webp", "avif", "heif", "mp4", "mov", "3gp", "mkv", "avi", "ts", "mpg", "wmv"}
GOOGLE_PHOTO, GOOGLE_VIDEO = 200_000_000, 10_000_000_000
# Made for editing. Google doesn't say it plays them, and they're huge.
EDITING = {"apco", "apcs", "apcn", "apch", "ap4h", "ap4x", "aprn", "aprh", "apv1"}

NOT_MEDIA = {
    ".thm": "It's a small preview a camera made for a video, not a photo of its own",
    ".lrv": "It's a small copy a camera made of a video, and the full video is a file of its own",
    ".xmp": "It holds edits or details for a photo that isn't next to it",
    ".aae": "It holds edits made in Apple's Photos for a photo that isn't next to it",
    **dict.fromkeys((".psd", ".psb", ".ai", ".afphoto", ".xcf", ".lrcat"), "It's a project from an editing app. Export it as a JPEG to add it"),
    **dict.fromkeys((".m4a", ".mp3", ".wav", ".aac", ".caf", ".amr", ".opus", ".ogg", ".flac"), "It's a sound recording"),
    **dict.fromkeys((".pdf", ".doc", ".docx", ".pages", ".txt", ".rtf", ".html", ".htm", ".csv", ".json", ".gpx", ".kml"), "It's a document, not a photo or a video"),
    **dict.fromkeys((".zip", ".rar", ".7z", ".tar", ".gz", ".dmg", ".iso"), "Unpack it first, then add the folder"),
    **dict.fromkeys((".ctg", ".bdm", ".cpi", ".mpl", ".bim", ".ind", ".inp", ".int", ".bdmv", ".xml", ".dat", ".bin", ".log"), "It's a camera's own bookkeeping"),
    **dict.fromkeys((".insv", ".360", ".braw", ".r3d", ".crm"), "This kind of camera file needs its maker's app. Export it as an MP4 to add it"),
}


class Unreadable(ValueError):
    """Why a file can't be opened, in words that help."""


def ending(path):
    return Path(path).suffix.lower()


def kind_of(name):
    """What its name says it is. What's inside it decides, when that's at hand."""
    return "photo" if ending(name) in PHOTO else "video" if ending(name) in VIDEO else None


def sniff(b):
    """What a file is by its first bytes, or "" when they don't say."""
    if b.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if b.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if b.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if b.startswith(b"RIFF"):
        return {b"WEBP": "webp", b"AVI ": "avi"}.get(b[8:12], "")
    if b.startswith((b"II*\0", b"MM\0*", b"II+\0", b"MM\0+")):
        return "tiff"
    if b.startswith((b"IIRO", b"IIRS", b"MMOR", b"IIU\0", b"FUJIFILMCCD-RAW", b"FOVb", b"\0MRM")) or b[6:14] == b"HEAPCCDR":
        return "raw"
    if b.startswith((b"\xff\x0a", b"\0\0\0\x0cJXL \r\n\x87\n")):
        return "jxl"
    if b.startswith((b"\0\0\0\x0cjP  \r\n\x87\n", b"\xff\x4f\xff\x51")):
        return "jp2"
    if b[4:8] == b"ftyp":
        return brand(b)
    if b[4:8] in (b"moov", b"mdat", b"wide", b"free", b"skip", b"pnot"):
        return "mov"
    if b.startswith(b"\x1aE\xdf\xa3"):
        return "webm" if b"webm" in b[:80] else "mkv"
    if b.startswith(b"\0\0\1\xba"):
        return "mpg"
    if b.startswith(b"0&\xb2u\x8ef\xcf\x11"):
        return "wmv"
    if len(b) >= 389 and any(all(b[at + n * step] == 0x47 for n in range(3)) for at, step in ((0, 188), (4, 192))):
        return "ts"
    if b.startswith(b"BM") and b[6:10] == b"\0\0\0\0" and len(b) > 26:
        return "bmp"
    return ""


def brand(b):
    """Photos and videos of the last ten years share one container, and say which they are at the start."""
    major, every = b[8:12], {b[i:i + 4] for i in range(8, min(struct.unpack_from(">I", b)[0], len(b)), 4) if i != 12}
    if major == b"crx ":
        return "raw"
    if {b"avif", b"avis"} & every:
        return "avif"
    if major in (b"heic", b"heix", b"heim", b"heis", b"hevc", b"hevx", b"mif1", b"mif2", b"mif3", b"msf1", b"heif", b"avci", b"MiHB", b"MiHE"):
        return "heif"
    if major in (b"M4A ", b"M4B ", b"M4P ", b"F4A "):
        return "sound"
    return "mov" if major == b"qt  " else "3gp" if major.startswith((b"3g", b"3G")) else "mp4"


def head(path):
    with open(path, "rb") as f:
        return f.read(HEAD)


def accept(name, first):
    """("photo" or "video", "") for a file that can come in, or (None, why it's left out). `first` is None when it can't be looked at yet."""
    end, kind = ending(name), kind_of(name)
    if first == b"":
        return None, "It's empty: 0 bytes. Copy it again from where it came from"
    if end in NOT_MEDIA:
        return None, NOT_MEDIA[end]
    found = sniff(first or b"")
    if found in ENDINGS:
        return "video" if found in VIDEOS else "photo", ""
    if found == "sound":
        return None, NOT_MEDIA[".m4a"]
    # One with the right name that's damaged still comes in, so that it shows as one that couldn't be opened.
    return (kind, "") if kind else (None, f"The app doesn't know {f'{end} files' if end else 'what this is, because its name has no ending'}")


def what(path):
    """What a file on disk is. Most RAW files start like a TIFF, so their name or the mark of a DNG has to say which they are."""
    found = sniff(head(path))
    return "raw" if found == "tiff" and (ending(path) in RAW or is_dng(path)) else found


def is_dng(path):
    with open(path, "rb") as f:
        order = "<" if f.read(2) == b"II" else ">"
        f.seek(4)
        f.seek(struct.unpack(order + "I", f.read(4).ljust(4, b"\0"))[0])
        tags = f.read(2 + 12 * struct.unpack(order + "H", f.read(2).ljust(2, b"\0"))[0])
    return any(tags[i:i + 2] == struct.pack(order + "H", 50706) for i in range(0, len(tags), 12))


def is_raw(path):
    found = what(path)
    return found == "raw" or (not found and ending(path) in RAW)


# Room in memory

BUSY, open_now = threading.Condition(), 0


@contextmanager
def room(size, share=1):
    """Wait until there's memory for a picture of this size, because many are opened at once. One that no camera makes is refused."""
    global open_now
    pixels = size[0] * size[1]
    if pixels > MOST_PIXELS:
        raise Unreadable(f"It says it's {size[0]:,} by {size[1]:,} pixels, far more than any phone or camera makes, so it wasn't opened")
    pixels *= share
    with BUSY:
        BUSY.wait_for(lambda: not open_now or open_now + pixels <= ROOM)
        open_now += pixels
    try:
        yield
    finally:
        with BUSY:
            open_now -= pixels
            BUSY.notify_all()


def why(e):
    """What went wrong with a file, in words that help, or "" when the error already says it."""
    text = str(e).lower()
    if isinstance(e, Unreadable):
        return ""
    if isinstance(e, UnidentifiedImageError):
        return "It's damaged, or it isn't really a photo."
    if isinstance(e, Image.DecompressionBombError):
        return "It says it's far larger than any phone or camera makes, so it wasn't opened."
    if isinstance(e, MemoryError):
        return "There wasn't enough memory to open it. Close other apps and add the same folder again."
    if any(t in text for t in ("truncated", "broken data stream", "unrecognized data stream", "end of file", "cut off", "not enough data", "extends past")):
        return "It's cut off, so part of it is missing. If the camera, card or phone still has it, copy it again."
    if isinstance(e, (OSError, SyntaxError, struct.error, zlib.error, EOFError)) and not getattr(e, "errno", None) or any(t in text for t in ("decod", "decompress", "invalid input")):
        return "It's damaged. If the camera, card or phone still has it, copy it again."
    return ""


# Boxes: how HEIC, AVIF, JPEG XL, CR3, MP4 and MOV are built

def boxes(f, start, end):
    """(name, where its contents start, where they end) of each box. One that ends too late is cut off, or isn't a box."""
    while start + 8 <= end:
        f.seek(start)
        size, name = struct.unpack(">I4s", f.read(8))
        inside = start + 8
        if size == 1:
            size, inside = int.from_bytes(f.read(8), "big"), start + 16
        stop = start + size if size else end
        if stop < inside:
            return
        yield name, inside, stop
        start = stop


def inside(f, span, *names):
    """Every box at this path of names, like moov, trak, mdia."""
    if not names:
        return [span]
    skip = {b"meta": 4, b"stsd": 8}
    found = [(a, b) for name, a, b in boxes(f, *span) if name == names[0] and b <= span[1]]
    return [x for a, b in found for x in inside(f, (a + skip.get(names[0], 0) * (len(names) > 1), b), *names[1:])]


def size_of(f):
    return f.seek(0, 2)


def read(f, span, most=1 << 20):
    f.seek(span[0])
    return f.read(min(span[1] - span[0], most))


def whole(path):
    """Say so when a file stops too early. Some readers show what's there of one, and nobody would notice the rest is missing."""
    kind = what(path)
    if kind not in ("mp4", "mov", "3gp", "heif", "avif"):
        return
    with open(path, "rb") as f:
        end = size_of(f)
        # Phones add notes of their own after the last box, so only the ones that matter count.
        found = [(name, stop) for name, _, stop in boxes(f, 0, end) if name in (b"moov", b"moof", b"mdat", b"meta")]
    if any(stop > end for _, stop in found) or (kind in VIDEOS and not any(name == b"moov" for name, _ in found)):
        raise Unreadable(f"This {'video' if kind in VIDEOS else 'photo'} is cut off: the copy or the recording stopped early. If the camera, card or phone still has it, copy it again.")


def video_look(path):
    """How a video is stored: codec, transfer (16 is PQ, 18 is HLG), and the kind of log picture if it's one. Unknown ones are empty."""
    out = SimpleNamespace(codec="", transfer=0, log="")
    if what(path) not in ("mp4", "mov", "3gp"):
        return out
    with open(path, "rb") as f:
        for media in inside(f, (0, size_of(f)), b"moov", b"trak", b"mdia"):
            if not any(read(f, s)[8:12] == b"vide" for s in inside(f, media, b"hdlr")):
                continue
            for span in inside(f, media, b"minf", b"stbl", b"stsd"):
                b = read(f, (span[0] + 8, span[1]))
                out.codec = out.codec or b[4:8].decode("latin-1")
                if (at := b.find(b"colrnclx")) >= 0 or (at := b.find(b"colrnclc")) >= 0:
                    out.transfer = int.from_bytes(b[at + 10:at + 12], "big")
                if (at := b.find(b"logs")) >= 4:
                    name = b[at + 4:at - 4 + int.from_bytes(b[at - 4:at], "big")].decode("latin-1").strip("\0")
                    # Apple Log 2 has the same curve in a wider space of colors.
                    out.log = "apple2" if "wide-gamut" in name or name.endswith("2") else "apple"
    return out


# Color

def cicp(im, path):
    """(primaries, transfer) as numbers from ITU-T H.273, for a photo whose color isn't in a normal profile. None when it is, or when nothing says."""
    icc, found = im.info.get("icc_profile"), None
    if im.format == "PNG":
        found = png_color(path)
    if not found and icc:
        found = icc_color(icc)
    elif im.format == "HEIF" and not icc:
        n = im.info.get("nclx_profile") or {}
        found = n.get("color_primaries"), n.get("transfer_characteristics")
    elif im.format == "AVIF" and not icc:
        with open(path, "rb") as f:
            colors = [read(f, s, 12) for s in inside(f, (0, size_of(f)), b"meta", b"iprp", b"ipco", b"colr")]
        found = next((struct.unpack_from(">HH", c, 4) for c in colors if c.startswith(b"nclx")), None)
    return found if found and found[0] else None


def png_color(path):
    with open(path, "rb") as f:
        f.seek(8)
        for _ in range(100):
            first = f.read(8)
            if len(first) < 8 or first[4:] == b"IDAT":
                return None
            size = int.from_bytes(first[:4], "big")
            if first[4:] == b"cICP":
                return tuple(f.read(2))
            f.seek(size + 4, 1)


def icc_color(icc):
    """A profile for HDR says so in a tag that older color engines ignore, and they clip it."""
    for i in range(min(int.from_bytes(icc[128:132], "big"), 100)):
        if icc[132 + 12 * i:136 + 12 * i] == b"cicp":
            at = int.from_bytes(icc[136 + 12 * i:140 + 12 * i], "big")
            return tuple(icc[at + 8:at + 10]) or None


def is_hdr(im, path):
    return (cicp(im, path) or (0, 0))[1] in (PQ, HLG)


# What a photo or video can be used for as it is

def travels(path, kind):
    """The ending for an exact copy that Google Photos takes and other people can open, or "" when it needs converting."""
    found, size = what(path), Path(path).stat().st_size
    if kind == "video" and not found:
        # Something rare that opened all the same.
        return ending(path)
    if found not in GOOGLE or size > (GOOGLE_VIDEO if kind == "video" else GOOGLE_PHOTO):
        return ""
    if kind == "video":
        look = video_look(path)
        if look.codec in EDITING or look.log:
            return ""
    elif found in ("png", "avif", "heif"):
        with Image.open(path, formats=PILLOW) as im:
            # A picture that's only HDR looks gray and flat wherever HDR isn't understood. One with a gain map is a normal photo underneath.
            if is_hdr(im, path):
                return ""
    # A photo saved under the wrong name gets the right one, because Google goes by it.
    right = {"jpeg": {".jpg", ".jpeg"}, "heif": {".heic", ".heif"}, "mp4": {".mp4", ".m4v"}, "3gp": {".3gp", ".3g2"}, "ts": {".mts", ".m2ts", ".m2t"}, "mpg": {".mpg", ".mpeg"}}
    return ending(path) if ending(path) in right.get(found, ()) else ENDINGS[found]


# Dates for files that don't hold one

NAMED = re.compile(r"(?<!\d)(20\d\d)[-_.]?(\d\d)[-_.]?(\d\d)(?:(?:[-_ T.]| at )+(\d\d?)[-_.:hH]?(\d\d)[-_.:mM]?(\d\d)(?:\d{3})?\s?([AP]M)?)?(?!\d)")


def named_time(name):
    """When a file was made by its name, like Screenshot_20260501-101112.png. Returns (time, whether it has the time of day)."""
    m = NAMED.search(Path(name).name)
    if not m:
        return None, False
    try:
        if not m[4]:
            return datetime(int(m[1]), int(m[2]), int(m[3]), 12), False
        hour = int(m[4]) % 12 + 12 * (m[7] == "PM") if m[7] else int(m[4])
        return datetime(int(m[1]), int(m[2]), int(m[3]), hour, int(m[5]), int(m[6])), True
    except ValueError:
        return None, False


def file_time(path):
    """The best guess for a photo that doesn't say when it was taken: its name, then the date of the file."""
    saved = datetime.fromtimestamp(Path(path).stat().st_mtime)
    named, exact = named_time(path)
    if not named:
        return saved
    if exact and Path(path).name.startswith("PXL_"):
        # Pixel phones name files by the time in London without summer time.
        return named + (datetime.fromtimestamp(named.timestamp()).astimezone().utcoffset() or timedelta())
    return named if exact or named.date() != saved.date() else saved


def video_time(utc, name, seconds=0):
    """The local time of a video that only recorded the time without a zone. Its name often has the local time, which then differs by whole quarters of an hour."""
    local, exact = named_time(name)
    if exact and not Path(name).name.startswith("PXL_"):
        off = local - utc
        quarters = timedelta(minutes=15 * round(off / timedelta(minutes=15)))
        # Some phones write when it ended instead of when it started.
        if abs(off) <= timedelta(hours=14, minutes=5) and abs(off - quarters) <= timedelta(seconds=min(60 + (seconds or 0), 300)):
            return local
    return utc + (utc.astimezone().utcoffset() or timedelta())
