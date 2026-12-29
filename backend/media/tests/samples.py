"""Makes small files of the kinds phones, cameras and Macs make. Everything in them is generated."""
import io
import struct
import zlib
from fractions import Fraction

import av
import numpy as np
import pillow_heif
from PIL import Image

from .base import exif_for

# Four corners: red, green, blue and light gray. Enough to see color, rotation and mirroring.
CORNERS = [(230, 40, 40), (40, 200, 60), (40, 60, 220), (200, 200, 200)]


def corners(size=(600, 400)):
    w, h = size
    a = np.zeros((h, w, 3), np.uint8)
    a[:h // 2, :w // 2], a[:h // 2, w // 2:], a[h // 2:, :w // 2], a[h // 2:, w // 2:] = CORNERS
    return Image.fromarray(a)


def seen(im):
    """The color in the middle of each corner of a picture."""
    im = im.convert("RGB")
    return [im.getpixel((int(im.width * x), int(im.height * y))) for y in (.25, .75) for x in (.25, .75)]


def box(name, *data):
    data = b"".join(data)
    return struct.pack(">I", len(data) + 8) + name + data


class Tiff:
    """A TIFF written by hand, for RAW files that no library makes. Tags are {number: (type, values)}."""
    SIZES = {1: "B", 2: "s", 3: "H", 4: "I", 5: "II", 7: "B", 10: "ii"}

    def __init__(self, start=b"II*\0"):
        self.b = bytearray(start + bytes(4))

    def blob(self, data):
        self.b += bytes(len(self.b) % 2)
        self.b += data
        return len(self.b) - len(data)

    def tags(self, found, following=0):
        rows = []
        for tag, (kind, values) in sorted(found.items()):
            if kind == 2:
                data, count = values.encode() + b"\0", len(values) + 1
            else:
                values = values if isinstance(values, (tuple, list, bytes)) else (values,)
                per = len(self.SIZES[kind])
                data, count = b"".join(struct.pack("<" + self.SIZES[kind], *values[i:i + per]) for i in range(0, len(values), per)), len(values) // per
            rows.append(struct.pack("<HHI", tag, kind, count) + (data.ljust(4, b"\0") if len(data) <= 4 else struct.pack("<I", self.blob(data))))
        return self.blob(struct.pack("<H", len(rows)) + b"".join(rows) + struct.pack("<I", following))

    def done(self, first):
        self.b[4:8] = struct.pack("<I", first)
        return bytes(self.b)


def jpeg(size=(600, 400), **save):
    out = io.BytesIO()
    corners(size).save(out, "JPEG", quality=92, **save)
    return out.getvalue()


def shot(orientation=1, when="2026:05:01 10:00:00"):
    """The details of a photo as TIFF tags: the main list and the one inside it."""
    return {272: (2, "TEST CAM"), 274: (3, orientation)}, {36867: (2, when), 34855: (3, 200)}


def tiff(orientation=1):
    """A TIFF as Apple's Photos exports it, with everything the camera recorded."""
    t, (main, detail), im = Tiff(), shot(orientation), corners()
    return t.done(t.tags({**main, 256: (4, im.width), 257: (4, im.height), 258: (3, (8, 8, 8)), 259: (3, 1), 262: (3, 2), 273: (4, t.blob(im.tobytes())), 277: (3, 3), 278: (4, im.height),
                          279: (4, im.width * im.height * 3), 34665: (4, t.tags(detail))}))


def dng(preview=None, size=(1200, 800), orientation=1, make="TEST"):
    """A DNG as Android's camera saves it: plain sensor data, and maybe a small JPEG to look at. The scene is gray, with a bright left half."""
    t, (main, detail) = Tiff(), shot(orientation)
    w, h = size
    a = np.full((h, w), 9000, np.uint16)
    a[:, :w // 2] = 40000
    sensor = t.tags({254: (4, 0), 256: (4, w), 257: (4, h), 258: (3, 16), 259: (3, 1), 262: (3, 32803), 273: (4, t.blob(a.tobytes())), 277: (3, 1), 278: (4, h), 279: (4, w * h * 2),
                     33421: (3, (2, 2)), 33422: (1, (0, 1, 1, 2)), 50717: (4, 65535)})
    subs = [sensor]
    if preview:
        data = jpeg(preview)
        subs.append(t.tags({254: (4, 1), 256: (4, preview[0]), 257: (4, preview[1]), 258: (3, (8, 8, 8)), 259: (3, 7), 262: (3, 6), 273: (4, t.blob(data)), 277: (3, 3), 278: (4, preview[1]), 279: (4, len(data))}))
    return t.done(t.tags({**main, 271: (2, make), 254: (4, 1), 330: (4, subs), 34665: (4, t.tags(detail)), 50706: (1, (1, 4, 0, 0)), 50708: (2, "TEST CAM"), 50721: (10, (1, 1, 0, 1, 0, 1, 0, 1, 1, 1, 0, 1, 0, 1, 0, 1, 1, 1)),
                          50728: (5, (1, 1, 1, 1, 1, 1)), 50778: (3, 21)}))


def other_raw(start, orientation=1):
    """Olympus and Panasonic: a TIFF under another first word, with a full-size JPEG inside."""
    t, (main, detail) = Tiff(start), shot(orientation)
    out = t.done(t.tags({**main, 34665: (4, t.tags(detail))}))
    return out + b"\0\0" + jpeg()


def cr3(orientation=1):
    """Canon's newest RAW: boxes, with the details in three lists of tags."""
    main, detail = shot(orientation)
    place = {1: (2, "N"), 2: (5, (10, 1, 30, 1, 0, 1)), 3: (2, "W"), 4: (5, (20, 1, 15, 1, 0, 1))}
    lists = [box(name, (t := Tiff()).done(t.tags(found))) for name, found in ((b"CMT1", main), (b"CMT2", detail), (b"CMT4", place))]
    canon = box(b"uuid", bytes.fromhex("85c0b687820f11e08111f4ce462b6a48"), box(b"CNCV", b"CanonCR3"), *lists)
    return box(b"ftyp", b"crx \0\0\0\1crx isom") + box(b"moov", canon) + box(b"mdat", jpeg())


# Compressed sensor data that by chance looks like the start of a much larger JPEG. A real Fuji file had this.
SENSOR_LIKE_JPEG = b"\xff\xd8\xff\xc0\0\x11\x08\x40\0\x60\0\x03" + bytes(400)


def raf(orientation=1):
    """Fuji's RAW: a header that says where its JPEG is."""
    data = jpeg(exif=exif_for(orientation=orientation))
    return (b"FUJIFILMCCD-RAW 0201".ljust(84, b"\0") + struct.pack(">II", 160, len(data))).ljust(160, b"\0") + data + SENSOR_LIKE_JPEG


def hdr(path, transfer, primaries=9, value=.5, size=(600, 400), **save):
    """A 10-bit HEIC that's only HDR, as Canon, Sony and Mac screenshots make them: one flat gray."""
    a = np.full((size[1], size[0], 3), round(value * 65535), "<u2")
    pillow_heif.from_bytes("RGB;16", size, a.tobytes()).save(path, quality=95, color_primaries=primaries, transfer_characteristics=transfer, matrix_coefficients=9 if primaries == 9 else 1, full_range_flag=1, **save)
    return path


def png(size, rows, *extra, depth=8, color=2):
    """A PNG from its parts, so its size can be a lie."""
    def chunk(name, data):
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", *size, depth, color, 0, 0, 0)) + b"".join(chunk(*c) for c in extra) + chunk(b"IDAT", zlib.compress(rows, 1)) + chunk(b"IEND", b"")


def insert(data, where, new):
    """An MP4 or MOV with one more box at the end of the box at this path of names. Only for files whose picture data comes first."""
    data, spans, start, stop = bytearray(data), [], 0, len(data)
    for name in where:
        while data[start + 4:start + 8] != name and name != b"*":
            start += int.from_bytes(data[start:start + 4], "big")
            if start >= stop:
                raise LookupError(name)
        spans.append(start)
        stop = start + int.from_bytes(data[start:start + 4], "big")
        start += 8 + {b"stsd": 8}.get(name, 0)
    for at in spans:
        data[at:at + 4] = struct.pack(">I", int.from_bytes(data[at:at + 4], "big") + len(new))
    data[stop:stop] = new
    return bytes(data)


def clip(path, codec="libx264", pixels="yuv420p", color=None, tag=None, size=(640, 480), rate=30, seconds=1, sound=None, frame=None, about=None, log=None, place=None, portrait=False):
    """A video of four colored corners, or of `frame`, an array of 16-bit RGB. FFmpeg makes it, so it has everything a real one has."""
    frame = np.asarray(corners(size)).astype(np.uint16) * 257 if frame is None else frame
    color = color or (1, 1, 1)
    with av.open(str(path), "w") as out:
        out.metadata.update(about or {})
        stream = out.add_stream(codec, rate=rate)
        c = stream.codec_context
        c.width, c.height, c.pix_fmt, c.color_primaries, c.color_trc, c.colorspace, c.color_range = *size, pixels, *color, 1
        c.options = {"x265-params": "log-level=none"} if codec == "libx265" else {}
        if tag:
            c.codec_tag = tag
        voice = out.add_stream(sound, rate=48000) if sound else None
        if voice:
            voice.codec_context.layout = "mono"
        for i in range(rate * seconds):
            f = av.VideoFrame.from_ndarray(frame, format="rgb48le").reformat(format=pixels, dst_colorspace=color[2], dst_color_range=1)
            f.pts, f.time_base, f.color_primaries, f.color_trc, f.colorspace, f.color_range = i, Fraction(1, rate), *color, 1
            out.mux(stream.encode(f))
        out.mux(stream.encode())
        if voice:
            wave = av.AudioFrame.from_ndarray((np.sin(np.arange(48000 * seconds) / 17) * 9000).astype(np.int16)[None], format="s16", layout="mono")
            wave.sample_rate, wave.pts = 48000, 0
            same = av.AudioResampler(format=voice.codec_context.format, layout="mono", rate=48000, frame_size=960)
            for f in same.resample(wave) + same.resample(None):
                out.mux(voice.encode(f))
            out.mux(voice.encode())
    data = path.read_bytes()
    if log:
        data = insert(data, (b"moov", b"trak", b"mdia", b"minf", b"stbl", b"stsd", b"*"), box(b"logs", log))
    if place:
        data = insert(data, (b"moov", b"udta"), box(b"\xa9xyz", struct.pack(">HH", len(place), 0x15C7), place))
    if portrait:
        # Phones store video lying down, with how to turn it in each track.
        at = data.index(b"tkhd") + 4 + 40
        data = data[:at] + struct.pack(">9i", 0, 1 << 16, 0, -(1 << 16), 0, 0, size[1] << 16, 0, 1 << 30) + data[at + 36:]
    path.write_bytes(data)
    return path


def elsewhere(path, other):
    """A movie without any picture of its own: it only says which file has it. `other` is a clip made here, as an address."""
    data = other.read_bytes()
    start = data.index(b"moov") - 4
    data = data[:int.from_bytes(data[:4], "big")] + data[start:start + int.from_bytes(data[start:start + 4], "big")]
    # What says that the picture is in this same file gets the address of the other, right behind it.
    address, at = other.as_uri().encode() + b"\0", data.index(b"url \0\0\0\1") - 4
    data = insert(data, (b"moov", b"trak", b"mdia", b"minf", b"dinf", b"dref"), address)
    path.write_bytes(data[:at] + struct.pack(">I4sI", 12 + len(address), b"url ", 0) + data[at + 12:])
    return path


def bars(values, size=(640, 480)):
    """Gray bars with these stored values, from 0 to 1."""
    a = np.zeros((size[1], size[0]))
    for i, v in enumerate(values):
        a[:, i * size[0] // len(values):(i + 1) * size[0] // len(values)] = v
    return np.repeat((a * 65535 + .5).astype(np.uint16)[..., None], 3, 2)


def grays(im, n):
    im = im.convert("RGB")
    return [im.getpixel((int((i + .5) * im.width / n), im.height // 2))[1] for i in range(n)]
