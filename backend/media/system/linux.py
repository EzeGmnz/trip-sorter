"""A Linux server's side of `system`: the basics, with OpenCV for pictures and FFmpeg for video.

`stream` takes the same commands as `helper.swift` and gives the same answers, except for what a server can't do. It has no
camera, no Trash and no names for places yet, and it says so instead of guessing.

Good to know:
- `Media.fingerprint` from a Mac and from Linux can't be compared. A library that moves between them has to be analyzed again.
- Anywhere but on a Mac, `SORTER_INBOX` is the only folder that can be imported from. `SORTER_ADDRESS` is where people open the app, `SORTER_HOSTS` the
  names the backend answers to, and `SORTER_FACE_FINDER` the YuNet file. A Mac needs none of them.
"""
import base64
import ctypes
import io
import json
import logging
import math
import os
import re
import subprocess
import tempfile
import threading
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
from django.conf import settings
from PIL import Image

from ..auth import UserError

logger = logging.getLogger(__name__)

# YuNet finds faces. Without its file no photo has any, so a rotation the camera didn't record is mostly a guess.
FACE_FINDER = os.environ.get("SORTER_FACE_FINDER", "")
SURE = .8
# It misses close faces in a large picture and small ones in a small picture, so it looks at both sizes.
SIZES = (1280, 480)
# A face leaning further than this isn't upright, the same as on the Mac.
UPRIGHT = .8
# Similar shots are told apart by their colors and light at this size.
PRINT = 12
# FFmpeg uses every core for one video, so a second one at the same time would only take more memory.
ENCODING = threading.Semaphore(1)
mine = threading.local()


def ready():
    if not Path(FACE_FINDER).is_file():
        logger.warning("SORTER_FACE_FINDER isn't a file, so no faces will be found")


# The computer itself

def clone(src, dst):
    return not subprocess.run(["cp", "--reflink=auto", "-p", str(src), str(dst)], capture_output=True).returncode


def rename_new(src, dst):
    c = ctypes.CDLL(None, use_errno=True)
    # Both paths are whole, so the -100 for "from here" doesn't matter. The 1 is RENAME_NOREPLACE.
    if c.renameat2(-100, os.fsencode(src), -100, os.fsencode(dst), 1):
        raise OSError(ctypes.get_errno(), os.strerror(ctypes.get_errno()), str(dst))


def choose(what):
    """Nobody sits at a server, so photos come from the one folder it was given for that."""
    if what == "google":
        raise UserError("Signing in to Google isn't possible on this server yet.")
    if not settings.INBOX:
        raise UserError("This server has no folder to import from. Set SORTER_INBOX to one.")
    return str(settings.INBOX)


def may_import(path):
    """Only that folder. Anything else on a server isn't the owner's to pick from."""
    return bool(settings.INBOX) and Path(path).resolve().is_relative_to(settings.INBOX.resolve())


def drives():
    return []


def on_own_disk(path):
    """A server can't tell whose disk it is, and has no Trash."""
    return False


def address():
    return settings.ADDRESS or "http://localhost:3000"


def local_name():
    """A server that phones should trust gets HTTPS from what's in front of it."""
    return ""


def certify(name, days):
    raise UserError("This server can't make a certificate of its own.")


def open_page(url):
    raise UserError("Signing in to Google isn't possible on this server yet.")


def owner_name():
    return "Owner"


def externals(quick=False):
    raise UserError("This server can't archive on a drive yet.")


def reveal(path):
    raise UserError("This server has no screen to show it on.")


def edit(app, path):
    raise UserError("This server has no apps to edit photos with.")


def past_cache(f):
    if hasattr(os, "posix_fadvise"):
        # Only what's on the disk already is let go of.
        os.fsync(f.fileno())
        os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
    return True


def settle(f):
    os.fsync(f)


in_order = settle


def photoshop(script):
    raise UserError("Lightroom presets need Photoshop, which only runs on a Mac.")


def photoshop_runs():
    return None


def close_photoshop():
    pass


# What helper.swift answers on a Mac

def stream(command, *args, lines=()):
    if command not in COMMANDS:
        raise UserError("This server can't do that yet.")
    yield from COMMANDS[command](*args, lines=list(lines))


def upright(o, picture):
    """Faces the right way up when the picture is shown with this rotation, as [x, y, width, height, how sure]."""
    from ..files import rotated
    if not Path(FACE_FINDER).is_file():
        return []
    im, kept = np.asarray(rotated(picture, o))[:, :, ::-1], []
    # A detector can't be shared between threads.
    if not hasattr(mine, "finder"):
        mine.finder = cv2.FaceDetectorYN.create(FACE_FINDER, "", (320, 320), SURE, .3, 500)
    for size in SIZES:
        scale = min(1, size / max(im.shape[:2]))
        small = cv2.resize(im, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else im.copy()
        h, w = small.shape[:2]
        mine.finder.setInputSize((w, h))
        _, found = mine.finder.detect(small)
        for f in found if found is not None else []:
            box = [float(f[0] / w), float(f[1] / h), float(f[2] / w), float(f[3] / h), float(f[14])]
            middle = box[0] + box[2] / 2, box[1] + box[3] / 2
            again = any(k[0] < middle[0] < k[0] + k[2] and k[1] < middle[1] < k[1] + k[3] for k in kept)
            if abs(math.atan2(f[7] - f[5], f[6] - f[4])) < UPRIGHT and not again:
                kept.append(box)
    return kept


def fingerprint(picture):
    """Two pictures are as far apart as their colors and light differ in shape, from 0 to 2. Unrelated ones are around 1.4."""
    small = np.asarray(picture.resize((PRINT, PRINT), Image.Resampling.BOX), np.float32)
    small = (small - small.mean((0, 1))).flatten()
    return (small / max(float(np.linalg.norm(small)), 1e-6)).astype(np.float32).tobytes()


def look(line):
    o, path = line.split("\t", 1)
    out = {"path": path, "faces": {}, "scene": {}}
    try:
        with Image.open(path) as im:
            picture = im.convert("RGB")
    except OSError:
        return out
    # 0 is unknown, so each way a camera is held is tried.
    for way in ("1", "8", "6") if o == "0" else (o,):
        out["faces"][way] = upright(int(way), picture)
    out["print"] = base64.b64encode(fingerprint(picture)).decode()
    return out


def vision(lines):
    with ThreadPoolExecutor(max(1, (os.cpu_count() or 2) - 1)) as pool:
        yield from pool.map(look, lines)


def faces(lines):
    """Nothing here knows more about faces than the detector `faces.py` has itself, so it goes by that alone and is stricter."""
    for path in lines:
        yield {"path": path, "faces": []}


def tool(*command):
    try:
        r = subprocess.run([str(c) for c in command], capture_output=True, stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        raise UserError(f"Videos need {command[0]}, which isn't installed on this server")
    if r.returncode:
        logger.warning("%s couldn't handle a video: %s", command[0], r.stderr.decode(errors="replace")[-500:])
        raise UserError("This video can't be read. It may be damaged.")
    return r.stdout


class Clip:
    """What FFmpeg says about a video, and how to show it."""

    def __init__(self, path):
        self.path, found = path, json.loads(tool("ffprobe", "-v", "error", "-of", "json", "-show_format", "-show_streams", path))
        self.track = next((s for s in found["streams"] if s["codec_type"] == "video" and not s["disposition"].get("attached_pic")), None)
        if not self.track:
            raise UserError("No video track")
        self.tags, self.seconds = found["format"].get("tags", {}), float(found["format"].get("duration", 0))
        turn = next((s["rotation"] for s in self.track.get("side_data_list", []) if "rotation" in s), 0)
        self.size = (self.track["width"], self.track["height"])[::-1 if turn % 180 else 1]

    def fit(self, longest, even=False):
        """A filter that shrinks to this size. HDR is brought to ordinary colors too, or it would look gray. H.264 needs even sizes."""
        size = f"scale='min({longest},iw)':'min({longest},ih)':force_original_aspect_ratio=decrease{':force_divisible_by=2' if even else ''}"
        if self.track.get("color_transfer") not in ("smpte2084", "arib-std-b67"):
            return size
        return f"{size},zscale=t=linear:npl=100,format=gbrpf32le,tonemap=hable:desat=0,zscale=p=bt709:t=bt709:m=bt709:r=tv,format=yuv420p"

    def times(self):
        """When each frame shows, in seconds. Those an edit in the file leaves out don't count."""
        rows = tool("ffprobe", "-v", "error", "-select_streams", self.track["index"], "-show_entries", "packet=pts_time,flags", "-of", "csv=p=0", self.path)
        rows = [r.split(",") for r in rows.decode().split()]
        return sorted(float(r[0]) for r in rows if r[0] != "N/A" and "D" not in r[1])

    def frames(self, numbers, longest, folder):
        """Exactly these frames, by number, as PNG files."""
        wanted = "+".join(f"eq(n,{n})" for n in numbers)
        tool("ffmpeg", "-v", "error", "-i", self.path, "-map", f"0:{self.track['index']}", "-vf", f"select='{wanted}',{self.fit(longest)}",
             "-fps_mode", "passthrough", "-frames:v", len(numbers), f"{folder}/%d.png")
        return sorted(Path(folder).glob("*.png"), key=lambda p: int(p.stem))


def created(tags):
    """When a video was taken. An iPhone adds the local time. Others only have UTC, with parts of a second the app doesn't expect."""
    when = tags.get("com.apple.quicktime.creationdate") or tags.get("creation_time", "")
    return re.sub(r"\.\d+", "", when)


def video(path, folder, count, lines):
    clip, saved = Clip(path), []
    for i in range(count):
        out = Path(folder) / f"frame{i}.jpg"
        png = tool("ffmpeg", "-v", "error", "-ss", clip.seconds * (i + .5) / count, "-i", path, "-map", f"0:{clip.track['index']}",
                   "-frames:v", 1, "-vf", clip.fit(2048), "-c:v", "png", "-f", "image2pipe", "-")
        if png:
            out.write_bytes(jpeg(png))
            saved.append(str(out))
    play = Path(folder) / "play.mp4"
    part = play.with_name(".play.part.mp4")
    with ENCODING:
        tool("ffmpeg", "-v", "error", "-y", "-i", path, "-map", f"0:{clip.track['index']}", "-map", "0:a:0?", "-vf", clip.fit(1280, even=True), "-c:v", "libx264",
             "-preset", "veryfast", "-crf", 23, "-pix_fmt", "yuv420p", "-c:a", "aac", "-map_metadata", -1, "-movflags", "+faststart", part)
    os.replace(part, play)
    known = {"created": created(clip.tags), "camera": clip.tags.get("com.apple.quicktime.model"), "live_id": clip.tags.get("com.apple.quicktime.content.identifier"),
             "location": clip.tags.get("com.apple.quicktime.location.ISO6709") or clip.tags.get("location")}
    yield {"duration": clip.seconds, "width": clip.size[0], "height": clip.size[1], "frames": saved, "proxy": True, **{k: v for k, v in known.items() if v}}


def jpeg(png, quality=88):
    out = io.BytesIO()
    with Image.open(io.BytesIO(png)) as im:
        im.convert("RGB").save(out, "JPEG", quality=quality)
    return out.getvalue()


def moments(path, folder, count, lines):
    clip = Clip(path)
    times = clip.times()
    # A short clip can have fewer frames than places to look.
    numbers = sorted({max(0, bisect_right(times, clip.seconds * (i + .5) / count) - 1) for i in range(count)}) if times else []
    with tempfile.TemporaryDirectory() as temp:
        made = clip.frames(numbers, 1024, temp) if numbers else []
        for i, png in enumerate(made):
            (Path(folder) / f"moment-{i}.jpg").write_bytes(jpeg(png.read_bytes(), 60))
    yield {"at": [times[n] for n in numbers[:len(made)]], "width": clip.size[0], "height": clip.size[1]}


def moment(path, out, seconds, lines):
    clip = Clip(path)
    number = max(0, bisect_right(clip.times(), seconds + .0005) - 1)
    with tempfile.TemporaryDirectory() as temp:
        made = clip.frames([number], 100_000, temp)
        if not made:
            raise UserError("That frame couldn't be read")
        Path(out).write_bytes(made[0].read_bytes())
    yield {"ok": True}


def video_share(path, out, lines):
    """The picture and sound as they are, without the place or anything else written in the file."""
    clip = Clip(path)
    tool("ffmpeg", "-v", "error", "-y", "-i", path, "-map", f"0:{clip.track['index']}", "-map", "0:a:0?", "-c", "copy",
         "-map_metadata", -1, "-map_chapters", -1, "-f", "mov", out)
    yield {"ok": True}


def places(lines):
    """No names yet. The owner can still write them, and nothing about the photos is sent anywhere."""
    for i, _ in enumerate(lines):
        yield {"key": i, "name": ""}


def camera_list(lines):
    yield {"cameras": []}


def no_camera(*args, lines):
    raise UserError("A camera can't be connected to a server. Copy its files here instead.")


def no_still(*args, lines):
    raise UserError("This kind of photo can only be opened on a Mac for now")


def no_convert(*args, lines):
    """`media/ffmpeg.py` converts videos here instead."""
    raise UserError("This server converts videos with FFmpeg")


def no_journey(*args, lines):
    raise UserError("The video of a journey can only be made on a Mac for now. The page works here.")


def no_trash(lines):
    raise UserError("This server has no Trash, so rejected photos stay in the trip's Rejects folder.")


COMMANDS = {"vision": vision, "faces": faces, "video": video, "moments": moments, "moment": moment, "video-share": video_share, "places": places, "trash": no_trash,
            "still": no_still, "journey-video": no_journey, "video-convert": no_convert,
            "camera-list": camera_list, "camera-fetch": no_camera, "packages": no_trash, "camera-check": no_camera, "camera-free": no_camera}
