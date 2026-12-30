"""Makes each file of Album and Share from its original, and names what it's made from. `finish.py` says which ones and where they go.

Good to know:
- The preview plays a small HDR copy of a clip (`files/<id>/hdr`, made when first asked for) if its files will be HDR, and `play.mp4` until that's there.
- A clip that's matched to a picture plays a small copy as well (`matched_view`), made by the same code as its files, so it can't look different. A Mac's Chrome shows any video about
  8 levels lighter than the same colors in a picture, also `play.mp4`, so it still gets a little lighter when it starts.
- `draw` runs on several threads at once (`ahead.py`), so it must not ask the database or write outside the folder it's given.
"""
import hashlib
import json
import logging
import os
import tempfile
import threading
from pathlib import Path

from PIL import Image

from . import analysis, arrange, away, clips, export, files, formats, instagram, looks, match, platforms, redate, reference, trim, video
from .auth import UserError
from .instagram import FEED, STORY, crop_box
from .models import Media

logger = logging.getLogger(__name__)
# What's drawn for Share: a post, a story, and a photo's own place in a story with several, which are put together afterwards.
POST, ALONE, PLACE = "feed_file", "story_file", "place"
# Part of what every file is made from. It goes up when the app starts making the same file differently.
RECIPE = 1


def capture_exif(m, place):
    exif = Image.Exif()
    exif[272] = m.camera
    detail = exif.get_ifd(34665)
    if m.taken_at:
        stamp = m.taken_at.strftime("%Y:%m:%d %H:%M:%S")
        exif[306] = stamp
        detail[36867] = detail[36868] = stamp
    if m.iso:
        detail[34855] = m.iso
    if place and m.latitude is not None and m.longitude is not None:
        def dms(v):
            v = abs(v)
            return (float(int(v)), float(int(v * 60 % 60)), round(v * 3600 % 60, 3))
        gps = exif.get_ifd(34853)
        gps[1], gps[2] = "N" if m.latitude >= 0 else "S", dms(m.latitude)
        gps[3], gps[4] = "E" if m.longitude >= 0 else "W", dms(m.longitude)
    return exif


def save_jpeg(im, m, out, place, quality=93, target=None):
    """With a target it's as good as that takes."""
    out.parent.mkdir(parents=True, exist_ok=True)
    details = {"icc_profile": files.srgb_profile(), "exif": capture_exif(m, place)}
    if target:
        export.save(im, out, target, **details)
    else:
        im.save(out, "JPEG", quality=quality, subsampling=0, **details)
    if m.taken_at and m.taken_at.year > 1970:
        os.utime(out, (m.taken_at.timestamp(),) * 2)


def facts_of(m):
    """What a video is like, looked up once."""
    if m.facts is None:
        away.needed(m)
        m.facts = video.about(m.path)
        Media.objects.filter(id=m.id).update(facts=m.facts)
    return m.facts


def clip_job(m, target, crop=None, piece=None, hdr=True, how=None):
    """How one file of a video is made. `crop` is the owner's as a part of the picture, all of it, or nothing for the automatic one. `how` is the picture it's made to look like."""
    facts, whole = facts_of(m), instagram.is_whole(crop)
    box = (0, 0, *facts["size"]) if whole else crop_box(*facts["size"], platforms.LIMITS[target].shape, arrange.subject(m), crop)[0]
    return clips.job(facts, target, box, piece, m.slow, hdr, looks.for_video(m), instagram.around(m.color) if whole else None, how)


def share_clip(m, job, out, gone=None):
    """Make a video for Instagram as `clip_job` says: cropped, at a steady rate and within every limit, without the place or the date. `gone` stops it when nobody waits for it anymore."""
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(f".{out.stem}.part.mov")
    try:
        with tempfile.TemporaryDirectory() as temp:
            video.share(m.path, part, {**job, "match": job["match"] and str(reference.table(m, job["match"], Path(temp) / "match.cube"))}, gone)
        os.rename(part, out)
    finally:
        part.unlink(missing_ok=True)


# One at a time: each takes as much work as a video for Instagram.
SHOWING = threading.Lock()


def hdr_view(m):
    """A small copy of an HDR clip that's still HDR, for the preview. Made when it's first asked for. Nothing if its copies aren't HDR, or it takes too long to make."""
    out = analysis.folder(m.id) / "hdr.mov"
    if m.kind != Media.VIDEO or m.error or looks.for_video(m):
        return None
    with SHOWING:
        try:
            if not out.exists():
                if m.state == Media.AWAY:
                    # The normal preview shows then.
                    return None
                facts = facts_of(m)
                if not facts["hdr"] or facts["seconds"] > 180:
                    return None
                share_clip(m, clips.small(facts), out)
        except (UserError, OSError):
            logger.exception("There's no small HDR copy of %s", m.id)
            return None
    return out


def matched_view(m, how, gone=lambda: False):
    """A small copy of a clip that's made to look like a picture, for the preview to play. It's made the same way as the ones in Share, so it looks the same. Nothing if it takes too long to make,
    or if whoever asked for it is `gone`."""
    how = {**how, "glow": 0, "grain": 0}
    name = hashlib.sha256(json.dumps([match.CLIPS, reference.key(how), looks.key(m), str(analysis.subjects(m)[0])]).encode()).hexdigest()[:16]
    out = analysis.folder(m.id) / f"matched-{name}.mov"
    with SHOWING:
        try:
            if not out.exists():
                if gone() or m.state == Media.AWAY or (facts := facts_of(m))["seconds"] > 180:
                    return None
                share_clip(m, clips.small(facts, looks.for_video(m), how), out, gone)
                for old in analysis.too_old(out, "matched-*.mov", 40):
                    old.unlink(missing_ok=True)
        except video.Stopped:
            return None
        except (UserError, OSError):
            logger.exception("There's no small matched copy of %s", m.id)
            return None
    return out


def clip_files(m, places, hdr):
    """The videos made of one that's shared, as (target, which one, of how many, how, what it's made from). `places` is what `share_frames` says of it: only
    where the owner wants it."""
    out = []
    for target, what in ((platforms.REEL, POST), (platforms.STORY, ALONE)):
        if what not in places:
            continue
        found = clips.pieces(facts_of(m), target, m.slow)
        for n, piece in enumerate(found, 1):
            _, crop, how = places[what]
            job = clip_job(m, target, crop, piece, hdr, how)
            # One that isn't matched to a picture is named as before there was that, so it isn't made again.
            out.append((target, n, len(found), job, recipe(m, "clip", clips.VERSION, {k: v for k, v in job.items() if k not in ("look", "match")}, *([match.CLIPS, reference.key(how), analysis.subjects(m)[0]] if how else []))))
    return out


def shared_from(m, places, hdr):
    """Names what the files in Share are made from, to tell whether they still match."""
    if m.kind == Media.VIDEO:
        return [of for *_, of in clip_files(m, places, hdr)]
    return [crop_recipe(m, what, *place) for what, place in places.items()]


def crop_recipe(m, what, size, crop, how=None):
    # A photo that isn't matched to a picture is named as before there was that, so it isn't made again.
    return recipe(m, what, arrange.subject(m), export.VERSION, size, crop, instagram.is_whole(crop) and instagram.around(m.color), *([reference.key(how), analysis.subjects(m)[0]] if how else []))


def album_video(m, out):
    """A video with a look, or one that Google Photos can't take as it is, as one that it can."""
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(f".{out.stem}.part{out.suffix}")
    part.unlink(missing_ok=True)
    look = looks.for_video(m)
    try:
        video.convert(m.path, part, private=False, created=m.taken_at, look=look, place=(m.latitude, m.longitude) if look and m.latitude is not None else None)
        if m.read_at:
            # macOS brings along the time that the original says.
            redate.put(part, m.read_at, m.taken_at)
        os.utime(part, (m.taken_at.timestamp(),) * 2)
        os.rename(part, out)
    finally:
        part.unlink(missing_ok=True)


def upright(m):
    with analysis.open_full(m) as im:
        return files.rotated(files.to_srgb(im), m.orientation)


def sources_of(m):
    """The photo a file is made from, by id, with the clip its picture comes from. They're in the log, to look at before that file is removed."""
    return [m.id] if m.frame is None else [m.id, m.clip.id]


def recipe(m, what, *more):
    """Names everything a file is made from. As long as that stays the same, the file is right and isn't made again."""
    # Those don't say when they were taken, so a clock that was put right changes nothing about them.
    when = m.said_at if what in ("clip", PLACE) else m.taken_at
    details = [RECIPE, what, m.sha256, m.orientation, m.frame, m.frame is not None and m.clip.sha256, looks.key(m), str(when), m.camera, m.iso, m.latitude, m.longitude, *more]
    return hashlib.sha256(json.dumps(details).encode()).hexdigest()


def story_recipe(story, frames):
    places = [crop_recipe(m, PLACE, *frames[m.id][PLACE]) for m in story.photos]
    # It has the time of its first photo.
    first = story.photos[0]
    return hashlib.sha256(json.dumps([RECIPE, places, instagram.frames(story.layout, STORY, story.lines, story.gap), instagram.SPACE_COLOR, *([str(first.taken_at)] if first.read_at else [])]).encode()).hexdigest()


def recipes(share, frames):
    """{photo: names for everything its files in Share are made from}, with the whole story for one that's in a layout."""
    whole = {m.id: story_recipe(s, frames) for s in share.stories if s.layout for m in s.photos}
    return {m.id: [whole[m.id] if what == PLACE else crop_recipe(m, what, *frame) for what, frame in frames.get(m.id, {}).items()]
            for m in {m.id: m for group in (*share.posts, *(s.photos for s in share.stories)) for m in group}.values() if m.kind == Media.PHOTO}


def share_frames(share):
    """{photo or video: {what's made of it for Share: (its size, the owner's crop, the picture it's made to look like)}}. A photo can be made smaller, but never larger, unless it's in a layout."""
    out = {m.id: {POST: (STORY if m.kind == Media.VIDEO else FEED, share.crop(m, arrange.FEED), share.match(m, arrange.FEED))} for post in share.posts for m in post}
    for story in share.stories:
        for m, (left, top, right, bottom) in story.frames(STORY):
            out.setdefault(m.id, {})[PLACE if story.layout else ALONE] = (right - left, bottom - top), share.crop(m, arrange.STORY), share.match(m, arrange.STORY)
    return out


def draw(m, folder, wanted):
    """Make the pictures of one photo that are wanted, under hidden names. Each of them, and the photo's "size", is a path or what went wrong.

    `wanted` is {what: its size, the owner's crop and the picture it's made to look like}, or nothing for the album, which isn't cropped.

    Several of these run at the same time, so it doesn't ask the database or write anywhere else.
    """
    try:
        image = upright(m)
    except Exception as e:
        return dict.fromkeys((*wanted, "size"), e)
    out = {"size": trim.size_of(image.size, m.trim)}
    try:
        image = looks.on_photo(image, m) if wanted else image
    except Exception as e:
        return out | dict.fromkeys(wanted, e)
    for what, frame in wanted.items():
        path = folder / f"{m.id}-{what}.{'png' if what == PLACE else 'jpg'}"
        try:
            if what == "album":
                save_jpeg(image, m, path, place=True)
            else:
                size, crop, how = frame
                cropped = instagram.picture(image, size, arrange.subject(m), crop, instagram.around(m.color), exact=what == PLACE, dress=how and reference.dress(m, how, image))
                # A place in a story is only encoded once, with the rest of that story.
                cropped.save(path, compress_level=1) if what == PLACE else save_jpeg(cropped, m, path, place=False, target=platforms.FEED if what == POST else platforms.STORY)
            out[what] = path
        except Exception as e:
            out[what] = e
    return out


def exact(m, out, problems):
    """An exact copy of an original for the album, with the right time in it if its camera had a wrong one. Returns the sum of what it wrote, and whether that's from what was imported."""
    files.clone(m.path, out)
    if m.read_at:
        changes = redate.put(out, m.read_at, m.taken_at)
        sha, before = redate.same_but(out, changes)
        if changes and before == m.sha256:
            if m.taken_at.year > 1970:
                os.utime(out, (m.taken_at.timestamp(),) * 2)
            return sha, True
        if changes:
            # It isn't what was imported, so it has to be looked at as it is.
            out.unlink()
            files.clone(m.path, out)
        elif before == m.sha256 and (m.kind == Media.VIDEO or files.read_exif(out).get("taken_at")):
            problems.append({"file": m.filename, "problem": "Its copy in Album still says the time from the camera, because this kind of file can't be changed safely. It's in the right place in the app"})
    sha = files.hash_file(out)
    if sha != m.sha256:
        # Someone edited it, or the disk is failing. What can't be opened is of no use to anybody.
        try:
            formats.whole(out)
            if m.kind != Media.VIDEO:
                with files.open_photo(out) as im:
                    im.load()
        except Exception as e:
            raise UserError(f"It isn't the file that was imported anymore. {formats.why(e) or e}") from e
        problems.append({"file": m.filename, "problem": "It isn't the file that was imported anymore: it was edited, or it's damaged. Album has it as it is now, so take a look at it"})
    return sha, sha == m.sha256


def put_together(story, folder, out):
    """Make a story of several photos from what was drawn of each."""
    whole = Image.new("RGB", STORY, instagram.SPACE_COLOR)
    for m, (left, top, _, _) in story.frames(STORY):
        with Image.open(folder / f"{m.id}-{PLACE}.png") as im:
            whole.paste(im, (left, top))
    save_jpeg(whole, story.photos[0], out, place=False, target=platforms.STORY)
