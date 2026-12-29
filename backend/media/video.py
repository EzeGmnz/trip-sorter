"""Opens and converts any video. macOS does most of it, because it's faster and knows Apple's formats best. FFmpeg does the rest."""
import json
import logging
import subprocess
import sys

from django.conf import settings

from . import formats, helper
from .auth import UserError

logger = logging.getLogger(__name__)
# Longer than getting a long 4K video ready takes, so only one that's stuck reaches it.
PATIENCE = 3600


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
    return sys.platform == "darwin" and not formats.video_look(path).log


def convert(path, out, private, created=None):
    """A full-size copy that plays everywhere. A private one has normal colors and says nothing about where or when. The other keeps HDR if macOS makes it."""
    formats.whole(path)
    if by_mac(path):
        try:
            helper.run("video-convert", path, out, "private" if private else "full")
            return
        except UserError:
            out.unlink(missing_ok=True)
    about = {} if private or not created else {"creation_time": created.astimezone().isoformat()}
    ffmpeg("convert", path, out, json.dumps(about))


def ffmpeg(*args):
    try:
        r = subprocess.run([sys.executable, "-m", "media.ffmpeg", *map(str, args)], cwd=settings.BASE_DIR, capture_output=True, text=True, timeout=PATIENCE)
        out = json.loads(r.stdout.splitlines()[-1])
    except subprocess.TimeoutExpired:
        raise UserError("It took too long to open, so it may be damaged")
    except (IndexError, ValueError):
        raise UserError("It's so damaged that it can't be opened. If the camera, card or phone still has it, copy it again.")
    if "error" in out:
        logger.warning("FFmpeg couldn't open a video: %s", (r.stderr.strip().splitlines() or ["no reason given"])[-1])
        raise UserError(out["error"])
    return out
