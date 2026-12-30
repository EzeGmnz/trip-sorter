"""Turns votes into folders: Album, Share/Feed, Share/Stories and Rejects.

Album can be divided into numbered folders, one for each part of the trip or each day, that start with a title picture.
What the owner put together, like "Portugal tiles", then has a folder too. Each photo is in one of them only.

Good to know:
- What was done is in an `Action`. `details["used"]` holds the choice, rotation, frame and look each photo had when the folders were made. The app compares
  it with the choices now to say when the folders are out of date. `details["shared"]` says what each file in Share was made from, and `details["share"]`
  how they were arranged. Finish says it once when either is out of date.
- Every file in the log has `of`, which names all it's made from (`recipe`). Finishing again sets files aside in the hidden folder and puts back those with
  the same `of`, so only what changed is made. Raise `RECIPE` when the app starts making the same file differently, and `export.VERSION` or `clips.VERSION`
  for photos or videos for Instagram.
- A file is made in a hidden folder and logged with its hash before it gets its place and name, so one that can be seen is always known. That folder is new
  for each finish, `.making-` and a random name, and it's in the log (`making`) before it exists. Only folders named there are ever cleared. Never remove a
  file because of how its name starts: it could be the owner's.
- An editor can still have a file open that was set aside in that folder, and save it. So `clear` compares each with the log just before removing it, also
  after an interruption. An edited one gets its name back, or the nearest free one (`put_back`), and is reported. One that can't be read stays.
- A file that an editor saved where the app wanted to put one stays and is reported, and counts as the photo's edited version from the next finish on.
  Edited files, and photos moved to another section by hand, are brought along (`carried`) instead of made again next to it.
- Every name in `Album` has to be its own (`output_names`), or the second photo passes for an edited version of the first and is left out without a word.
- The owner can divide `Album` by part or by day. It's off until they do, and stays with the finish (`details["by"]`), so a later finish that doesn't say
  keeps it. Sections get folders like `01 Sintra` that start with `00 Sintra.jpg`. Photos in no named part go in `Other photos`, last. Only `album_files`
  knows the order, and Finder, Google and the counts all follow it.
- Names in `Share` get a number in front only once the owner put posts or stories in order, and only if the names alone wouldn't give it. Posts and reels
  have one row of numbers, so `03` in `Reels` comes after `02` in `Feed`. `share` in the log says which post or story a file is, and which piece of a long
  one (`story:7:2/3`), so an edited one moves to its new number and is never made again next to it, unless `InUse` says another trip uses it: then it keeps
  its name.
- A story with several photos is put together after all photos are drawn, from pieces that `draw` left in the hidden folder. One photo that can't be drawn
  only costs that story.
- A Live Photo and its clip go to `Rejects` and to the Trash as one, or not at all. Finishing brings home what an undo had to leave in `Rejects`.
- The preview plays a small HDR copy of a clip (`files/<id>/hdr`, made when first asked for) if its files will be HDR, and `play.mp4` until that's there.
"""
import csv
import hashlib
import json
import logging
import os
import re
import secrets
import stat
import threading
from bisect import bisect_left
from collections import Counter
from contextlib import suppress
from datetime import datetime
from functools import cache, cached_property
from pathlib import Path

from PIL import Image

from . import analysis, arrange, away, choices, clips, collect, export, files, formats, instagram, looks, platforms, tell, titles, video
from . import parts as splitting
from .ahead import Ahead
from .auth import UserError
from .files import same
from .instagram import FEED, STORY, crop_box  # noqa: F401
from .inuse import InUse
from .models import Action, Media, Source, Trip, Vote

logger = logging.getLogger(__name__)
# What's drawn for Share: a post, a story, and a photo's own place in a story with several, which are put together afterwards.
POST, ALONE, PLACE = "feed_file", "story_file", "place"
PARTS, DAYS = "parts", "days"
DIVISIONS = ("", PARTS, DAYS)
# How the hidden folder starts where files are made. They only get their place and their name once they're in the log.
MAKING = ".making"
# For copies of photos that aren't chosen, which stay because their original isn't good.
KEPT = "Kept copies"
# Part of what every file is made from. It goes up when the app starts making the same file differently.
RECIPE = 1


def sharing(trip):
    """Trips with the same folder as this one. New ones can't have it, but an earlier version of the app allowed names that only differ in capitals or accents."""
    return [t.name for t in Trip.objects.exclude(id=trip.id).order_by("id") if files.one_folder(trip, t)]


def on_its_own(trip):
    """Raises UserError if another trip has the same folder. Whose file is whose can't be told there, so nothing in it is moved or removed."""
    if names := sharing(trip):
        raise UserError(f"This trip and {', '.join(names)} have the same folder on this Mac, so the app doesn't move or remove anything in it. "
                        "All photos are still there. To go on, add a trip with another name and import them into that one.")


def outcome(m, choice):
    """What the folders hold for a photo with this choice: share, album, reject or nothing."""
    if choice == Vote.REJECT:
        return choice if m.managed else ""
    return choice if choice in (Vote.SHARE, Vote.ALBUM) and not m.error else ""


def made_from(trip):
    """The choice, rotation, picked frame and look each photo had when the folders were made, or None when that isn't known."""
    action = trip.finished_at and trip.actions.filter(kind="finish", undone_at=None).order_by("-id").first()
    return action.details.get("used") if action else None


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


def clip_job(m, target, crop=None, piece=None, hdr=True):
    """How one file of a video is made. `crop` is the owner's as a part of the picture, all of it, or nothing for the automatic one."""
    facts, whole = facts_of(m), instagram.is_whole(crop)
    box = (0, 0, *facts["size"]) if whole else crop_box(*facts["size"], platforms.LIMITS[target].shape, arrange.subject(m), crop)[0]
    return clips.job(facts, target, box, piece, m.slow, hdr, looks.for_video(m), instagram.around(m.color) if whole else None)


def share_clip(m, job, out):
    """Make a video for Instagram as `clip_job` says: cropped, at a steady rate and within every limit, without the place or the date."""
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(f".{out.stem}.part.mov")
    try:
        video.share(m.path, part, job)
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


def clip_files(m, places, hdr):
    """The videos made of one that's shared, as (target, which one, of how many, how, what it's made from). `places` is what `share_frames` says of it."""
    out = []
    for target, what in ((platforms.REEL, POST), (platforms.STORY, ALONE)):
        found = clips.pieces(facts_of(m), target, m.slow)
        for n, piece in enumerate(found, 1):
            job = clip_job(m, target, places[what][1], piece, hdr)
            out.append((target, n, len(found), job, recipe(m, "clip", clips.VERSION, {k: v for k, v in job.items() if k != "look"})))
    return out


def shared_from(m, places, hdr):
    """Names what the files in Share are made from, to tell whether they still match."""
    if m.kind == Media.VIDEO:
        return [of for *_, of in clip_files(m, places, hdr)]
    return [crop_recipe(m, what, *place) for what, place in places.items()]


def crop_recipe(m, what, size, crop):
    return recipe(m, what, arrange.subject(m), export.VERSION, size, crop, instagram.is_whole(crop) and instagram.around(m.color))


def album_video(m, out):
    """A video with a look, or one that Google Photos can't take as it is, as one that it can."""
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(f".{out.stem}.part{out.suffix}")
    part.unlink(missing_ok=True)
    look = looks.for_video(m)
    try:
        video.convert(m.path, part, private=False, created=m.taken_at, look=look, place=(m.latitude, m.longitude) if look and m.latitude is not None else None)
        os.utime(part, (m.taken_at.timestamp(),) * 2)
        os.rename(part, out)
    finally:
        part.unlink(missing_ok=True)


def upright(m):
    with analysis.open_full(m) as im:
        return files.rotated(files.to_srgb(im), m.orientation)


def workshop(trip):
    """A new hidden folder in the trip to make files in. Its name can't be guessed, and it's in the log before the folder is there, so only the app's own is ever cleared."""
    return files.photo_dir(trip) / f"{MAKING}-{secrets.token_hex(8)}"


class Originals:
    """Asked before a copy that the app made is removed for good. If its photo's original isn't there and good now, that copy can be the last one, so it stays.

    It stays where it is as long as its photo is chosen for that. Otherwise it goes to a folder of its own, where it's never uploaded or shared."""

    def __init__(self, trip):
        self.trip, self.photos, self.sums, self.names = trip, {}, {}, {}
        self.folder = files.photo_dir(trip) / KEPT

    @cached_property
    def votes(self):
        return choices.decided(self.trip)

    def in_place(self, c, details):
        """Whether a copy that has to stay can do that where it is."""
        ids, path = self.made_from(c, details), Path(c["path"])
        wanted = [Vote.SHARE] if path.is_relative_to(files.photo_dir(self.trip) / "Share") else choices.KEPT
        # A Live Photo's clip has no choice of its own.
        return path.parent == self.folder or bool(ids) and all((m := self.photos.get(i)) and (m.still_id or self.votes.get(i) in wanted) for i in ids)

    def said(self, c, details, why, now=None):
        """What the owner hears about a copy that stays. Nothing about one that was kept before. `now` is where it went."""
        if Path(c["path"]).parent == self.folder:
            return []
        so = f"a copy the app made of it is in {KEPT} now" if now and now.parent == self.folder else "the copies the app made of it stay"
        return [{"file": why["file"], "problem": f"{why['problem']}, so {so}"}]

    def missing(self, c, details):
        """The photo whose original isn't good and why, for a file from the log that has to stay, or None. `details` is the finish that made it."""
        ids = self.made_from(c, details)
        if ids is None:
            return None
        for i in ids:
            if i not in self.photos:
                self.photos[i] = Media.objects.filter(id=i).first()
        if not ids or None in (found := [self.photos[i] for i in ids]):
            return {"file": Path(c["path"]).name, "problem": "The app can't tell which photo this was made from"}
        return next(({"file": m.filename, "problem": why} for m in found if (why := self.why(m))), None)

    def made_from(self, c, details):
        """The ids of its photos. None for a title picture or a list, which can always be made again, and nothing if it can't be told."""
        if c.get("title") is not None or Path(c["path"]).parent.name == "Review":
            return None
        if "media" in c:
            return c["media"]
        # From before the log said it.
        if c.get("share"):
            return [int(i) for i in c["share"].split(":")[1].split("-")]
        if id(details) not in self.names:
            self.names[id(details)] = {same(name): int(i) for i, name in details.get("names", {}).items()}
        names, stem = self.names[id(details)], same(Path(c["path"]).stem)
        # A long video had a number for each piece.
        i = names.get(stem) or names.get(re.sub(r"-\d+$", "", stem))
        return [i] if i else []

    def why(self, m):
        if m.state == Media.TRASHED:
            return "Its original is in the Trash"
        if m.state == Media.AWAY:
            if m.id not in self.sums:
                self.sums[m.id] = away.good_there(m)
            return "" if self.sums[m.id] else f"Its original is only on {away.names(m.away.all())}"
        try:
            st = os.stat(m.path)
            if not stat.S_ISREG(st.st_mode) or st.st_size != m.size or self.sum(m, [st.st_size, st.st_mtime_ns, st.st_ino]) != m.sha256:
                return f"Its original in {Path(m.path).parent} isn't the file it was"
        except FileNotFoundError:
            return f"Its original isn't in {Path(m.path).parent} now"
        except OSError as e:
            return f"Its original in {Path(m.path).parent} can't be read ({e.strerror})"
        return ""

    def sum(self, m, look):
        """What's in an original now, read from its disk once. One that went bad there still looks as it did, and this Mac may remember it as it was."""
        key = (m.path, *look)
        if key not in self.sums:
            with open(m.path, "rb") as f:
                self.sums[key] = files.hash_on_disk(f)
        return self.sums[key]


SET_ASIDE = re.compile(r"gone|[0-9a-f]{64}$")


def leaving(c):
    """The hidden name of a file in the log while it's being removed. It says which one it is, so after an interruption it's compared before it goes."""
    return f"gone-{hashlib.sha256(c['path'].encode()).hexdigest()}"


def clear(trip):
    """Remove what was made for a finish and didn't get a name, also by one that was interrupted. Returns where files went that someone had edited, and what
    the owner has to hear about copies that stay because their original isn't there.

    One that was set aside was in the folders before, so an editor can still have it open and save it. Each is compared with the log just before it goes.
    """
    back, lost, originals, users = [], [], Originals(trip), None
    for name in set(finishes(trip).values_list("details__making", flat=True)) - {None, ""}:
        folder, known = files.photo_dir(trip) / name, {}
        if not folder.is_dir():
            continue
        # The first finish with this folder is the one the files were set aside from.
        for details in (a.details for a in finishes(trip).filter(details__making=name).order_by("id")):
            for c in [*details["created"], *details.get("stayed", [])]:
                known.setdefault(c.get("of"), (c, details))
                known.setdefault(leaving(c), (c, details))
        for p in list(folder.iterdir()):
            try:
                c, details = known.get(p.name, (None, None))
                if not c and SET_ASIDE.match(p.name):
                    # It was in the folders, and the log doesn't say what it is.
                    logger.warning("%s in %s stays, because nothing says which file it was.", p.name, name)
                    continue
                edited = c and files.hash_file(p) != c["sha256"]
                why = c and not edited and originals.missing(c, details)
                if edited or why:
                    users = users or InUse()
                    if edited:
                        back.append(str(put_back(p, c["path"], users)))
                        continue
                    folder_of = Path(c["path"]).parent if originals.in_place(c, details) else originals.folder
                    folder_of.mkdir(parents=True, exist_ok=True)
                    # In the log before it has the name, so it's still known as the app's.
                    now = files.give_free_name(p, folder_of, Path(c["path"]).name, users.taken, lambda at, c=c: keep_known(trip, [{**c, "path": str(at)}]))
                    lost += originals.said(c, details, why, now)
                else:
                    p.unlink()
            except OSError:
                logger.exception("Something in %s can't be cleared now. The next finish or undo tries again.", name)
        with suppress(OSError):
            folder.rmdir()
    with suppress(OSError):
        originals.folder.rmdir()
    return back, lost


def keep_known(trip, stay):
    """Keep files that stayed in the log, so the next finish or undo still knows them as the app's and not as edited ones."""
    if stay and (action := finishes(trip).first()):
        there = {same(c["path"]) for c in stay}
        for key in ["stayed"] if action.undone_at else ["created", "stayed"]:
            action.details[key] = [c for c in action.details.get(key, []) if same(c["path"]) not in there]
        action.details["stayed" if action.undone_at else "created"] += stay
        action.save(update_fields=["details"])


def put_back(hidden, path, users=None):
    """Give a file that was set aside its name again, or the nearest one that's free. Returns where it is."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return files.give_free_name(hidden, path.parent, path.name, (users or InUse()).taken)


def sources_of(m):
    """The photo a file is made from, by id, with the clip its picture comes from. They're in the log, to look at before that file is removed."""
    return [m.id] if m.frame is None else [m.id, m.clip.id]


def once(problems):
    """Each message once, because a photo can have several copies."""
    return [{"file": f, "problem": p} for f, p in dict.fromkeys((p["file"], p["problem"]) for p in problems)]


def recipe(m, what, *more):
    """Names everything a file is made from. As long as that stays the same, the file is right and isn't made again."""
    details = [RECIPE, what, m.sha256, m.orientation, m.frame, m.frame is not None and m.clip.sha256, looks.key(m), str(m.taken_at), m.camera, m.iso, m.latitude, m.longitude, *more]
    return hashlib.sha256(json.dumps(details).encode()).hexdigest()


def share_frames(share):
    """{photo or video: {what's made of it for Share: (its size, the owner's crop)}}. A photo can be made smaller, but never larger, unless it's in a layout."""
    out = {m.id: {POST: (STORY if m.kind == Media.VIDEO else FEED, share.crop(m, arrange.FEED))} for post in share.posts for m in post}
    for story in share.stories:
        for m, (left, top, right, bottom) in story.frames(STORY):
            out.setdefault(m.id, {})[PLACE if story.layout else ALONE] = (right - left, bottom - top), share.crop(m, arrange.STORY)
    return out


def draw(m, folder, wanted):
    """Make the pictures of one photo that are wanted, under hidden names. Each of them, and the photo's "size", is a path or what went wrong.

    `wanted` is {what: its size and the owner's crop}, or nothing for the album, which isn't cropped.

    Several of these run at the same time, so it doesn't ask the database or write anywhere else.
    """
    try:
        image = looks.on_photo(upright(m), m)
    except Exception as e:
        return dict.fromkeys((*wanted, "size"), e)
    out = {"size": image.size}
    for what, frame in wanted.items():
        path = folder / f"{m.id}-{what}.{'png' if what == PLACE else 'jpg'}"
        try:
            if what == "album":
                save_jpeg(image, m, path, place=True)
            else:
                size, crop = frame
                cropped = instagram.picture(image, size, arrange.subject(m), crop, instagram.around(m.color), exact=what == PLACE)
                # A place in a story is only encoded once, with the rest of that story.
                cropped.save(path, compress_level=1) if what == PLACE else save_jpeg(cropped, m, path, place=False, target=platforms.FEED if what == POST else platforms.STORY)
            out[what] = path
        except Exception as e:
            out[what] = e
    return out


def exact(m, out, problems):
    """An exact copy of an original for the album. Returns the sum of what it wrote."""
    files.clone(m.path, out)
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
    return sha


def put_together(story, folder, out):
    """Make a story of several photos from what was drawn of each."""
    whole = Image.new("RGB", STORY, instagram.SPACE_COLOR)
    for m, (left, top, _, _) in story.frames(STORY):
        with Image.open(folder / f"{m.id}-{PLACE}.png") as im:
            whole.paste(im, (left, top))
    save_jpeg(whole, story.photos[0], out, place=False, target=platforms.STORY)


def output_names(trip, chosen):
    """What each photo is called in the folders, without its ending. Never the same twice, or the second would pass for an edited version of the first."""
    stems, out = Counter(same(Path(m.filename).stem) for m in trip.media.filter(still=None)), {}
    for m in chosen:
        name = Path(m.filename).stem
        if stems[same(name)] > 1 or len(name) > 240:
            name = f"{name[:220]}-{m.id}"
            # Another photo can have that very name, because imports also add numbers.
            while same(name) in stems:
                name += f"-{m.id}"
        out[m.id] = name
    return out


def album_names(trip):
    """{name in Album without its ending: photo}, as it was when the folders were made."""
    action = trip.actions.filter(kind="finish", undone_at=None).order_by("-id").first()
    return {name: int(i) for i, name in action.details.get("names", {}).items()} if action else {}


# Dividing the album

def finishes(trip):
    return trip.actions.filter(kind="finish").order_by("-id")


def division(trip):
    """How the owner last divided the album. Not at all until they choose something."""
    action = finishes(trip).first()
    return action.details.get("by", "") if action else ""


def copied(m, choice):
    """Whether a photo gets a file in Album. One that came from Google Photos is already there, unless it's shared or has another frame or a look."""
    return choice == Vote.SHARE or m.source.kind not in (Source.TAKEOUT, Source.GOOGLE) or m.frame is not None or looks.used(m) is not None


def sections(trip, photos, by):
    """The album in order, as [{"key", "title", "folder", "ids", "days", "first"}]. Without anything that has a name there's nothing to divide by."""
    named, own = splitting.named(trip) if by == PARTS else {}, collect.sections(trip) if by else {}
    if not by or (by == PARTS and not named and not own):
        return []
    found = {}
    for m in photos:
        day = m.taken_at and m.taken_at.date()
        if m.id in own:
            # Not in its part or day as well, because then the album would have it twice.
            key, title = own[m.id]
        elif by == PARTS:
            key, title = (f"part:{m.part_id}", named[m.part_id]) if m.part_id in named else ("", "Other photos")
        else:
            key, title = (f"day:{day}", titles.day_name(day)) if day else ("", "No date")
        s = found.setdefault(key, {"key": key, "title": title, "ids": [], "days": set(), "first": m.taken_at})
        s["ids"].append(m.id)
        s["days"] |= {day} if day else set()
        s["first"] = min(filter(None, (s["first"], m.taken_at)), default=None)
    order = [f"part:{i}" for i in named] if by == PARTS else sorted(k for k in found if k.startswith("day:"))
    out = [found[k] for k in [*order, *dict.fromkeys(key for key, _ in own.values()), ""] if k in found]
    for n, s in enumerate(out, 1):
        s["folder"] = f"{n:0{max(2, len(str(len(out))))}} {files.safe_name(s['title'])[:60].strip(' .')}"
    return out


def divisions(trip):
    """What the album would be divided into, for the owner to choose, and whether the folders still match the parts."""
    votes, by = choices.decided(trip), division(trip)
    photos = [m for m in trip.media.select_related("source", "lut").defer("fingerprint").exclude(state=Media.TRASHED)
              if not m.still_id and votes.get(m.id) in choices.KEPT and not m.error and copied(m, votes[m.id])]
    plan = {way: sections(trip, photos, way) for way in (PARTS, DAYS)}
    action = finishes(trip).filter(undone_at=None).first() if trip.finished_at else None

    def places(found):
        return {i: (s["key"], s["title"]) for s in found for i in s["ids"]}
    details = action.details if action else {}
    made, now = places(details.get("sections", [])), places(plan.get(by, []))
    return {"by": by, "made": by if action else None, "changed": sum(made.get(m.id) != now.get(m.id) for m in photos if str(m.id) in details.get("names", {})),
            **{way: [{"folder": s["folder"], "count": len(s["ids"])} for s in found] for way, found in plan.items()}}


def made_in_album(trip):
    """Every file the app ever put in Album, as {path: the section it's the title picture of, or None for a photo}."""
    out, seen, album = {}, set(), same(files.photo_dir(trip) / "Album") + "/"
    for details in (a.details for a in finishes(trip)):
        for path, key in [(c["path"], c.get("title")) for c in details["created"]] + [(new, key) for _, new, key in details.get("carried", [])]:
            # The latest finish counts, because a photo can be where a title picture was before. Also when only the capitals differ.
            if same(path).startswith(album) and same(path) not in seen:
                seen.add(same(path))
                out[path] = key
    return out


def section_folders(trip):
    """Folders the app made in Album, now or for an earlier finish."""
    return sorted({f for a in finishes(trip) for f in a.details.get("folders", [])})


def listed(folder):
    return [p for p in Path(folder).iterdir() if p.is_file()] if Path(folder).is_dir() else []


def left_in_album(trip):
    """Files from an earlier finish that are still there, because they were edited or put in another section by hand. Like made_in_album."""
    made = made_in_album(trip)
    names, places = {same(Path(p).name) for p, key in made.items() if key is None}, [files.photo_dir(trip) / "Album", *section_folders(trip)]
    moved = {str(p): None for folder in places for p in listed(folder) if same(p.name) in names and not titles.is_title(p)}
    return {**moved, **{p: key for p, key in made.items() if Path(p).exists()}}


def left_in_share(trip):
    """Files from an earlier finish that are still in Share because they were edited, as {path: what it shows}. That's "feed", "reel" or "story" and the number of the photo or video, and for one of several pieces also which one."""
    found, top = {}, same(files.photo_dir(trip) / "Share") + "/"

    def before(path, names):
        # From before files said what they show. Each had the name of its photo.
        i = names.get(same(Path(path).stem))
        return i and f"{arrange.FEED if Path(path).parent.name == 'Feed' else platforms.REEL if Path(path).parent.name == 'Reels' else arrange.STORY}:{i}"
    for details in (a.details for a in finishes(trip)):
        names = {same(name): i for i, name in details.get("names", {}).items()}
        for path, key in [(new, key) for _, new, key in details.get("carried", [])] + [(c["path"], c.get("share") or before(c["path"], names)) for c in details["created"]]:
            if same(path).startswith(top) and key:
                found.setdefault(same(path), (path, key))
    return {path: key for path, key in found.values() if Path(path).exists()}


def title_names(trip):
    """Title pictures by where they are in Album, including ones from before."""
    album = files.photo_dir(trip) / "Album"
    return {os.path.relpath(p, album) for p, key in made_in_album(trip).items() if key is not None}


def album_files(trip):
    """The photos in Album in the order of the album, and the title pictures: ([photo], [(how many photos come before it, title)]).

    Title pictures are known by where the app put them and by what's inside, so one that was edited or moved never passes for a photo.
    """
    album, action = files.photo_dir(trip) / "Album", finishes(trip).filter(undone_at=None).first()
    if not album.exists():
        return [], []
    details = action.details if action else {}
    found, made = details.get("sections", []), {same(p) for p, key in made_in_album(trip).items() if key is not None}
    if found:
        # Everything under it, so a folder that was renamed still counts as part of the album.
        paths = [Path(folder) / name for folder, dirs, names in os.walk(album) for name in names if "/." not in folder.removeprefix(str(album))]
    else:
        paths = [p for folder in [album, *section_folders(trip)] for p in listed(folder)]
    photos = [p for p in paths if not p.name.startswith(".") and files.kind_of(p.name) and same(p) not in made and not titles.is_title(p)]
    if not found:
        return sorted(photos, key=lambda p: (p.parent != album, p)), []
    by_folder, ids = {same(album / s["folder"]): n for n, s in enumerate(found)}, {same(name): int(i) for i, name in details["names"].items()}
    order = {i: (n, k) for n, s in enumerate(found) for k, i in enumerate(s["ids"])}

    def place(p):
        # Files the owner added to Album itself come before the first title.
        n, k = order.get(ids.get(same(p.stem)), (-1, len(order)))
        return by_folder.get(same(p.parent), -1 if p.parent == album else n), k, str(p)
    photos.sort(key=place)
    at, cards = [place(p)[0] for p in photos], [album / s["folder"] / s["picture"] for s in found]
    return photos, [(bisect_left(at, n), c) for n, c in enumerate(cards) if n in at and c.exists()]


def tidy(trip):
    """Remove folders for sections once nothing is in them. Anything the app doesn't know stays, whatever it's called."""
    for folder in map(Path, section_folders(trip)):
        left = list(folder.iterdir()) if folder.is_dir() else [folder]
        if all(p.name == ".DS_Store" for p in left):
            with suppress(OSError):
                for p in left:
                    p.unlink()
                folder.rmdir()


def keeps_hdr(trip):
    """Whether HDR videos stay HDR for Instagram, as the owner last chose. They do until then."""
    action = finishes(trip).first()
    return action.details.get("hdr", True) if action else True


def for_instagram(trip, hdr=None):
    """What finishing makes for Instagram, for the owner to read first: sizes, colors, and what's wrong with the length of a clip."""
    hdr, found = keeps_hdr(trip) if hdr is None else hdr, arrange.shared(trip)
    places = share_frames(arrange.plan(trip, found))
    action = finishes(trip).filter(undone_at=None).first() if trip.finished_at else None
    before, rows, changed = action.details.get("shared") if action else None, [], 0
    for m in found:
        try:
            if m.kind == Media.VIDEO:
                facts = facts_of(m)
                job = clip_job(m, platforms.REEL, places[m.id][POST][1], hdr=hdr)
                rows.append({"id": m.id, "file": m.filename, "seconds": round(clips.length(facts, m.slow), 1), "size": job["size"], "hdr": job["hdr"], "can_hdr": clips.stays_hdr(facts, True, looks.for_video(m)),
                             "fast": facts["rate"] >= clips.FAST, "slow": clips.pace(facts, m.slow)[1] > 1, "stories": len(clips.pieces(facts, platforms.STORY, m.slow)), "says": clips.warnings(facts, m.slow)})
            changed += bool(action) and (before or {}).get(str(m.id)) != shared_from(m, places[m.id], hdr)
        except (UserError, OSError):
            # It can't be read now. Finishing says so.
            continue
    return {"hdr": hdr, "photos": sum(m.kind == Media.PHOTO for m in found), "feed": FEED, "story": STORY, "clips": rows, "changed": changed}


def ready_to_move(trip):
    """Before files move: the folder is this trip's alone, and what an interruption left on its way to the Trash is settled."""
    from . import space
    on_its_own(trip)
    space.recover(trip)


def finish(trip, progress, by=None, hdr=None):
    from . import space
    ready_to_move(trip)
    by, hdr = division(trip) if by is None else by, keeps_hdr(trip) if hdr is None else hdr
    votes = choices.decided(trip)

    def load():
        live = list(trip.media.select_related("source", "lut", "clip").exclude(state=Media.TRASHED))
        return live, [m for m in live if not m.still_id and votes.get(m.id) in (Vote.SHARE, Vote.ALBUM) and not m.error]

    live, chosen = load()
    if not chosen:
        raise UserError("Nothing is marked for the album yet")
    away.before_finish(trip, live, votes)
    # One that an interrupted finish was moving to Rejects is still there, and comes back below.
    last = finishes(trip).filter(undone_at=None).first()
    entries = last.details["moves"] if last else []
    # And one that an interrupted undo was moving is already back.
    moving = {**{old: new for e in entries for old, new in e["files"]}, **{new: e.get("back", {}).get(new, old) for e in entries for old, new in e["files"]}}
    missing = [x for m in chosen for x in ([m] if m.frame is None else [m, m.clip]) if not Path(x.path).exists() and not Path(moving.get(x.path, x.path)).exists()]
    if missing:
        raise UserError(f"{len(missing)} {'original isn' if len(missing) == 1 else 'originals aren'}'t available. Reconnect the drive or put {'it' if len(missing) == 1 else 'them'} back, then try again.",
                        [{"file": x.filename, "problem": f"It isn't in {Path(x.path).parent} now"} for x in missing])
    # A look that can't be opened stops it here, while the folders are still as they were.
    for lut, strength in {looks.used(m) for m in chosen} - {None}:
        looks.open_look(lut, strength)
    # Start clean, so changed votes bring photos back from Rejects. Files that would come out the same are set aside and put back.
    aside, work = {}, workshop(trip)
    undone = undo_last(trip, aside, work) or {}
    # Copies that stayed earlier because their original wasn't there, and couldn't be set aside now.
    before = finishes(trip).first()
    stayed = [c for c in before.details.get("stayed", []) if Path(c["path"]).exists()] if before else []
    live, chosen = load()
    names, base = output_names(trip, chosen), files.photo_dir(trip)
    album, feed, stories, review = base / "Album", base / "Share" / "Feed", base / "Share" / "Stories", base / "Review"
    reels = base / "Share" / "Reels"
    plan = sections(trip, [m for m in chosen if copied(m, votes[m.id])], by)
    for s in plan:
        n, title = s["folder"].split(" ", 1)
        zeros, taken = "0" * len(n), {same(names[i]) for i in s["ids"]}
        while same(f"{zeros} {title}") in taken:
            zeros += "0"
        s["picture"] = f"{zeros} {title}.jpg"
    section_of, titled = {i: s for s in plan for i in s["ids"]}, set()
    left, left_shared, in_use = left_in_album(trip), left_in_share(trip), InUse()
    share = arrange.plan(trip, [m for m in chosen if votes[m.id] == Vote.SHARE])
    frames, feed_names, story_names = share_frames(share), arrange.feed_names(share, names), arrange.story_names(share, names)
    # The name of each story with one photo or video in it. Those with several are made at the end.
    alone = {s.photos[0].id: name for s, name in zip(share.stories, story_names) if not s.layout}
    action = Action.objects.create(trip=trip, kind="finish", details={
        "by": by, "hdr": hdr, "shared": {}, "making": work.name, "sections": [{k: s[k] for k in ("key", "title", "folder", "picture", "ids")} for s in plan],
        "folders": [str(album / s["folder"]) for s in plan if not (album / s["folder"]).exists()], "carried": [],
        "moves": [], "created": stayed, "share": share.says(), "names": {str(m.id): names[m.id] for m in chosen}, "used": {str(m.id): [outcome(m, votes.get(m.id)), m.orientation, m.frame, looks.key(m)] for m in live}})
    work.mkdir(parents=True, exist_ok=True)
    parts, given = dict(trip.parts.values_list("id", "name")), set()
    moves, created, rows, in_google, problems = action.details["moves"], action.details["created"], [], [], undone.get("stuck", [])

    def carry(path, title):
        """Bring the edited version of a file along when the album is divided in another way, instead of making another one next to it."""
        old = next((p for p, key in left.items() if key == title and (title is not None or same(Path(p).name) == same(path.name))), None)
        if old and not path.exists() and not in_use.others(old):
            path.parent.mkdir(parents=True, exist_ok=True)
            action.details["carried"].append([old, str(path), title])
            action.save()
            try:
                files.give_name(old, path)
                del left[old]
            except OSError as e:
                action.details["carried"].pop()
                if not isinstance(e, FileExistsError):
                    problems.append({"file": path.name, "problem": files.not_moved(old, e, "it stays where it was")})
                    return old
        return None

    def come_home(m):
        """Move an original out of Rejects that an undo left there, because it was locked."""
        stuck_there = [p for p in [m.path, *m.companions] if same(Path(p).parent) == same(files.rejects_dir(trip, m.kind)) and Path(p).exists() and not in_use.who(p, trip, m.id)]
        if not stuck_there:
            return
        entry, home = {"media": m.id, "files": [], "back": {}, "looks": {p: look_of(p) for p in stuck_there}, "sums": {p: files.hash_file(p) for p in stuck_there if p != m.path}}, files.originals_dir(trip, m.kind)
        moves.append(entry)
        home.mkdir(parents=True, exist_ok=True)
        for p in stuck_there:
            before = list(entry["files"])

            def note(target, p=p, before=before):
                # As if undoing had moved it, which is what the next undo or an interruption makes of it.
                entry["files"], entry["back"][p] = [*before, [str(target), p]], str(target)
                action.save()
            try:
                files.give_free_name(p, home, Path(p).name, in_use.taken, note)
            except OSError as e:
                entry["files"] = before
                entry["back"].pop(p)
                if votes.get(m.still_id or m.id) != Vote.REJECT:
                    problems.append({"file": Path(p).name, "problem": files.not_moved(p, e, "it stays in Rejects")})
        if entry["back"]:
            m.path, m.companions = entry["back"].get(m.path, m.path), [entry["back"].get(c, c) for c in m.companions]
            m.save(update_fields=["path", "companions"])
        action.save()
    for m in live:
        if m.managed and m.state != Media.AWAY:
            come_home(m)

    def make(path, write, title=None, **known):
        """Write a file unless an edited version from an earlier finish is already there. `known` is what the log keeps about it, like what it's made from.

        `write` can return the sum of what it wrote, if it knows it. Anything else it returns means nothing."""
        if same(path) in given:
            # The second would pass for an edited version of the first, and be left out without a word.
            raise UserError(f"Another file already got the name {path.name}, so this one wasn't made")
        given.add(same(path))
        imported = known.pop("imported", None)
        if left and path.is_relative_to(album):
            if stays := carry(path, title):
                return stays
        if not path.exists():
            temp, old = work / f"file{path.suffix}", aside.pop(known.get("of"), None)
            taken = UserError(f"Another app saved {path.name} there while the folders were being made. That file was kept. Finish again to use it.")
            if old and files.hash_file(old["path"]) != old["sha256"]:
                # An editor that had it open saved it meanwhile, so it's the owner's now.
                if put_back(old["path"], path) != path:
                    raise taken
                if key := known.get("share"):
                    # So it still follows its post or story the next time.
                    action.details["carried"].append([old["path"], str(path), key])
                    action.save()
                return str(path)
            if old:
                # It keeps its hidden name until then, so an edit in between is still noticed.
                temp, sha = Path(old["path"]), old["sha256"]
            else:
                temp.unlink(missing_ok=True)
                sha = write(temp)
                if not isinstance(sha, str):
                    # `write_text` says how many letters it wrote.
                    sha = files.hash_file(temp)
                if imported and sha != imported:
                    # Not what it says it's made from, or it would be put back also once its original is good again.
                    del known["of"]
            path.parent.mkdir(parents=True, exist_ok=True)
            # In the log before it gets its name, so a file that can be seen is never unknown, or half written. Saved each time, because one that's
            # forgotten in an interruption would look edited, and never be removed or updated.
            created.append({"path": str(path), "sha256": sha, **({} if title is None else {"title": title}), **known})
            action.add("created")
            try:
                files.give_name(temp, path)
            except OSError as e:
                created.pop()
                action.add("created")
                raise (taken if isinstance(e, FileExistsError) else e) from None
        return str(path)

    def put_shared(path, key, write, **known):
        """Write a file in Share. `key` says what it shows. Its edited version gets the new name when the order changed, and one of something else is left alone.

        A file that another trip uses too keeps its name, whatever the order is."""
        old = next((p for p, k in left_shared.items() if k == key), None)
        there = next((k for p, k in left_shared.items() if same(p) == same(path)), key)
        ours = old and there == key and same(old) == same(path)
        if there != key or same(path) in given or not ours and (in_use.others(path) or in_use.claimed(path)):
            path = files.free_path(path.parent, path.name, lambda p: same(p) in given or in_use.taken(p))
        if ours or old and in_use.others(old):
            if same(old) != same(path):
                problems.append({"file": Path(old).name, "problem": f"{in_use.elsewhere(old, trip) or 'Another photo'} uses this file where it is, so it kept its name"})
            path = Path(old)
        elif old and not in_use.taken(path):
            action.details["carried"].append([old, str(path), key])
            action.save()
            try:
                files.give_name(old, path)
                left_shared[str(path)] = left_shared.pop(old)
            except OSError as e:
                action.details["carried"].pop()
                if not isinstance(e, FileExistsError):
                    problems.append({"file": Path(old).name, "problem": files.not_moved(old, e, "it kept its name")})
                    path = Path(old)
        return make(path, write, share=key, **known)

    def put(m, name, write, of):
        """Put a photo in the album, in its section if there are any. The first one brings the title picture."""
        s = section_of.get(m.id)
        out = make((album / s["folder"] if s else album) / name, write, of=recipe(m, of), media=sources_of(m), imported=m.sha256 if of == "copy" else None)
        if not s:
            return out
        if s["key"] not in titled:
            titled.add(s["key"])
            try:
                make(album / s["folder"] / s["picture"], lambda p: save_jpeg(
                    titles.picture(s["title"], str(m.taken_at.year) if s["key"].startswith("day:") else titles.days_in_short(s["days"])), titles.details(s["first"]), p, place=False), s["key"])
            except Exception as e:
                problems.append({"file": f"Title picture for {s['title']}", "problem": str(e) or type(e).__name__})
        return out

    @cache
    def way(m):
        """The ending an exact copy would have, its look, and whether it can be one."""
        ext, look = formats.travels(m.path, m.kind), looks.used(m)
        return ext, look, bool(ext) and not look and (m.kind == Media.VIDEO or (m.orientation_source != "manual" and m.frame is None))

    def story_recipe(story):
        places = [crop_recipe(m, PLACE, *frames[m.id][PLACE]) for m in story.photos]
        return hashlib.sha256(json.dumps([RECIPE, places, instagram.frames(story.layout, STORY, story.lines, story.gap), instagram.SPACE_COLOR]).encode()).hexdigest()

    def missing(m):
        """What still has to be drawn of a photo for Share, because it isn't set aside."""
        return {what: frame for what, frame in frames[m.id].items() if (story_recipes[m.id] if what == PLACE else crop_recipe(m, what, *frame)) not in aside}

    story_recipes = {m.id: of for s in share.stories if s.layout for of in [story_recipe(s)] for m in s.photos}

    def pictures():
        """What to draw a little ahead. It only guesses: an edited file is found later, and a problem shows when its turn comes."""
        for m in chosen:
            try:
                wanted = {} if m.kind == Media.VIDEO else {
                    **({"album": None} if copied(m, votes[m.id]) and not way(m)[2] and recipe(m, "album") not in aside else {}),
                    **(missing(m) if votes[m.id] == Vote.SHARE else {})}
            except Exception:
                continue
            if wanted:
                yield m.id, m.width * m.height, (m, work, wanted)

    # A Live Photo's clip goes wherever its photo goes.
    rejected = [m for m in live if votes.get(m.still_id or m.id) == Vote.REJECT and m.managed and m.state != Media.AWAY]
    whole_ones = space.units(rejected)
    total, sizes = len(chosen) + len(whole_ones), {}
    ahead = Ahead(draw, pictures())
    try:
        for n, m in enumerate(chosen):
            progress(n, total, m.filename)
            begun = ahead.take(m.id)
            is_shared, name = votes[m.id] == Vote.SHARE, names[m.id]
            row = {"id": m.id, "file": m.filename, "kind": m.kind, "original": m.path, "orientation": m.orientation, "part": parts.get(m.part_id, ""),
                   "share": is_shared, "look": looks.in_words(m), "album_file": "", "feed_file": "", "reel_file": "", "story_file": "", "note": ""}
            try:
                ext, look, as_is = way(m)

                def drawn(what):
                    found = begun.result() if begun else {}
                    if what not in found:
                        found = draw(m, work, {what: frames.get(m.id, {}).get(what)} if what != "size" else {})
                    if isinstance(found[what], Exception):
                        raise found[what]
                    return found[what]

                def ready(what):
                    """Gives a picture that was drawn the name it's asked for."""
                    return lambda p: os.rename(drawn(what), p)
                if not copied(m, votes[m.id]):
                    in_google.append(m.filename)
                    row["note"] = "Already in Google Photos"
                elif as_is:
                    row["album_file"] = put(m, name + ext, lambda p: exact(m, p, problems), "copy")
                elif m.kind == Media.VIDEO:
                    # In a MOV the place it was taken stays readable.
                    row["album_file"] = put(m, name + (".mov" if look else ".mp4"), lambda p: album_video(m, p), "album")
                else:
                    row["album_file"] = put(m, f"{name}.jpg", ready("album"), "album")
                if is_shared and m.kind == Media.VIDEO:
                    reel = None
                    for target, k, count, job, of in clip_files(m, frames[m.id], hdr):
                        is_reel = target == platforms.REEL
                        folder, called, key = (reels, feed_names, "reel_file") if is_reel else (stories, alone, "story_file")
                        # Most clips are short enough to be the same file for both. Only one that was made just now: an edited one isn't in the log.
                        again = reel and reel[0] == job and next((c["path"] for c in created if c["path"] == reel[1]), None)
                        of_many = f"{k:0{len(str(count))}}" if count > 1 else ""
                        path = put_shared(folder / f"{called[m.id]}{of_many and f'-{of_many}'}.mov", f"{target}:{m.id}{of_many and f':{k}/{count}'}",
                                          lambda p: files.clone(again, p) if again else share_clip(m, job, p), of=of, media=sources_of(m))
                        reel = reel or (job, path)
                        row[key] = row[key] or path
                    row["note"] = ", ".join(f"check {where} crop" for what, where in ((POST, "reel"), (ALONE, "story"))
                                            if instagram.cuts_a_face(*facts_of(m)["size"], STORY, m.faces, frames[m.id][what][1]))
                elif is_shared:
                    notes = []
                    if PLACE in missing(m):
                        # Drawn now, for the story it's in.
                        drawn(PLACE)
                        sizes[m.id] = drawn("size")
                    for what, folder, called, where in ((POST, feed, feed_names, arrange.FEED), (ALONE, stories, alone, arrange.STORY)):
                        if what not in frames[m.id]:
                            continue
                        of, (size, crop) = crop_recipe(m, what, *frames[m.id][what]), frames[m.id][what]
                        cut = aside[of]["cut"] if of in aside else instagram.cuts_a_face(*drawn("size"), size, m.faces, crop)
                        if cut:
                            notes.append(f"check {where} crop")
                        row[what] = put_shared(folder / f"{called[m.id]}.jpg", f"{where}:{m.id}", ready(what), of=of, cut=cut, media=sources_of(m))
                    row["note"] = ", ".join(notes)
            except Exception as e:
                problems.append({"file": m.filename, "problem": str(e) or type(e).__name__})
                continue
            rows.append(row)
            if is_shared:
                action.details["shared"][str(m.id)] = shared_from(m, frames[m.id], hdr)
        by_id = {r["id"]: r for r in rows}
        for story, name in zip(share.stories, story_names):
            if not story.layout:
                continue
            of = story_recipes[story.photos[0].id]
            try:
                if of not in aside and (gone := [m.filename for m in story.photos if m.id not in sizes]):
                    raise UserError(f"This story wasn't made, because {gone[0]} couldn't be drawn")
                cut = aside[of]["cut"] if of in aside else [m.id for m in story.photos if instagram.cuts_a_face(*sizes[m.id], frames[m.id][PLACE][0], m.faces, frames[m.id][PLACE][1])]
                path = put_shared(stories / f"{name}.jpg", story.key, lambda p: put_together(story, work, p), of=of, cut=cut, media=[i for m in story.photos for i in sources_of(m)])
            except Exception as e:
                problems.append({"file": f"Story {name}", "problem": str(e) or type(e).__name__})
                for m in story.photos:
                    action.details["shared"].pop(str(m.id), None)
                continue
            for m in story.photos:
                if row := by_id.get(m.id):
                    row["story_file"], row["note"] = path, ", ".join(filter(None, [row["note"], "check story crop" if m.id in cut else ""]))
        users = InUse()
        for n, (first, whole) in enumerate(whole_ones):
            progress(len(chosen) + n, total, first.filename)
            entries, why = [], ""
            # A Live Photo moves with its clip or not at all, also when another photo uses one of them.
            shared = len(whole) > 1 and any(users.others(m.path, m.id) for m in whole)
            for m, p in ((m, p) for m in whole for p in [m.path, *m.companions]):
                folder = files.rejects_dir(trip, m.kind)
                folder.mkdir(parents=True, exist_ok=True)
                if p == m.path:
                    entries.append({"media": m.id, "files": []})
                    moves.append(entries[-1])
                # The photo's own sum is known. Those of the files next to it are noted here, so nothing else can go to the Trash in their place.
                if not Path(p).exists() or same(Path(p).parent) == same(folder):
                    # Gone, or still in Rejects from before because it's locked.
                    continue
                # A file that another photo uses too stays, whichever trip that's in and however it gets there.
                if shared or users.others(p, m.id):
                    if names := users.elsewhere(p, trip, m.id):
                        problems.append({"file": Path(p).name, "problem": f"{names} uses this file where it is, so it wasn't moved to Rejects"})
                    continue
                # Written down before it happens, so an interruption at any point can be undone.
                entry, look, sha = entries[-1], look_of(p), files.hash_file(p) if p != m.path else None
                before = list(entry["files"])

                def note(target, p=p, look=look, sha=sha, before=before, entry=entry):
                    entry["files"] = [*before, [p, str(target)]]
                    entry.setdefault("looks", {})[str(target)] = look
                    if sha:
                        entry.setdefault("sums", {})[str(target)] = sha
                    action.add("moves")
                try:
                    files.give_free_name(p, folder, Path(p).name, users.taken, note)
                except OSError as e:
                    # A photo only moves with everything that belongs to it, so nothing of it is left behind later.
                    entry["files"] = before
                    why = files.not_moved(p, e, "it wasn't moved to Rejects" if m is first and p == m.path else "its photo stays where it was")
                    problems.append({"file": Path(p).name, "problem": why})
                    break
            if why:
                for entry in entries:
                    for old, new in entry["files"]:
                        with suppress(OSError):
                            files.give_name(new, old)
                    entry["files"] = [f for f in entry["files"] if not Path(f[0]).exists()]
                action.save()
            for m, entry in zip(whole, entries):
                moved = dict(entry["files"])
                m.path, m.companions, m.state = moved.get(m.path, m.path), [moved.get(c, c) for c in m.companions], Media.ACTIVE if why else Media.REJECTED
                m.save(update_fields=["path", "companions", "state"])
        try:
            write_lists(trip, review, rows, in_google, make, action, work, problems)
        except UserError as e:
            problems.append({"file": "Lists in Review", "problem": str(e)})
    finally:
        ahead.close()
        action.save()
        # Whatever's still aside isn't part of the folders any more.
        edited, lost = clear(trip)
        problems += [{"file": Path(p).name, "problem": f"An app saved a new version while the folders were being made. It was kept as {os.path.relpath(p, base)}"} for p in edited]
        problems += once(lost)
        looks.every_color.cache_clear()
    tidy(trip)
    trip.finished_at, trip.album_verified_at = datetime.now(), None
    trip.save(update_fields=["finished_at", "album_verified_at"])
    choices.touch(trip.id)
    progress(total, total, "")
    return {"album": sum(bool(r["album_file"]) for r in rows), "share": sum(r["share"] for r in rows), "rejected": sum(not m.still_id for m in rejected),
            "check_crop": sum("crop" in r["note"] and "check" in r["note"] for r in rows), "in_google": in_google,
            "problems": problems, "folder": str(base), "edit_list": str(review / "To edit.json")}


def write_lists(trip, review, rows, in_google, make, action, work, problems):
    for p in (review / "To edit.json", review / "Picks.csv"):
        if not p.exists():
            continue
        # Undoing already removed the app's own, unless it was locked or the disk was full. Any other was edited, so it stays under a new name.
        old = next((c for c in action.details["created"] if c["path"] == str(p)), None)
        try:
            if not old or not remove_made(p, old, work):
                files.give_name(p, files.free_path(review, p.name))
        except OSError as e:
            if p.name not in [q["file"] for q in problems]:
                problems.append({"file": p.name, "problem": files.not_moved(p, e, "it stays as it is, from an earlier finish")})
            continue
        if old:
            action.details["created"].remove(old)
            action.save()
    make(review / "To edit.json", lambda p: p.write_text(json.dumps({"trip": trip.name, "photos": [r for r in rows if r["share"]],
                                                                     "already_in_google_photos": in_google}, indent=2, ensure_ascii=False)))

    def picks(p):
        with open(p, "w", newline="") as f:
            out = csv.DictWriter(f, rows[0].keys()) if rows else None
            if out:
                out.writeheader()
                out.writerows(rows)
    make(review / "Picks.csv", picks)


def look_of(path):
    """What stays the same when a file moves, and changes when it's written to or replaced."""
    st = os.lstat(path)
    return [st.st_size, st.st_mtime_ns, st.st_ino]


def whereabouts(m, entry, old, new, users):
    """Where a file is that was moved to Rejects, whenever that or moving it back was interrupted. Nothing if it's gone, or if what's there is something else."""
    back = entry.get("back", {}).get(new)
    main, known = m.path in (old, new, back), entry.get("sums", {}).get(new)

    def ours(p):
        if not Path(p).is_file():
            return False
        if entry.get("looks", {}).get(new) == look_of(p):
            return True
        # From before that was noted, or something happened to it.
        wanted = m.sha256 if main else known
        return not wanted or files.hash_file(p) == wanted
    # Another photo of this trip can have the name by now. A trip that reads the file where it is doesn't make it any less this photo's.
    return next((p for p in (new, back, old) if p and (p == new or m.trip_id not in users.others(p, m.id).values()) and ours(p)), None)


def settle(trip):
    """After the app closed while files were moving, so before anything else happens: every photo says where its files really are."""
    action = finishes(trip).filter(undone_at=None).first()
    if action and action.details.get(Action.ADDING):
        # In one piece again, because a version of the app from before there were several would miss the newest files.
        action.save()
    users = InUse() if action else None
    for entry in action.details["moves"] if action else []:
        m = trip.media.filter(id=entry["media"]).exclude(state__in=[Media.TRASHED, Media.AWAY]).first()
        if not m or all(Path(p).exists() for p in [m.path, *m.companions]):
            continue
        now = {}
        for old, new in entry["files"]:
            if at := whereabouts(m, entry, old, new, users):
                now |= {old: at, new: at}
        m.path, m.companions = now.get(m.path, m.path), [now.get(c, c) for c in m.companions]
        m.state = Media.REJECTED if Path(m.path).parent.name == "Rejects" else Media.ACTIVE
        m.save(update_fields=["path", "companions", "state"])
        choices.touch(trip.id, [m.id])


def hide(p, sha, hidden):
    """Move a file out of sight if it's still what the app made. Only what's hidden may be removed, because an editor can save at any moment where people can see it."""
    before = look_of(p)
    if files.hash_file(p) != sha:
        return False
    hidden.parent.mkdir(exist_ok=True)
    files.give_name(p, hidden)
    if before != look_of(hidden):
        # Edited in the moment between the two. It goes straight back, next to one that was saved there since.
        files.give_free_name(hidden, p.parent, p.name)
        return False
    return True


def set_aside(c, aside, work):
    """Hide an unedited file and list it by what it's made from. False if it has to be looked at like any other."""
    if not c.get("of") or c["of"] in aside or not hide(Path(c["path"]), c["sha256"], work / c["of"]):
        return False
    aside[c["of"]] = {**c, "path": str(work / c["of"])}
    return True


def remove_made(p, c, work):
    """Remove a file the app made. False if it's another one by now, which stays."""
    hidden = work / leaving(c)
    if not hide(p, c["sha256"], hidden):
        return False
    hidden.unlink()
    return True


def undo_last(trip, aside=None, work=None):
    """Put rejects back and remove files the app made, keeping any that were edited since, and any whose original isn't there and good now.

    With `aside`, those go in the hidden folder `work` instead and are listed there by what they're made from, so finishing again can put them back. Then it
    only says what couldn't be moved.
    """
    ready_to_move(trip)
    if aside is None:
        # The app's own copies that can be made again count like ones that are gone already.
        again = away.made_again(trip)
        away.all_here(trip.away.exclude(id__in=[*again, *away.beside(trip)]))
        trip.away.filter(id__in=again).delete()
    kept, lost = clear(trip)
    stuck = []

    def cannot(p, e):
        return {"file": p.name, "problem": files.not_moved(p, e, f"it stays in {p.parent.name} as it is")}
    action = trip.actions.filter(kind="finish", undone_at=None).order_by("-id").first()
    if not action:
        if aside is not None and (last := finishes(trip).first()) and last.details.get("stayed"):
            # They stayed when that finish was undone. Now they're the app's like any other.
            last.details["making"] = work.name
            last.save()
            for c in last.details["stayed"]:
                try:
                    if Path(c["path"]).exists():
                        set_aside(c, aside, work)
                except OSError as e:
                    stuck.append(cannot(Path(c["path"]), e))
        tell.say(trip, lost)
        return {"stuck": stuck} if stuck else None
    problems, album, moves, users = [], files.photo_dir(trip) / "Album", None, InUse()
    work = work or workshop(trip)
    action.details["making"] = work.name
    action.save()
    for entry in action.details["moves"]:
        m = Media.objects.filter(id=entry["media"]).exclude(state__in=[Media.TRASHED, Media.AWAY]).first()
        if not m:
            continue
        back = {}
        for old, new in entry["files"]:
            at, target, home = whereabouts(m, entry, old, new, users), old, Path(old)

            def taken(path, old=old, m=m):
                # Its old name is kept for it, unless a newer photo has that by now.
                return os.path.lexists(path) or bool(users.others(path, m.id)) if str(path) == old else users.taken(path)
            if at is None and taken(home):
                target = str(files.free_path(home.parent, home.name, taken))
            if at is None:
                if os.path.lexists(new):
                    problems.append({"file": Path(new).name, "problem": "Another file has its place in Rejects, so that one stays there. The photo that was in it isn't here anymore"})
            elif names := at == new and users.who(new, trip, m.id):
                problems.append({"file": Path(new).name, "problem": f"{names} uses this file where it is, so it stays in Rejects"})
                target = new
            elif at == new:
                home.parent.mkdir(parents=True, exist_ok=True)

                def note(path, old=old, new=new, entry=entry):
                    if str(path) != old:
                        # Written down before it happens, like every move.
                        entry.setdefault("back", {})[new] = str(path)
                        action.save()
                try:
                    target = str(files.give_free_name(new, home.parent, home.name, taken, note))
                except OSError as e:
                    entry.get("back", {}).pop(new, None)
                    stuck.append({"file": Path(new).name, "problem": files.not_moved(new, e, "it stays in Rejects")})
                    target = new
            else:
                # An interrupted undo already moved it.
                target = at
            # Either can be in the database, depending on when an interruption came.
            back |= {old: target, new: target}
        m.path, m.companions, m.state = back.get(m.path, m.path), [back.get(c, c) for c in m.companions], Media.ACTIVE
        m.save(update_fields=["path", "companions", "state"])
    originals, stay = Originals(trip), []

    def last_one(p, c):
        """Whether a copy stays because its original isn't there. If its photo isn't chosen anymore it's only hidden here, and `clear` gives it its place."""
        if not (why := originals.missing(c, action.details)):
            return False
        if not originals.in_place(c, action.details):
            return hide(p, c["sha256"], work / leaving(c))
        lost.extend(originals.said(c, action.details, why))
        stay.append({**c, "path": str(p)})
        return True

    def leave(p, c, e):
        """It stays, and it's still the app's."""
        stuck.append(cannot(p, e))
        stay.append({**c, "path": str(p)})
    for c in action.details["created"]:
        p = Path(c["path"])
        if p.exists() and (names := users.who(p, trip)):
            problems.append({"file": p.name, "problem": f"{names} uses this file where it is, so it wasn't removed"})
            continue
        try:
            if p.exists() and aside is not None and set_aside(c, aside, work):
                continue
            if p.exists():
                # One that's the same as a file that was set aside just now isn't the last.
                if not ((aside is None or c.get("of") not in aside) and last_one(p, c)) and not remove_made(p, c, work):
                    kept.append(str(p))
                continue
        except OSError as e:
            leave(p, c, e)
            continue
        if p.is_relative_to(album):
            # Put in another section by hand. Unless it was edited too, it's still the app's.
            if moves is None:
                moves = [q for folder in [album, *section_folders(trip)] for q in listed(folder)]
            for moved in (q for q in moves if q.name == p.name and q.exists() and not users.others(q)):
                try:
                    if not last_one(moved, c) and not remove_made(moved, c, work) and c.get("title") is None:
                        kept.append(str(moved))
                except OSError as e:
                    leave(moved, c, e)
    tidy(trip)
    action.undone_at = datetime.now()
    action.save()
    keep_known(trip, stay)
    if aside is None:
        edited, more = clear(trip)
        kept, lost = kept + edited, lost + more
    # Also kept until the owner sees it, because an assistant can ask for this too.
    tell.say(trip, once(lost))
    trip.finished_at = trip.album_verified_at = None
    trip.save(update_fields=["finished_at", "album_verified_at"])
    choices.touch(trip.id)
    if aside is not None:
        # Finishing says the rest itself.
        return {"stuck": stuck}
    problems += stuck
    return {"kept_edited": list(dict.fromkeys(kept)), **({"problems": problems} if problems else {}), **({"last_copies": len(once(lost))} if lost else {})}
