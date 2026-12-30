"""Decides how a video is made for Instagram: how fast it plays, in which pieces, how large and with how many bits. `ffmpeg.py` then makes it.

Doesn't use Django, because `ffmpeg.py` runs on its own. `facts` is what `ffmpeg.py` says about a video: size, seconds, rate, hdr, log, bits, sound and slow.

Good to know:
- iPhones write `com.apple.quicktime.full-frame-rate-playback-intent` as 0 for slow motion. `Media.slow` is what the owner said, and wins.
- A video is always a post of its own, because Instagram makes a reel of it, and a story too. A long one is several files in `Stories`.
"""
import math
from fractions import Fraction

from .platforms import LIMITS, RATES, SOUND_RATE, VIDEO_RATE, around_whole, video_size, whole_box

# Rates as cameras write them. Television's are a thousandth slower.
EXACT = tuple(sorted([Fraction(n) for n in RATES] + [Fraction(n * 1000, 1001) for n in (24, 30, 60)]))
# From here on a phone may have meant it as slow motion.
FAST = 90
# Part of what every video for Instagram is made from. It goes up when they start coming out differently.
VERSION = 1
# Encoders aim near a size and don't hit it exactly.
SPARE = .92


def pace(facts, slow=None):
    """(frames a second, how many times slower it plays). Frames are only repeated or left out, never made up.

    `slow` is what the owner said. Without that, only what the phone meant as slow motion becomes it.
    """
    rate = facts["rate"] or 30
    if rate >= FAST:
        # 100 is what 25 and 50 come from, and 120 and 240 what 30 and 60 do.
        tens = abs(rate / 100 - round(rate / 100)) < .03 and round(rate / 100) in (1, 2)
        if facts["slow"] if slow is None else slow:
            return (Fraction(25), rate / 25) if tens else (Fraction(30), rate / 30)
        return Fraction(50 if tens else 60), 1
    near = min(EXACT, key=lambda r: abs(float(r) - rate))
    if abs(float(near) - rate) < .004 * rate:
        return near, 1
    if rate < 23:
        # A time-lapse with few frames: each is shown for longer.
        return Fraction(rate).limit_denominator(100) * math.ceil(23 / rate), 1
    # Phones slow down in the dark, so a video meant as 30 has a few less.
    return next((Fraction(r) for r in RATES if r >= rate - .3), Fraction(60)), 1


def length(facts, slow=None):
    """How long it plays, in seconds."""
    return facts["seconds"] * pace(facts, slow)[1]


def pieces(facts, target, slow=None):
    """The parts a clip is made in, as (start, end) in seconds of how it plays. They're as long as each other, end on whole frames and leave nothing out."""
    seconds, rate = length(facts, slow), pace(facts, slow)[0]
    n = max(1, math.ceil((seconds - .02) / LIMITS[target].longest)) if target == "story" else 1
    cuts = [float(round(seconds * k / n * rate) / rate) for k in range(n)] + [seconds]
    return list(zip(cuts, cuts[1:]))


def bits(target, seconds, sound):
    """The most a video may use for each second, for its limits of speed and of size."""
    return int(min(VIDEO_RATE * SPARE, LIMITS[target].video_bytes * 8 * SPARE / max(seconds, 1) - (SOUND_RATE if sound else 0)))


def stays_hdr(facts, hdr, look):
    """A look gives normal colors, and so does what makes a video look like a picture."""
    return bool(facts["hdr"] and hdr and not look)


def warnings(facts, slow=None):
    """What Instagram won't take, or what the owner should know about its length, in words. Said before anything is made."""
    seconds, out = length(facts, slow), []
    if seconds < LIMITS["reel"].shortest - .02:
        out.append("is under 3 seconds, too short for Instagram")
    if seconds > LIMITS["reel"].longest:
        out.append("is over 15 minutes, too long for a reel")
    if (n := len(pieces(facts, "story", slow))) > 1:
        out.append(f"becomes {n} stories, because one has 60 seconds at most")
    return out


def job(facts, target, crop, piece=None, slow=None, hdr=True, look=None, around=None, match=None):
    """Everything `ffmpeg.py` needs for one file. With `around`, a color, all of the crop shows in the middle of the frame and that's next to it.

    `match` says which picture it's made to look like. `making.py` puts the path of a table there, because only it can work that out."""
    rate, times = pace(facts, slow)
    start, end = piece or (0, length(facts, slow))
    width, height, inside = crop[2] - crop[0], crop[3] - crop[1], None
    size = video_size(target, *(around_whole(width, height, LIMITS[target].shape) if around else (width, height)))
    if around:
        # On even pixels, because color has half of them.
        left, top, right, bottom = whole_box(width, height, size)
        w, h = max(2, (right - left) // 2 * 2), max(2, (bottom - top) // 2 * 2)
        inside = [(size[0] - w) // 4 * 2, (size[1] - h) // 4 * 2, w, h]
    return {"crop": [round(v) for v in crop], "size": size, "inside": inside, "around": around, "rate": str(rate), "times": times, "start": start, "end": end,
            "bits": bits(target, end - start, facts["sound"]), "hdr": stays_hdr(facts, hdr, look or match), "deep": facts["bits"] > 8, "sound": bool(facts["sound"]) and times == 1, "look": look, "match": match}


def small(facts, look=None, match=None):
    """All of a clip as it was shot, only smaller, to show it in the preview: in HDR, or the way its copies look. It's made ahead for each video there, so it leaves the
    processor to whatever someone is waiting for."""
    w, h = facts["size"]
    scale = min(1, 1280 / max(w, h))
    return job(facts, "reel", (0, 0, w, h), slow=False, look=look, match=match) | {"size": [max(2, round(n * scale / 2) * 2) for n in (w, h)], "bits": 8_000_000, "gives_way": True}
