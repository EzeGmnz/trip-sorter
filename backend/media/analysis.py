"""Previews, orientation, sharpness and similar-shot groups.

Good to know:
- Previews are made in batches, in time order, and each batch shows as soon as it's done. Speed matters here: someone is waiting. Read RAW files whole and
  open JPEGs at a reduced size (`draft`). On 1,107 real files the first photos took 3 s and all of them 62 s. Measure on files that aren't cached, because
  reading them is easily the slowest part.
- Browsers keep pictures forever. Change `Media.version` whenever a preview changes.
- The similarity and blur limits below were tuned on real trips. Check them on real photos after changing them, not only against tests. A shaky hand only
  blurs one way, so `least_sharpness` looks in 8. On photos shaken on purpose by 1.6% of their width it marks 53% instead of 8%, and 1 of 405 as they were.
  `tile_means` gives the same numbers as OpenCV's area resize, which the blur limits were tuned on.
- Vision gets each preview as a file. Decoding it once and passing the image saves half the CPU but no time, and moves fingerprints by up to 0.48, which
  the limits for similar shots weren't tuned for.
- A Nikon D5600 with auto rotation off marks every NEF as horizontal. `settle_orientation` works out the rotation from faces, scenes and shots close in
  time. It's sometimes wrong, so rotating by hand must stay easy. Rotations it isn't sure of are `guessed` and show under "Rotation to check". Surer ones
  are `likely`. On 96 RAWs from two trips with known rotations it got 8 wrong, and 7 of those were among the 21 it flagged. Check changes against real
  photos with sidecars the same way. When the camera recorded a rotation, faces are only looked for that way up.
- Groups of similar shots keep their number until their photos change, because someone may be choosing between them.
- `Media.frame` is the frame picked to stand for a Live Photo, in seconds. Previews, `Album` and `Share` then come from the clip through `open_full`.
  Nothing is written to `Originals`. Only the owner picks, because it decides what's made.
- The loupe cuts the same square (`SPOT`) out of every similar shot at full size, so comparing five of them doesn't load five whole photos. The next set's
  squares are asked for early, because each takes a full-size photo to make.
- `main_color` works a photo's color out from the thumbnail while that's in memory, in under 1 ms, and never touches an original. It takes the hue most of
  the color belongs to, because the average of a sea and a sunset is gray. Photos from before there were colors get theirs from their thumbnails
  (`add_colors`) while the worker has nothing else to do.
"""
import base64
import hashlib
import json
import logging
import math
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
from django.conf import settings
from django.db import connection, transaction
from PIL import Image

from . import choices, clock, files, formats, helper, trim, video
from .auth import UserError
from .models import Group, Media, Source

logger = logging.getLogger(__name__)
TILES = 24
# The longest side of a phone's view. A third of the bytes of the large one, and still over two pixels for each point.
PHONE = 1440
# And of the large one.
LARGE = 2048
BURST_GAP, SCENE_GAP = timedelta(seconds=10), timedelta(minutes=3)
BURST_DISTANCE, SCENE_DISTANCE = 0.62, 0.42
SOFT, DARK = 0.006, 40
# A photo is also marked as maybe blurry when its subject has less detail than this in one of these directions, because a shaky hand only blurs one way.
SHAKEN, WAYS = .03, np.arange(8) * math.pi / 8
# Ways a camera is held, how common each is, and how often the next shot is held the same way.
HOLDS, COMMON, STAY = (1, 8, 6), np.array([.3, .66, .04]), .8
# Seconds until one shot says little about the next, and how sure a guess must be to go without a check.
HOLD_TIME, SURE = 1800, .9
# How many photos to get ready before showing them. The first are few, so sorting can start in seconds.
FIRST, BATCH = 24, 96
# Leaves room on the Mac for whoever is sorting meanwhile.
WORKERS = max(4, (os.cpu_count() or 4) - 2)
# One turn at a time, so two people turning the same photo can't undo each other.
TURNING = threading.Lock()
# A Live Photo is about 3 seconds long, so this many frames are a tenth of a second apart.
MOMENTS = 30
LISTING = threading.Lock()
# What an import already did for photos it didn't get to show, by trip. The analysis right after it goes on from there.
STARTED = {}
# How much of a photo's longest side the loupe shows. `lib/loupe.ts` draws it, so it has the same number.
SPOT = .12


def folder(media_id):
    return settings.CACHE_DIR / str(media_id)


@lru_cache(16)
def shares(length):
    """How much of each tile every pixel along one side takes up. Pixels on an edge between two tiles count for both."""
    edges, at = np.arange(TILES + 1) * length / TILES, np.arange(length)
    return (np.clip(np.minimum(edges[1:, None], at + 1) - np.maximum(edges[:-1, None], at), 0, None) * TILES / length).astype(np.float32)


def tile_means(a):
    """The mean of each tile, the same as OpenCV's area resize in a tenth of the time."""
    return shares(a.shape[0]) @ (a @ shares(a.shape[1]).T)


def tile_sharpness(im):
    """Grids: fine detail relative to contrast (so plain skies don't count as blur), brightness, and what `least_sharpness` needs."""
    gray = np.asarray(im.convert("L"), dtype=np.float32)
    gray = cv2.GaussianBlur(gray, (0, 0), 0.8)
    mean, ways = tile_means(gray), directions(gray)
    # Squared in place, because more copies of a photo this size cost more than the sums.
    fine = cv2.Laplacian(gray, cv2.CV_32F)
    detail = tile_means(np.multiply(fine, fine, out=fine))
    spread = tile_means(np.multiply(gray, gray, out=gray)) - mean ** 2
    return np.stack([np.where(spread > 25, detail / (spread + 40), 0), mean, *ways])


def directions(gray):
    """Fine detail and rough edges in each tile, as sums from which both can be told for any direction."""
    height, width = gray.shape
    gray = np.pad(gray, [(0, max(0, 3 - n)) for n in gray.shape], "edge") if min(gray.shape) < 3 else gray
    # One row in eight, with the rows next to it, says the same about a tile for much less work.
    above, row, below = gray[:-2:8], gray[1:-1:8], gray[2::8]
    beside, down, across = above + below, above + below, below - above
    beside += 2 * row
    down -= 2 * row
    xx = beside[:, :-2] - 2 * beside[:, 1:-1] + beside[:, 2:]
    yy = down[:, :-2] + 2 * down[:, 1:-1] + down[:, 2:]
    xy = across[:, 2:] - across[:, :-2]
    rough = cv2.resize(gray, (max(1, width // 4), max(1, height // 4)), interpolation=cv2.INTER_AREA)
    x, y = (cv2.Sobel(rough, cv2.CV_32F, *way, ksize=3, scale=1 / 8) for way in ((1, 0), (0, 1)))
    fine = [tile_means(a * b) / 16 for a, b in ((xx, xx), (yy, yy), (xy, xy), (xx, xy), (yy, xy), (xx, yy))]
    return [*fine, *(tile_means(a * b) for a, b in ((x, x), (y, y), (x, y)))]


def subject(tiles, boxes):
    """Each grid's tiles where the subject is, or all of them without one."""
    picks = []
    for x, y, w, h in boxes:
        a, b = int(max(0, y) * TILES), int(max(0, x) * TILES)
        picks.append(tiles[:, a:max(a + 1, math.ceil((y + h) * TILES)), b:max(b + 1, math.ceil((x + w) * TILES))].reshape(len(tiles), -1))
    return np.concatenate(picks, axis=1) if picks else tiles.reshape(len(tiles), -1)


def subject_sharpness(tiles, boxes):
    """Sharpness and brightness of the subject, or of the whole frame without one."""
    detail, light = subject(tiles[:2], boxes)
    detail = detail[detail > 0]
    return (float(np.percentile(detail, 85)) if len(detail) else None), float(light.mean())


def least_sharpness(tiles, boxes):
    """How sharp the subject is in the direction where it's least so. Nothing when it's too plain to say, or from before this was measured."""
    grids = subject(tiles, boxes)
    if len(grids) == 2 or not (grids[0] > 0).any():
        return None
    xx, yy, xy, xx_xy, yy_xy, xx_yy, x, y, x_y = grids[2:, grids[0] > 0]
    c, s = np.cos(WAYS)[:, None], np.sin(WAYS)[:, None]
    fine = c ** 4 * xx + s ** 4 * yy + 4 * c * c * s * s * xy + 4 * c ** 3 * s * xx_xy + 4 * c * s ** 3 * yy_xy + 2 * c * c * s * s * xx_yy
    return float(np.percentile(np.maximum(fine, 0) / (c * c * x + s * s * y + 2 * c * s * x_y + 1), 85, axis=1).min())


def turn_box(b, o):
    """Move a box from the stored image to the image as shown."""
    x, y, w, h = b[:4]
    return {2: [1 - x - w, y, w, h], 3: [1 - x - w, 1 - y - h, w, h], 4: [x, 1 - y - h, w, h], 5: [y, x, h, w],
            6: [1 - y - h, x, h, w], 7: [1 - y - h, 1 - x - w, h, w], 8: [y, 1 - x - w, h, w]}.get(o, [x, y, w, h])


def unturn_box(b, o):
    return turn_box(b, {8: 6, 6: 8}.get(o, o))


def save_whole(im, path, quality):
    """Save aside and swap in, because browsers keep whatever they're served, even half a file."""
    part = path.with_name(f".{path.name}-{threading.get_ident()}.part")
    try:
        im.save(part, "JPEG", quality=quality, icc_profile=files.srgb_profile())
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)


def frame_path(m):
    """The picked frame at full size, stored the way the photo's own file is, so turning works the same for both."""
    out = folder(m.id) / f"frame-{round(m.frame * 1000)}.png"
    if not out.exists():
        part = out.with_name(f".{out.stem}-{threading.get_ident()}.png")
        try:
            helper.run("moment", m.clip.path, part, m.frame)
            with Image.open(part) as im:
                stored = files.unrotated(im, files.read_exif(m.path)["orientation"])
                stored.save(part, icc_profile=im.info.get("icc_profile"))
            os.replace(part, out)
        finally:
            part.unlink(missing_ok=True)
    return out


def base_path(m):
    return folder(m.id) / "base.jpg" if m.frame is None else frame_path(m)


def open_full(m):
    """What this photo stands for at full size, not turned yet: its file, or the frame picked from its clip."""
    return files.open_photo(m.path) if m.frame is None else Image.open(frame_path(m))


# From how a screen mixes light to OKLab, where equal steps look equally different.
CONES = np.array([[.4122214708, .5363325363, .0514459929], [.2119034982, .6806995451, .1073969566], [.0883024619, .2817188376, .6299787005]], np.float32)
OKLAB = np.array([[.2104542553, .7936177850, -.0040720468], [1.9779984951, -2.4285922050, .4505937099], [.0259040371, .7827717662, -.8086757660]], np.float32)
HUES = 18


def main_color(im):
    """What a photo's color is: [lightness, strength, hue], for the interface around it. Strength is near 0 for gray and fog."""
    px = np.asarray(files.shrunk(im, 64), np.float32).reshape(-1, 3) / 255
    light = np.where(px <= .04045, px / 12.92, ((px + .055) / 1.055) ** 2.4)
    lightness, a, b = OKLAB @ np.cbrt(CONES @ light.T)
    strength = np.hypot(a, b)
    # The hue most of the color belongs to. The average of a blue sea and an orange sunset would only be gray.
    around = (np.degrees(np.arctan2(b, a)) % 360 / (360 / HUES)).astype(int) % HUES
    sums = np.stack([np.bincount(around, weights=v, minlength=HUES) for v in (strength, a, b)])
    _, x, y = max((sums + np.roll(sums, 1, axis=1) + np.roll(sums, -1, axis=1)).T, key=lambda s: s[0])
    return [round(float(lightness.mean()), 3), round(float(strength.mean()), 3), round(math.degrees(math.atan2(y, x))) % 360]


def add_colors(limit=200):
    """Give photos from before there were colors theirs, from the thumbnails they already have. Says whether there may be more."""
    found = list(Media.objects.filter(color__isnull=True, analyzed=True, error="").exclude(state=Media.TRASHED).order_by("-trip_id", "taken_at", "id").values_list("id", "trip_id", "version")[:limit])

    def look(media_id):
        try:
            with Image.open(folder(media_id) / "thumb.jpg") as im:
                return main_color(im.convert("RGB"))
        except OSError:
            return []

    with ThreadPoolExecutor(WORKERS) as pool:
        colors = list(pool.map(look, [i for i, _, _ in found]))
    with transaction.atomic():
        for (i, _, version), color in zip(found, colors):
            # A preview that was just made again brought its own.
            Media.objects.filter(id=i, version=version, color__isnull=True).update(color=color)
        for trip_id in {t for _, t, _ in found}:
            choices.touch(trip_id, [i for i, t, _ in found if t == trip_id])
    return len(found) == limit


def forget_places():
    """Take out where a video was made from small copies that still say it. New ones don't, and everyone who sorts gets them."""
    for p in settings.CACHE_DIR.glob("*/play.mp4"):
        with open(p, "r+b") as f:
            for start, stop in formats.inside(f, (0, formats.size_of(f)), b"moov", b"udta"):
                # Emptied and not cut out, because the copy says where each frame is by counting from its start.
                f.seek(start - 4)
                f.write(b"free" + bytes(stop - start))


def size_of(m):
    """How large a photo or video is the way it stands now, before cropping."""
    return (m.height, m.width) if files.sideways(m.orientation) else (m.width, m.height)


def shown_size(m):
    return trim.size_of(size_of(m), m.trim)


def subjects(m):
    """(the faces, what stands out) in what's left of a photo."""
    def left(boxes):
        return [b for b in (trim.inside(box, m.trim, size_of(m)) for box in boxes) if b]
    return left(m.faces), (left([m.focus]) or [[]])[0] if m.focus else []


def whole_view(m):
    """The screen-size view of all of a photo, also when it's cropped."""
    return folder(m.id) / ("whole.jpg" if m.trim else "view.jpg")


def write_views(m):
    """Make the rotated thumbnail and screen-size view from the stored base image, and see what color it is."""
    with Image.open(base_path(m)) as base:
        view = files.rotated(files.shrunk(files.to_srgb(base), LARGE), m.orientation)
    if m.trim:
        save_whole(view, folder(m.id) / "whole.jpg", 88)
        view = files.shrunk(trimmed_full(m) or trim.on_photo(view, m.trim), LARGE)
    save_whole(view, folder(m.id) / "view.jpg", 88)
    if not m.trim:
        (folder(m.id) / "whole.jpg").unlink(missing_ok=True)
    thumb = files.shrunk(view, 520)
    save_whole(thumb, folder(m.id) / "thumb.jpg", 82)
    m.color = main_color(thumb)


def trimmed_full(m):
    """What's left of a photo at full size, because a small part of a preview would look soft. Nothing if its original can't be opened now."""
    try:
        with open_full(m) as im:
            return trim.on_photo(files.rotated(files.to_srgb(im), m.orientation), m.trim)
    except Exception:
        return None


def phone_view(m):
    """A smaller screen-size view for phones, made from the large one when first needed. Its name says which version it shows."""
    home = folder(m.id)
    out = home / f"phone-{m.version}.jpg"
    if not out.exists() and (home / "view.jpg").exists():
        with Image.open(home / "view.jpg") as im:
            save_whole(files.shrunk(im.convert("RGB"), PHONE), out, 80)
        for old in home.glob("phone-*.jpg"):
            if old != out:
                old.unlink(missing_ok=True)
    return out


def prepare(m):
    """Read details and make the base image. Returns True when the orientation still needs detecting."""
    d = folder(m.id)
    d.mkdir(parents=True, exist_ok=True)
    raw = formats.is_raw(m.path)
    exif = files.read_exif(m.path)
    m.taken_at = exif.get("taken_at") or m.taken_at or formats.file_time(m.path)
    m.camera, m.serial, m.iso = exif.get("camera", ""), exif.get("serial", ""), exif.get("iso")
    if exif.get("latitude") is not None:
        m.latitude, m.longitude = exif["latitude"], exif["longitude"]
    xmp = next((c for c in m.companions if c.lower().endswith(".xmp") and Path(c).exists()), None)
    side = files.sidecar_orientation(xmp) if xmp and raw else None
    tag = exif.get("orientation", 1)
    m.live_id = exif.get("live_id", "")
    m.orientation, m.orientation_source = (side, "sidecar") if side else (tag, "camera" if tag != 1 or not raw or exif.get("phone") else "")
    with files.open_photo(m.path, 3000) as im:
        m.width, m.height = im.size
        # A JPEG can be opened at a half or a quarter of its size, which is far quicker than shrinking it afterwards.
        part = next((n for n in (8, 4, 2) if max(im.size) >= 2900 * n), 1)
        im.draft("RGB", (im.width // part, im.height // part))
        im = files.to_srgb(im)
    im.thumbnail((3000, 3000), Image.Resampling.BOX)
    np.save(d / "tiles.npy", tile_sharpness(im))
    files.shrunk(im, LARGE).save(d / "base.jpg", quality=92)
    return m.orientation_source in ("", "sidecar") and m.orientation in (1, 6, 8)


def prepare_video(m):
    d = folder(m.id)
    d.mkdir(parents=True, exist_ok=True)
    info = video.read(m.path, d, 6)
    m.duration, m.width, m.height, m.camera = info["duration"], info["width"], info["height"], info.get("camera", "")
    m.serial = ""
    m.live_id, m.log = info.get("live_id", ""), formats.video_look(m.path).log
    created = re.match(r"(\d{4}-\d\d-\d\d)T(\d\d:\d\d:\d\d)(Z|[+-]\d\d:?\d\d)?", info.get("created", ""))
    # Some phones write a zero for the time, which is in 1904.
    if created and created[1] >= "1990":
        when = datetime.fromisoformat(f"{created[1]}T{created[2]}")
        when = formats.video_time(when, m.filename, m.duration) if created[3] == "Z" else when
        # Google converts its videos, and a new file can say when it was made instead. Google's own date is right to within a time zone.
        if m.source.kind != Source.GOOGLE or not m.taken_at or abs(when - m.taken_at) <= timedelta(days=1):
            m.taken_at = when
    m.taken_at = m.taken_at or formats.file_time(m.path)
    place = re.match(r"([+-]\d+\.?\d*)([+-]\d+\.?\d*)", info.get("location", ""))
    if place:
        m.latitude, m.longitude = float(place[1]), float(place[2])
    if not info["frames"]:
        raise ValueError("No frames could be read")
    (d / "base.jpg").write_bytes(Path(info["frames"][len(info["frames"]) // 2]).read_bytes())
    m.orientation, m.orientation_source = 1, "camera"


def likely_run(evidence, jumps):
    """The likeliest sequence (Viterbi), and how sure each step of it is (forward-backward)."""
    best, back, forward = evidence[0], [], [evidence[0]]
    for e, jump in zip(evidence[1:], jumps):
        options = best[:, None] + jump
        back.append(options.argmax(0))
        best = options.max(0) + e
        forward.append(np.logaddexp.reduce(forward[-1][:, None] + jump, axis=0) + e)
    path = [int(best.argmax())]
    for step in reversed(back):
        path.append(int(step[path[-1]]))
    path.reverse()
    after, sure = np.zeros(len(best)), []
    for i in reversed(range(len(evidence))):
        total = forward[i] + after
        sure.append(float(np.exp(total[path[i]] - np.logaddexp.reduce(total))))
        if i:
            after = np.logaddexp.reduce(jumps[i - 1] + evidence[i] + after, axis=1)
    return path, sure[::-1]


def settle_orientation(rows):
    """Pick orientations for photos whose camera didn't record one.

    Each photo offers evidence (upright faces, recognizable scenes). Shots close in time tend to be
    held the same way, so the best sequence is chosen for the whole run.
    Only upright faces may overrule a sidecar: on real trips scene guesses did so wrongly.
    rows: [(media, faces, scene, fixed orientation or None, sidecar orientation or None)] in time order.
    """
    if not rows:
        return
    same = np.where(np.eye(3, dtype=bool), STAY, (1 - STAY) * COMMON / (1 - COMMON[:, None]))

    def jump(a, b):
        near = math.exp(-max(0, (b.taken_at - a.taken_at).total_seconds()) / HOLD_TIME)
        return np.log(near * same + (1 - near) * COMMON)

    def evidence(faces, scene, fixed, sidecar):
        fixed = fixed or (sidecar if not any(faces.values()) else None)
        if fixed:
            return np.array([0. if s == fixed else -50. for s in HOLDS])
        top = max(max(scene.values(), default=0), 1e-6)
        return np.array([4 * sum(f[4] for f in faces.get(str(s), [])) + 4 * scene.get(str(s), 0) / top + (3 if s == sidecar else 0) + math.log(p) for s, p in zip(HOLDS, COMMON)])

    path, sure = likely_run([evidence(*r[1:]) for r in rows], [jump(a[0], b[0]) for a, b in zip(rows, rows[1:])])
    for (m, faces, _, fixed, sidecar), step, chance in zip(rows, path, sure):
        o = HOLDS[step]
        if not fixed and not (sidecar and not faces.get(str(o))):
            m.orientation = o
            m.orientation_source = "sidecar" if sidecar == o else "guessed" if chance < SURE else "detected" if faces.get(str(o)) else "likely"


def distance(a, b):
    return float(np.linalg.norm(np.frombuffer(a, np.float32) - np.frombuffer(b, np.float32)))


def runs(shots):
    """Shots in the order they were taken, as (photo, when, its set), cut wherever nothing after can go with anything before."""
    until, out = {group: n for n, (_, _, group) in enumerate(shots) if group}, []
    last = 0
    for n, (_, at, group) in enumerate(shots):
        # A set can be longer than that when a shot in the middle of it went to the Trash.
        if not n or at - shots[n - 1][1] > SCENE_GAP and last < n:
            out.append([])
        out[-1].append(shots[n])
        last = max(last, until.get(group, 0))
    return out


def alike(shots):
    """Shots of the same moment, as lists of photos."""
    prints, sets = dict(Media.objects.filter(id__in=[i for i, _, _ in shots]).values_list("id", "fingerprint")), []
    for i, at, _ in shots:
        best = None
        for members in sets[-40:]:
            gap = at - members[-1][1]
            if gap > SCENE_GAP:
                continue
            # Compare with the whole group, so a slow pan doesn't chain unrelated shots together.
            d = np.mean([distance(prints[i], prints[o]) for o, _ in members[-8:]])
            if d < (BURST_DISTANCE if gap <= BURST_GAP else SCENE_DISTANCE) and (not best or d < best[0]):
                best = d, members
        best[1].append((i, at)) if best else sets.append([(i, at)])
    return [[i for i, _ in members] for members in sets]


def regroup(trip, new=None):
    """Group shots of the same moment. A group you settled stays settled unless it gains a photo. Returns the photos whose group changed.

    With the ids of `new` photos it only looks around those, because an import asks after each batch, and every vote waits until that's saved.
    """
    shots = trip.media.filter(kind=Media.PHOTO).exclude(state=Media.TRASHED).exclude(fingerprint=None).exclude(taken_at=None)
    rows = list(shots.values_list("id", "taken_at", "group"))
    near = [run for run in runs(rows) if new is None or any(i in new for i, _, _ in run)]
    sets = [frozenset(members) for run in near for members in alike(run) if len(members) > 1]
    with transaction.atomic():
        if new is None:
            now = dict(shots.values_list("id", "taken_at"))
            if any(now.get(i, at) != at for i, at, _ in rows):
                # The owner put a clock right meanwhile, so these are the sets from before.
                return regroup(trip)
        groups = trip.groups.all() if new is None else trip.groups.filter(id__in={g for run in near for _, _, g in run if g})
        old, inside = dict(groups.values_list("id", "resolved")), {}
        for i, g in trip.media.filter(group__in=groups).values_list("id", "group"):
            inside.setdefault(g, set()).add(i)
        before, settled = {frozenset(ids): g for g, ids in inside.items()}, [ids for g, ids in inside.items() if old[g]]
        kept, moved = set(), set()
        for ids in sets:
            # An unchanged group keeps its number, because someone may be choosing from it right now.
            g = before.get(ids)
            if not g:
                g = Group.objects.create(trip=trip, resolved=any(was >= ids for was in settled)).id
                Media.objects.filter(id__in=ids).update(group=g)
                moved |= ids
            kept.add(g)
        alone = trip.media.filter(group__in=old.keys() - kept)
        moved.update(alone.values_list("id", flat=True))
        alone.update(group=None)
        trip.groups.filter(id__in=old.keys() - kept).delete()
    return moved


def pair_live(trip):
    """Join each Live Photo's clip to its photo. A clip someone already chose for itself is left alone, but an assistant's advice doesn't count. Returns {clip: photo}."""
    active = trip.media.filter(state=Media.ACTIVE).exclude(live_id="")
    stills = dict(active.filter(kind=Media.PHOTO, clip=None).order_by("-id").values_list("live_id", "id"))
    pairs = {}
    for clip, live_id in active.filter(kind=Media.VIDEO, still=None).exclude(votes__person__in=choices.reviewers()).values_list("id", "live_id"):
        if live_id in stills:
            pairs[clip] = stills.pop(live_id)
            Media.objects.filter(id=clip).update(still=pairs[clip])
    return pairs


def subject_boxes(m):
    return [unturn_box(f, m.orientation) for f in m.faces] or ([unturn_box(m.focus, m.orientation)] if m.focus else [])


def score(m):
    tiles = folder(m.id) / "tiles.npy"
    if tiles.exists():
        tiles, boxes = np.load(tiles), subject_boxes(m)
        m.sharpness, light = subject_sharpness(tiles, boxes)
        least = least_sharpness(tiles, boxes)
        # Only the hint looks at directions. "Least sharp first" goes by the same number in every trip.
        m.soft = m.sharpness is not None and (m.sharpness < SOFT or least is not None and least < SHAKEN) and light > DARK


def problem(e):
    """Why a file couldn't be opened, in words that help."""
    if isinstance(e, FileNotFoundError):
        return "It isn't where it was. If it's on a card or drive, connect that and add the same folder again."
    return formats.why(e) or str(e) or type(e).__name__


def describe(m, out):
    """Keep where the faces and the subject are, for the way the photo is shown."""
    m.faces = [f[:4] for f in out["faces"].get(str(m.orientation), []) if f[2] * f[3] > 0.0004]
    m.focus = turn_box(out["salient"], m.orientation) if "salient" in out else []


def batches(items):
    """Split photos in time order. Each batch ends at the longest pause near its end, because neighbors help each other."""
    out = []
    while items:
        end = pause(items, BATCH if out else FIRST)
        out.append(items[:end])
        items = items[end:]
    return out


def pause(items, size):
    if len(items) <= size:
        return len(items)
    return max(range(size // 2 + 1, size + 1), key=lambda i: (items[i].taken_at - items[i - 1].taken_at, i))


def first_look(m):
    """When a photo was taken, to start with the earliest. Reading the file properly comes later.

    Until it's saved it has the time in its file, and `clock.put_right` makes it the right one then."""
    m.taken_at, m.read_at = m.said_at, None
    if m.kind == Media.PHOTO:
        try:
            m.taken_at = files.read_exif(m.path).get("taken_at") or m.taken_at
        except Exception:
            pass  # It gets its proper error when it's opened.
    try:
        m.taken_at = m.taken_at or formats.file_time(m.path)
    except OSError:
        m.taken_at = datetime.fromtimestamp(0)
    return m


def attempt(m):
    try:
        return m, (prepare(m) if m.kind == Media.PHOTO else prepare_video(m)), ""
    except Exception as e:
        # One unreadable file must never stop the rest.
        return m, None, problem(e)


class Early:
    """Gets photos ready while an import is still bringing in the rest, so nobody waits for a whole card.

    Only full batches, because shots close in time help each other with rotation. Only photos, because a clip can't be told from
    an ordinary video until its Live Photo is here. `analyze` does everything that's left.
    """

    def __init__(self, trip, pool, before=None):
        self.trip, self.pool, self.waiting, self.last = trip, pool, [], 0
        # Two imports in a row are one analysis.
        self.run, self.shown, self.live = (before.run, before.shown, before.live) if before else ([], 0, 0)

    def step(self):
        """Take in what arrived and show one batch if there's enough for it. Says whether it did."""
        new = list(self.trip.media.filter(state=Media.ACTIVE, kind=Media.PHOTO, analyzed=False, id__gt=self.last).order_by("id"))
        if new:
            self.last = new[-1].id
            self.waiting += [(m, self.pool.submit(attempt, m)) for m in map(first_look, new)]
            self.waiting.sort(key=lambda w: (w[0].taken_at, w[0].filename))
        size = BATCH if self.shown else FIRST
        # One more than it takes, to see the pause after the last one.
        if len(self.waiting) <= size:
            return False
        end = pause([m for m, _ in self.waiting], size)
        batch, self.waiting = self.waiting[:end], self.waiting[end:]
        # Ones that couldn't be opened are left for `analyze`, which says why.
        done = [f.result() for _, f in batch]
        photos = [m for m, _, error in done if not error]
        if photos:
            self.live += show(self.trip, photos, {m.id for m, needs, error in done if needs and not error}, self.run, lambda m: None)
        self.shown += len(photos)
        return True


@contextmanager
def alongside(trip):
    """Show photos as they come in while something else brings them. A problem here never stops that."""
    over, before = threading.Event(), STARTED.pop(trip.id, None)

    def work():
        try:
            with ThreadPoolExecutor(WORKERS) as pool:
                early = Early(trip, pool, before)
                try:
                    while not over.is_set():
                        if not early.step():
                            over.wait(.3)
                finally:
                    pool.shutdown(wait=True, cancel_futures=True)
            STARTED[trip.id] = early
        except Exception:
            logger.exception("Couldn't get photos ready during an import. They'll be made after it.")
        finally:
            connection.close()

    thread = threading.Thread(target=work)
    thread.start()
    try:
        yield
    finally:
        over.set()
        thread.join()


def analyze(trip, progress):
    """Get photos ready a batch at a time, so sorting can start on the first ones while the rest are made."""
    early = STARTED.pop(trip.id, None)
    opened = {m.id: f for m, f in early.waiting if f.done() and not f.cancelled()} if early else {}
    # Files that couldn't be opened are tried again, because a drive may have been unplugged.
    todo = list(trip.media.select_related("source").filter(state=Media.ACTIVE).exclude(analyzed=True, error=""))
    total, steps, ready, live, run = len(todo), 0, 0, 0, early.run if early else []

    def step(m):
        # Each photo takes two steps, but people count photos.
        nonlocal steps
        steps += 1
        progress(steps // 2, total, m.filename)

    def start(m):
        known = opened.get(m.id)
        return known if known and known.result()[0].path == m.path and not known.result()[2] else pool.submit(attempt, m)

    with ThreadPoolExecutor(WORKERS) as pool:
        todo = sorted(pool.map(first_look, todo), key=lambda m: (m.taken_at, m.filename))
        # Videos take far longer each, so the photos go first.
        parts = batches([m for m in todo if m.kind == Media.PHOTO]) + batches([m for m in todo if m.kind == Media.VIDEO])
        # Files keep being opened here while Vision looks at the batch before them.
        waiting = [[start(m) for m in part] for part in parts]
        try:
            for part in waiting:
                photos, unsure = [], set()
                for m, needs, error in (f.result() for f in part):
                    step(m)
                    m.error = error
                    if error:
                        m.analyzed = True
                        with transaction.atomic():
                            clock.put_right(trip, [m])
                            m.save()
                            choices.touch(trip.id, [m.id])
                        step(m)
                        continue
                    photos.append(m)
                    if needs:
                        unsure.add(m.id)
                live += show(trip, photos, unsure, run, step)
                ready += len(photos)
        finally:
            for f in (f for part in waiting for f in part):
                f.cancel()
    # Photos that went to the Trash since the last import can change sets far from the new ones.
    if moved := regroup(trip):
        choices.touch(trip.id, moved)
    progress(total, total, "")
    return {"analyzed": ready + (early.shown if early else 0), "unreadable": total - ready, "live": live + (early.live if early else 0)}


def nearby(run, fresh):
    """The evidence of photos taken just before these or among them. Batches of an import don't always come in time order."""
    if not fresh:
        return []
    known = sorted((r for r in run if r[0].taken_at <= fresh[-1][0].taken_at), key=lambda r: r[0].taken_at)
    before = sum(r[0].taken_at <= fresh[0][0].taken_at for r in known)
    return known[max(0, before - BATCH):]


def show(trip, photos, unsure, run, step):
    """Finish one batch and let it be sorted. `run` holds the evidence of earlier batches, which helps with rotation."""
    by_path, seen = {str(folder(m.id) / "base.jpg"): m for m in photos}, {}
    # With a known rotation there's only one way to look for faces. 0 tries each way a camera is held.
    for out in helper.stream("vision", lines=[f"{0 if m.id in unsure else m.orientation}\t{path}" for path, m in by_path.items()]):
        m = by_path[out["path"]]
        seen[m.id] = out
        if "print" in out:
            m.fingerprint = base64.b64decode(out["print"])
        step(m)
    empty = {"faces": {}, "scene": {}}
    photos.sort(key=lambda m: (m.taken_at, m.filename))
    fresh = [(m, seen.get(m.id, empty)["faces"], seen.get(m.id, empty)["scene"], None if m.id in unsure else m.orientation,
              m.orientation if m.orientation_source == "sidecar" else None) for m in photos if m.kind == Media.PHOTO]
    # The earlier ones only lend their evidence. They're already on screen, so they get copies to be settled on.
    known = [(SimpleNamespace(taken_at=m.taken_at, orientation=1, orientation_source=""), *rest) for m, *rest in nearby(run, fresh)]
    settle_orientation(sorted(known + fresh, key=lambda r: r[0].taken_at))
    # By the time in their files, also once these are saved with the right one.
    run += [(SimpleNamespace(taken_at=m.taken_at), *rest) for m, *rest in fresh]
    # Before anything shows, so nobody is asked about a clip that belongs to a photo.
    for m in photos:
        Media.objects.filter(id=m.id).update(live_id=m.live_id)
    pairs = pair_live(trip)

    def finish(m):
        m.still_id = pairs.get(m.id, m.still_id)
        describe(m, seen.get(m.id, empty))
        score(m)
        write_views(m)
        m.analyzed = True
        m.version += 1
        return m

    with ThreadPoolExecutor(WORKERS) as pool:
        done = list(pool.map(finish, photos))
    # All together, so the list doesn't grow under someone one photo at a time.
    with transaction.atomic():
        # In here, so it can't miss what the owner says about a clock meanwhile.
        clock.put_right(trip, done)
        for m in done:
            m.save()
        # A clip that just joined its photo leaves the list.
        choices.touch(trip.id, {m.id for m in done} | pairs.keys() | regroup(trip, {m.id for m in done}))
    return len(pairs)


def turned(orientation, turns):
    """The orientation after some quarter turns to the right."""
    around = (2, 7, 4, 5) if orientation in (2, 7, 4, 5) else (1, 6, 3, 8)
    return around[(around.index(orientation) + turns) % 4]


def rotate(photos, turns):
    """Give photos quarter turns to the right. With none, they were already the right way up."""
    def turn(m):
        old, m.orientation = m.orientation, turned(m.orientation, turns)
        m.faces = [turn_box(unturn_box(f, old), m.orientation) for f in m.faces]
        m.focus = turn_box(unturn_box(m.focus, old), m.orientation) if m.focus else []
        if m.trim:
            m.trim = {**m.trim, "box": [round(v, 5) for v in turn_box(unturn_box(m.trim["box"], old), m.orientation)]}
        write_views(m)
        m.version += 1
        return m

    with ThreadPoolExecutor(5) as pool:
        for m in pool.map(turn, photos) if turns else photos:
            m.orientation_source = "manual"
            # Only these: a task may have moved the file meanwhile, and its new path must stay.
            m.save(update_fields=["orientation", "orientation_source", "faces", "focus", "trim", "color", "version"])
    if photos:
        choices.touch(photos[0].trip_id, [m.id for m in photos])


def cut(m, to):
    """Crop and straighten a photo, or show all of it again with None. The original doesn't change."""
    m.trim = to
    write_views(m)
    m.version += 1
    m.save(update_fields=["trim", "color", "version"])
    choices.touch(m.trip_id, [m.id])


NEWEST, COUNTING = {}, threading.Lock()


def too_old(made, called, most):
    """Files that make room for the one that was just made, so there are never more than `most` that are called like this.

    All folders are only looked through once, because a large library has one for each of ten thousands of photos.
    """
    with COUNTING:
        kept = NEWEST.get((settings.CACHE_DIR, called))
        if kept is None:
            found = []
            for p in settings.CACHE_DIR.glob(f"*/{called}"):
                with suppress(FileNotFoundError):
                    found.append((p.stat().st_mtime, p))
            kept = NEWEST[settings.CACHE_DIR, called] = [p for _, p in sorted(found)]
        if made in kept:
            kept.remove(made)
        kept.append(made)
        old = kept[:-most]
        del kept[:-most]
    return old


def moments(m):
    """Frames across a Live Photo's clip to pick one from, and the photo itself, all turned the way it stands now.

    Returns {"at": seconds of each, "size": a picked frame's size, "main": the photo's size, "o": rotation}.
    """
    home = folder(m.id)
    with LISTING:
        listed = home / "moments.json"
        out = json.loads(listed.read_text()) if listed.exists() else {}
        if out.get("o") != m.orientation:
            found, tag = helper.run("moments", m.clip.path, home, MOMENTS)[-1], files.read_exif(m.path)["orientation"]
            if not found["at"]:
                raise UserError("No frames could be read from this Live Photo")
            if m.orientation != tag:
                for i in range(len(found["at"])):
                    p = home / f"moment-{i}.jpg"
                    with Image.open(p) as im:
                        turned_frame = files.rotated(files.unrotated(files.to_srgb(im), tag), m.orientation)
                    save_whole(turned_frame, p, 85)
            with Image.open(home / "base.jpg") as im:
                save_whole(files.rotated(im.convert("RGB"), m.orientation), home / "still.jpg", 88)
            with files.open_photo(m.path) as im:
                main = im.size
            size, flip = (found["width"], found["height"]), files.sideways(m.orientation)
            out = {"at": found["at"], "size": size[::-1] if flip != files.sideways(tag) else size, "main": main[::-1] if flip else main, "o": m.orientation}
            listed.write_text(json.dumps(out))
            for old in too_old(listed, "moments.json", 40):
                for p in [old, *old.parent.glob("moment-*.jpg")]:
                    p.unlink(missing_ok=True)
        return out


def pick_frame(m, seconds):
    """Let a frame of its clip stand for a Live Photo, or the photo itself again with None. No original changes."""
    # The clip is cut closer than the photo, so a crop of one means nothing on the other.
    old, m.frame, m.trim = m.frame, seconds, None
    with open_full(m) as im:
        m.width, m.height = im.size
    describe(m, helper.run("vision", lines=[f"{m.orientation}\t{base_path(m)}"])[0])
    write_views(m)
    m.version += 1
    m.save(update_fields=["frame", "width", "height", "faces", "focus", "trim", "color", "version"])
    choices.touch(m.trip_id, [m.id])
    if old is not None and old != seconds:
        (folder(m.id) / f"frame-{round(old * 1000)}.png").unlink(missing_ok=True)


def spot(m, x, y):
    """A small square of the photo at full size around a place in it, given as shares. One near an edge moves inward."""
    with Image.open(full_image(m)) as im:
        side = max(1, round(SPOT * max(im.size)))
        left, top = (round(min(max(at * length - side / 2, 0), max(0, length - side))) for at, length in zip((x, y), im.size))
        return im.crop((left, top, min(left + side, im.width), min(top + side, im.height))).convert("RGB")


def full_image(m):
    """Full-size upright JPEG for zooming, made when first needed."""
    out = folder(m.id) / f"full-{m.orientation}{'' if m.frame is None else f'-{round(m.frame * 1000)}'}{m.trim and '-' + hashlib.sha256(trim.key(m.trim).encode()).hexdigest()[:12] or ''}.jpg"
    if not out.exists():
        with open_full(m) as im:
            im = trim.on_photo(files.rotated(files.to_srgb(im), m.orientation), m.trim)
        save_whole(im, out, 90)
        for p in too_old(out, "full-*.jpg", 150):
            p.unlink(missing_ok=True)
    return out
