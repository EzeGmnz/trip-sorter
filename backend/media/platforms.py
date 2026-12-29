"""What Instagram takes, in one table that everything reads. Nothing is ever sent there. Doesn't use Django, because `ffmpeg.py` runs on its own.

Read on 29 December 2026. LIMITS are the numbers Meta gives for publishing through its API. For its app nothing official was found, so these are the safe target:
https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-user/media
HDR: https://engineering.fb.com/2023/07/17/video-engineering/hdr-video-reels-meta/ and
https://engineering.fb.com/2025/11/17/ios/enhancing-hdr-on-instagram-for-ios-with-dolby-vision/
"""
import math
from types import SimpleNamespace

FEED, STORY, REEL = "feed", "story", "reel"
MB = 1_000_000
# Upright videos. 1440 x 2560 fits too and 4K doesn't. After a second encoding like Instagram's, 1080 x 1920 kept the same or a little more in tests, but only
# uploading can settle it: FORMATS.md has the numbers. To change the size, put (1440, 2560) first.
VIDEOS = ((1080, 1920), (720, 1280))
# Shape, and the sizes to make, the best first. A picture is never enlarged, so a smaller one gets the next size that fits, or its own.
LIMITS = {
    # A post with photos: JPEG in sRGB, up to 8 MB and 1440 wide, from 4:5 to 1.91:1.
    FEED: SimpleNamespace(shape=(4, 5), photo=(1440, 1800), bytes=8 * MB),
    # Photos: JPEG in sRGB, up to 8 MB, no width given. Videos: as a reel, but 3 to 60 seconds and 100 MB.
    STORY: SimpleNamespace(shape=(9, 16), photo=(1440, 2560), bytes=8 * MB, videos=VIDEOS, shortest=3, longest=60, video_bytes=100 * MB),
    # Videos: MOV or MP4 without edit lists, HEVC or H.264, 4:2:0, closed groups, 23 to 60 frames a second, at most 1920 across, up to 25 Mbps,
    # AAC up to 48 kHz with 1 or 2 channels at 128 kbps, 3 seconds to 15 minutes, 300 MB.
    REEL: SimpleNamespace(shape=(9, 16), videos=VIDEOS, shortest=3, longest=15 * 60, video_bytes=300 * MB),
}
# The profile shows the middle of every post at 3:4: https://buffer.com/resources/instagram-image-size/ (reviewed December 2026). A reel is 9:16 there too, and the feed
# shows its middle at 4:5. Posts can also be 3:4 by now, but what Meta lets apps post goes from 4:5 to 1.91:1.
GRID = (3, 4)
# How much of a story is under the name at the top and the answer field at the bottom, as shares of its height.
# Top: https://www.facebook.com/business/ads-guide/update/image/instagram-story. It asks for 35% at the bottom, but that's for the button of an ad.
# Bottom: about 250 of 1920, from Buffer.
COVERED = {"top": .14, "bottom": .13}
# Photos in one post. Meta's page and Buffer's say so.
MOST_IN_POST = 20
# How long a photo in a story shows. Meta doesn't say. Others say 5 to 7: https://techyorker.com/?p=212339 and https://www.movavi.com/support/how-to/how-long-is-an-instagram-story
SECONDS = 5
VIDEO_RATE, WIDEST, SOUND_RATE, HERTZ = 25_000_000, 1920, 128_000, 48000
RATES = (24, 25, 30, 50, 60)


def fit(size, width, height):
    """How large to make a crop of this many pixels: this size, or less when the photo has less."""
    scale = min(1, width / size[0], height / size[1])
    return round(size[0] * scale), round(size[1] * scale)


def photo_size(target, width, height):
    return fit(LIMITS[target].photo, width, height)


def video_size(target, width, height):
    """The same for a video. Its sizes are steps, because Instagram makes its own from them, and odd ones would be blurred twice."""
    found = next(((w, h) for w, h in LIMITS[target].videos if w <= width + 1 and h <= height + 1), None)
    return found or (max(2, int(width) // 2 * 2), max(2, int(height) // 2 * 2))


def whole_number(v):
    """Rounded the way browsers do, so both sides agree."""
    return math.floor(v + .5)


def whole_box(width, height, target):
    """Where all of a picture goes in the middle of a frame, as (left, top, right, bottom)."""
    scale = min(target[0] / width, target[1] / height)
    w, h = max(1, whole_number(width * scale)), max(1, whole_number(height * scale))
    left, top = (target[0] - w) // 2, (target[1] - h) // 2
    return left, top, left + w, top + h


def around_whole(width, height, target):
    """The smallest frame of this shape that holds all of a picture as large as it is."""
    ratio = target[0] / target[1]
    return max(width, height * ratio), max(height, width / ratio)
