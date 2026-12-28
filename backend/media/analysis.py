"""Previews, orientation, sharpness and similar-shot groups."""
import base64
import io
import math
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

import cv2
import numpy as np
from django.conf import settings
from PIL import Image

from . import files, helper
from .auth import UserError
from .models import Group, Media

TILES = 24
BURST_GAP, SCENE_GAP = timedelta(seconds=10), timedelta(minutes=3)
BURST_DISTANCE, SCENE_DISTANCE = 0.62, 0.42
SOFT, DARK = 0.006, 40


def folder(media_id):
    return settings.CACHE_DIR / str(media_id)


def tile_sharpness(im):
    """Two grids: fine detail relative to contrast (so plain skies don't count as blur), and brightness."""
    gray = np.asarray(im.convert("L"), dtype=np.float32)
    gray = cv2.GaussianBlur(gray, (0, 0), 0.8)
    fine = cv2.Laplacian(gray, cv2.CV_32F) ** 2
    mean = cv2.resize(gray, (TILES, TILES), interpolation=cv2.INTER_AREA)
    spread = cv2.resize(gray ** 2, (TILES, TILES), interpolation=cv2.INTER_AREA) - mean ** 2
    detail = cv2.resize(fine, (TILES, TILES), interpolation=cv2.INTER_AREA)
    return np.stack([np.where(spread > 25, detail / (spread + 40), 0), mean])


def subject_sharpness(tiles, boxes):
    """Sharpness and brightness of the subject, or of the whole frame without one."""
    picks = []
    for x, y, w, h in boxes:
        a, b = int(max(0, y) * TILES), int(max(0, x) * TILES)
        picks.append(tiles[:, a:max(a + 1, math.ceil((y + h) * TILES)), b:max(b + 1, math.ceil((x + w) * TILES))].reshape(2, -1))
    detail, light = np.concatenate(picks, axis=1) if picks else tiles.reshape(2, -1)
    detail = detail[detail > 0]
    return (float(np.percentile(detail, 85)) if len(detail) else None), float(light.mean())


def turn_box(b, o):
    """Move a box from the stored image to the image as shown."""
    x, y, w, h = b[:4]
    return {1: [x, y, w, h], 8: [y, 1 - x - w, h, w], 6: [1 - y - h, x, h, w], 3: [1 - x - w, 1 - y - h, w, h]}.get(o, [x, y, w, h])


def unturn_box(b, o):
    return turn_box(b, {8: 6, 6: 8}.get(o, o))


def write_views(m):
    """Make the rotated thumbnail and screen-size view from the stored base image."""
    with Image.open(folder(m.id) / "base.jpg") as base:
        view = files.rotated(base.convert("RGB"), m.orientation)
    view.save(folder(m.id) / "view.jpg", quality=88, icc_profile=files.srgb_profile())
    view.thumbnail((520, 520), Image.Resampling.LANCZOS)
    view.save(folder(m.id) / "thumb.jpg", quality=82, icc_profile=files.srgb_profile())


def prepare(m):
    """Read details and make the base image. Returns True when the orientation still needs detecting."""
    d = folder(m.id)
    d.mkdir(parents=True, exist_ok=True)
    raw = Path(m.path).suffix.lower() in files.RAW
    exif = files.read_exif(m.path)
    m.taken_at = exif.get("taken_at") or m.taken_at or datetime.fromtimestamp(Path(m.path).stat().st_mtime)
    m.camera, m.iso = exif.get("camera", ""), exif.get("iso")
    if exif.get("latitude") is not None:
        m.latitude, m.longitude = exif["latitude"], exif["longitude"]
    xmp = next((c for c in m.companions if c.lower().endswith(".xmp") and Path(c).exists()), None)
    side = files.sidecar_orientation(xmp) if xmp and raw else None
    tag = exif.get("orientation") or 1
    m.orientation, m.orientation_source = (side, "sidecar") if side else (tag, "camera" if tag != 1 or not raw else "")
    with files.open_photo(m.path, 3000) as im:
        if im.format == "HEIF":
            m.orientation = 1  # Already turned upright when opened
        m.width, m.height = im.size
        im.draft("RGB", (2900, 2900))
        im = files.to_srgb(im)
    im.thumbnail((3000, 3000), Image.Resampling.BOX)
    np.save(d / "tiles.npy", tile_sharpness(im))
    im.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
    im.save(d / "base.jpg", quality=92)
    return m.orientation_source in ("", "sidecar") and m.orientation in (1, 6, 8)


def prepare_video(m):
    d = folder(m.id)
    d.mkdir(parents=True, exist_ok=True)
    info = helper.run("video", m.path, d, 6)[-1]
    m.duration, m.width, m.height, m.camera = info["duration"], info["width"], info["height"], info.get("camera", "")
    created = re.match(r"(\d{4}-\d\d-\d\d)T(\d\d:\d\d:\d\d)(Z|[+-]\d\d:?\d\d)?", info.get("created", ""))
    if created:
        when = datetime.fromisoformat(f"{created[1]}T{created[2]}")
        if created[3] == "Z":
            when = datetime.fromisoformat(f"{created[1]}T{created[2]}+00:00").astimezone().replace(tzinfo=None)
        m.taken_at = when
    m.taken_at = m.taken_at or datetime.fromtimestamp(Path(m.path).stat().st_mtime)
    place = re.match(r"([+-]\d+\.?\d*)([+-]\d+\.?\d*)", info.get("location", ""))
    if place:
        m.latitude, m.longitude = float(place[1]), float(place[2])
    if not info["frames"]:
        raise ValueError("No frames could be read")
    (d / "base.jpg").write_bytes(Path(info["frames"][len(info["frames"]) // 2]).read_bytes())
    m.orientation, m.orientation_source = 1, "camera"


def settle_orientation(rows):
    """Pick orientations for photos whose camera didn't record one.

    Each photo offers evidence (upright faces, recognizable scenes). Neighbors in time tend to be
    held the same way, so the best sequence is chosen for the whole run (Viterbi).
    Only upright faces may overrule a sidecar: on real trips scene guesses did so wrongly.
    rows: [(media, faces, scene, fixed orientation or None, sidecar orientation or None)] in time order.
    """
    states, prior, stay = (1, 8, 6), (.3, .66, .04), .8
    if not rows:
        return
    jump = [[math.log(stay if a == b else (1 - stay) * prior[b] / (1 - prior[a])) for b in range(3)] for a in range(3)]

    def evidence(faces, scene, fixed, sidecar):
        fixed = fixed or (sidecar if not any(faces.values()) else None)
        if fixed:
            return [0 if s == fixed else -50 for s in states]
        top = max(max(scene.values(), default=0), 1e-6)
        return [4 * sum(f[4] for f in faces.get(str(s), [])) + 2 * scene.get(str(s), 0) / top + (3 if s == sidecar else 0) + math.log(p) for s, p in zip(states, prior)]

    ev = [evidence(*r[1:]) for r in rows]
    score, back = ev[0], []
    for e in ev[1:]:
        best = [max(range(3), key=lambda i: score[i] + jump[i][j]) for j in range(3)]
        score = [score[best[j]] + jump[best[j]][j] + e[j] for j in range(3)]
        back.append(best)
    j = max(range(3), key=lambda i: score[i])
    path = [j]
    for best in reversed(back):
        j = best[j]
        path.append(j)
    for (m, faces, _, fixed, sidecar), j in zip(rows, reversed(path)):
        if not fixed and not (sidecar and not faces.get(str(states[j]))):
            m.orientation = states[j]
            m.orientation_source = "sidecar" if sidecar == states[j] else "detected" if faces.get(str(states[j])) else "guessed"


def distance(a, b):
    return float(np.linalg.norm(np.frombuffer(a, np.float32) - np.frombuffer(b, np.float32)))


def regroup(trip):
    """Group shots of the same moment. Keeps groups you already settled when their photos are unchanged."""
    items = [m for m in trip.media.filter(state=Media.ACTIVE, kind=Media.PHOTO).exclude(fingerprint=None) if m.taken_at]
    settled = {frozenset(g.media.values_list("id", flat=True)) for g in trip.groups.filter(resolved=True)}
    sets = []
    for m in items:
        best = None
        for members in sets[-40:]:
            gap = m.taken_at - members[-1].taken_at
            if gap > SCENE_GAP:
                continue
            # Compare with the whole group, so a slow pan doesn't chain unrelated shots together.
            d = np.mean([distance(m.fingerprint, o.fingerprint) for o in members[-8:]])
            if d < (BURST_DISTANCE if gap <= BURST_GAP else SCENE_DISTANCE) and (not best or d < best[0]):
                best = d, members
        best[1].append(m) if best else sets.append([m])
    trip.media.update(group=None)
    trip.groups.all().delete()
    for members in sets:
        if len(members) > 1:
            ids = [m.id for m in members]
            g = Group.objects.create(trip=trip, resolved=frozenset(ids) in settled)
            Media.objects.filter(id__in=ids).update(group=g)


def subject_boxes(m):
    return [unturn_box(f, m.orientation) for f in m.faces] or ([unturn_box(m.focus, m.orientation)] if m.focus else [])


def score(m):
    tiles = folder(m.id) / "tiles.npy"
    if tiles.exists():
        m.sharpness, light = subject_sharpness(np.load(tiles), subject_boxes(m))
        m.soft = m.sharpness is not None and m.sharpness < SOFT and light > DARK


def analyze(trip, progress):
    todo = list(trip.media.filter(analyzed=False, state=Media.ACTIVE))
    total, done = len(todo), 0
    photos, unsure = [], set()

    def attempt(m):
        try:
            return m, (prepare(m) if m.kind == Media.PHOTO else prepare_video(m)), ""
        except (OSError, ValueError, SyntaxError, UserError, cv2.error) as e:
            return m, None, str(e) or type(e).__name__

    with ThreadPoolExecutor(5) as pool:
        for m, needs, error in pool.map(attempt, todo):
            done += 1
            progress(done, total * 2, m.filename)
            m.error = error
            if error:
                m.analyzed = True
                m.taken_at = m.taken_at or datetime.fromtimestamp(0)
                m.save()
                continue
            photos.append(m)
            if needs:
                unsure.add(m.id)

    by_path, seen = {str(folder(m.id) / "base.jpg"): m for m in photos}, {}
    for out in helper.stream("vision", lines=by_path):
        done += 1
        m = by_path[out["path"]]
        seen[m.id] = out
        if "print" in out:
            m.fingerprint = base64.b64decode(out["print"])
        progress(done, total * 2, m.filename)
    photos.sort(key=lambda m: (m.taken_at, m.filename))
    empty = {"faces": {}, "scene": {}}
    stills = [m for m in photos if m.kind == Media.PHOTO]
    settle_orientation([(m, seen.get(m.id, empty)["faces"], seen.get(m.id, empty)["scene"], None if m.id in unsure else m.orientation,
                         m.orientation if m.orientation_source == "sidecar" else None) for m in stills])

    def finish(m):
        out = seen.get(m.id, empty)
        m.faces = [f[:4] for f in out["faces"].get(str(m.orientation), []) if f[2] * f[3] > 0.0004]
        m.focus = turn_box(out["salient"], m.orientation) if "salient" in out else []
        score(m)
        write_views(m)
        m.analyzed = True
        m.version += 1
        return m

    with ThreadPoolExecutor(5) as pool:
        for m in pool.map(finish, photos):
            m.save()
    regroup(trip)
    return {"analyzed": len(photos), "unreadable": total - len(photos)}


def rotate(m, orientation):
    old = m.orientation
    m.faces = [turn_box(unturn_box(f, old), orientation) for f in m.faces]
    m.focus = turn_box(unturn_box(m.focus, old), orientation) if m.focus else []
    m.orientation, m.orientation_source = orientation, "manual"
    write_views(m)
    m.version += 1
    m.save()


def full_image(m):
    """Full-size upright JPEG for zooming, made when first needed."""
    out = folder(m.id) / f"full-{m.orientation}.jpg"
    if not out.exists():
        with files.open_photo(m.path) as im:
            im = files.rotated(files.to_srgb(im), m.orientation)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=90, icc_profile=files.srgb_profile())
        out.write_bytes(buf.getvalue())
        old = sorted(settings.CACHE_DIR.glob("*/full-*.jpg"), key=lambda p: p.stat().st_mtime)[:-150]
        for p in old:
            p.unlink(missing_ok=True)
    return out
