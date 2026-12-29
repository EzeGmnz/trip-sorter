"""What Instagram takes, in one table that everything reads. Nothing is ever sent there. Doesn't use Django, because `ffmpeg.py` runs on its own.

Read on 29 December 2026. LIMITS are the numbers Meta gives for publishing through its API. For its app nothing official was found, so these are the safe target:
https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-user/media
HDR: https://engineering.fb.com/2023/07/17/video-engineering/hdr-video-reels-meta/ and
https://engineering.fb.com/2025/11/17/ios/enhancing-hdr-on-instagram-for-ios-with-dolby-vision/
"""
from types import SimpleNamespace

FEED, STORY, REEL = "feed", "story", "reel"
MB = 1_000_000
# Upright videos. 1440 x 2560 fits too and 4K doesn't, but after a second encoding at 1080 x 1920, as Instagram makes its own, 1080 x 1920 kept the most of four
# test clips: .3 to 2 VMAF more than 1440 and 1 to 5 more than 4K. More pixels only share the same 25 Mbps. FORMATS.md has the numbers and how sure that is.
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
