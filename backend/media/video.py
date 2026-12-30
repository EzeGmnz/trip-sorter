"""Opens and converts any video. macOS does most of it, because it's faster and knows Apple's formats best. FFmpeg does the rest.

Good to know:
- A movie can say that its picture is in another file, and macOS then opens that one, wherever it is. In `helper.swift`, open videos only with `opened`,
  which refuses those. The option for it that AVFoundation has doesn't stop exports. FFmpeg never follows them unless `enable_drefs` is on, and `ALONE` in
  `ffmpeg.py` keeps out lists that name other files.
- `play.mp4` goes to everyone who sorts, so it never says where a video was made. `analysis.forget_places` cleans ones from before that when the worker
  starts.
"""
import json
import logging
import os
import select
import subprocess
import sys
import tempfile

from django.conf import settings

from . import formats, helper, system
from .auth import UserError

logger = logging.getLogger(__name__)
# FFmpeg says it's still working every second or so. After this many seconds of silence it's stuck.
PATIENCE = 120


class Stopped(Exception):
    """Nobody waits for it anymore."""


def read(path, folder, count):
    """Details, a few frames and a small copy to play, as {"duration", "width", "height", "frames", "proxy"...}."""
    formats.whole(path)
    found = None
    if by_mac(path):
        try:
            found = helper.run("video", path, folder, count)[-1]
        except UserError:
            pass
        if found and found["frames"] and found.get("proxy"):
            return found
    try:
        return {**ffmpeg("video", path, folder, count), **{k: v for k, v in (found or {}).items() if v and k not in ("frames", "proxy", "duration")}}
    except UserError:
        # Its pictures are enough to sort it.
        if found and found["frames"]:
            return found
        raise


def by_mac(path):
    """macOS shows a log video as flat as it was recorded, so FFmpeg gives those their colors."""
    return system.MAC and not formats.video_look(path).log


def convert(path, out, private, created=None, look=None, place=None):
    """A full-size copy that plays everywhere. A private one has normal colors and says nothing about where or when. The other keeps HDR if macOS makes it.

    With a look it always has normal colors, and only FFmpeg makes it.
    """
    formats.whole(path)
    if by_mac(path) and not look:
        try:
            helper.run("video-convert", path, out, "private" if private else "full")
            return
        except UserError:
            out.unlink(missing_ok=True)
    about = {} if private or not created else {"creation_time": created.astimezone().isoformat()}
    if place and not private:
        about["location"] = "%+08.4f%+09.4f/" % place
    ffmpeg("convert", path, out, json.dumps({"about": about, "look": look}))


def about(path):
    """What `clips.py` has to know about a video."""
    formats.whole(path)
    return ffmpeg("about", path, "-", "-")


def share(path, out, job, gone=None):
    """One video for Instagram, as `clips.job` says. Raises `Stopped` once `gone` says so."""
    formats.whole(path)
    return ffmpeg("share", path, out, json.dumps(job), gone=gone)


def smaller(path, out, most_bytes):
    """A copy of a video the app made itself, of at most about this size."""
    ffmpeg("smaller", path, out, most_bytes)


def frames(path, out, *shares):
    """Saves some frames with their values as they're stored, for trying looks on. Returns how it holds its colors."""
    formats.whole(path)
    return ffmpeg("frame", path, out, ",".join(map(str, shares)))


def ffmpeg(*args, gone=None):
    with tempfile.TemporaryFile() as notes:
        p = subprocess.Popen([sys.executable, "-m", "media.ffmpeg", *map(str, args)], cwd=settings.BASE_DIR, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=notes)
        said = b""
        try:
            while True:
                if not select.select([p.stdout], [], [], PATIENCE)[0]:
                    raise UserError("It took too long to open, so it may be damaged")
                if not (more := os.read(p.stdout.fileno(), 1 << 16)):
                    break
                said += more
                # It says something every second, so this is asked as often.
                if gone and gone() and not said.strip():
                    raise Stopped
        finally:
            if p.poll() is None and not said.strip():
                p.kill()
            p.stdout.close()
            p.wait()
        notes.seek(0)
        reason = notes.read().decode(errors="replace").strip().splitlines()
    try:
        out = json.loads(said)
    except ValueError:
        out = {"error": "It's so damaged that it can't be opened. If the camera, card or phone still has it, copy it again."}
    if "error" in out:
        logger.warning("FFmpeg couldn't open a video: %s", (reason or ["no reason given"])[-1])
        raise UserError(out["error"])
    return out
