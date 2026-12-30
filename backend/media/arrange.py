"""How the owner arranged what's in Share: which photos go together, in which order, and how each is cropped.

It's saved as the owner left it and compared with the choices each time it's used. So a photo that's no longer Share is only left out, and one that
joined goes next to the one taken before it. Without anything saved each photo is a post and a story of its own, in the order they were taken.

Good to know:
- A crop is saved as its middle in shares of the upright photo, how close it is (1 is the largest part that fits) and the rotation it was made in. So it's
  the same spot at any size, in any frame and after a turn. `whole` shows all of the photo with its own color around it.
- The owner's crop of a video goes through `clip_job`. Showing all of it is done by `ffmpeg.py`, with a color that looks the same in HDR (`color.as_hdr`).
- Share is the list to choose from. Without a choice (`picks`) all of it is in both the feed and the stories. With one, what becomes Share later isn't in
  there until the owner picks it, and what's left out keeps its crop and stays in Album.
- Picking another frame of a Live Photo goes back to the automatic crops (`forget`).
- A place can look like a picture (`matches`). `reference.py` keeps and changes that, and `Plan.match` says which photos get it: every one there, also those picked later, without the ones left out.
- Others may see Stories and feed only when it can't tell them a choice they may not know yet (`may_look`).
"""
import json
from dataclasses import dataclass, field
from pathlib import Path

from django.db import transaction

from . import analysis, choices, files, instagram, match, platforms
from .auth import UserError
from .files import same
from .models import Arrangement, Media, Vote

FEED, STORY = "feed", "story"
WHERE = (FEED, STORY)


@dataclass
class Story:
    photos: list
    layout: str = ""
    lines: dict = None
    gap: bool = True

    @property
    def key(self):
        """Names what it shows, whatever the order or the layout."""
        return f"{STORY}:" + "-".join(str(i) for i in sorted(m.id for m in self.photos))

    def frames(self, size):
        """(photo, its place) for each photo in it."""
        return zip(self.photos, instagram.frames(self.layout, size, self.lines, self.gap) if self.layout else [(0, 0, *size)])


@dataclass
class Plan:
    """What Share is made of: posts and stories as lists of photos and videos, and the crops as they were saved."""
    posts: list
    stories: list
    crops: dict = field(default_factory=dict)
    # Where the owner put things in an order. Only there the names of the files have to say it.
    ordered: tuple = ()
    # The picture each place looks like, as it was saved.
    matches: dict = field(default_factory=dict)

    def match(self, m, where):
        """The picture this one is made to look like there, and how strongly, or nothing."""
        found = self.matches.get(where)
        if not found or m.id in found["out"]:
            return None
        # A video only gets the light and the colors, so it's not made again when the rest changes.
        how = {k: v for k, v in found.items() if k != "out"} | ({"glow": 0, "grain": 0} if m.kind == Media.VIDEO else {})
        return how if any(how[k] for k in ("strength", "glow", "grain")) else None

    def matched(self):
        """The same for all of them, and only what makes a difference, to tell whether the folders still match."""
        there = {FEED: [m for post in self.posts for m in post], STORY: [m for s in self.stories for m in s.photos]}
        out = {}
        for where, media in there.items():
            # What a photo gets says all that a video does.
            if found := [(m.kind == Media.VIDEO, how) for m in media if (how := self.match(m, where))]:
                left = self.matches[where]["out"]
                out[where] = [match.VERSION, min(found, key=lambda one: one[0])[1], sorted(m.id for m in media if m.id in left), *([match.CLIPS] if any(clip for clip, _ in found) else [])]
        return out

    def crop(self, m, where):
        """The owner's crop as a part of the photo the way it stands now, or nothing for the automatic one."""
        found = self.crops.get(where, {}).get(str(m.id))
        if not found or found.get("whole") or found["o"] == m.orientation:
            return found and {k: v for k, v in found.items() if k != "o"}
        x, y, _, _ = analysis.turn_box(analysis.unturn_box([found["x"], found["y"], 0, 0], found["o"]), m.orientation)
        return {"x": round(x, 5), "y": round(y, 5), "z": found["z"]}

    def says(self):
        """Everything the owner can arrange, to tell whether the folders still match it."""
        media = [m for post in self.posts for m in post] + [m for s in self.stories for m in s.photos]
        stems = {m.id: Path(m.filename).stem for m in media}
        # The same order can be in the names or not, when it was put back to how it was taken.
        named = [where for where, groups in ((FEED, self.posts), (STORY, [s.photos for s in self.stories])) if groups and numbered(groups, stems, where in self.ordered)[0][0] != stems[groups[0][0].id]]
        ids, matched = {str(m.id) for m in media}, self.matched()
        return json.loads(json.dumps({"posts": [[m.id for m in post] for post in self.posts], "stories": [[[m.id for m in s.photos], s.layout, s.layout and [s.lines or instagram.usual_lines(s.layout), s.gap]] for s in self.stories], "named": named,
                                      "crops": {where: {i: c for i, c in sorted(self.crops.get(where, {}).items()) if i in ids} for where in WHERE},
                                      # Only when there is one, so folders from before this still match.
                                      **({"match": matched} if matched else {})}))


def shared(trip):
    """Everything that's Share and can be opened, in the order it was taken."""
    votes, found = choices.decided(trip), trip.media.filter(still=None, error="").exclude(state=Media.TRASHED)
    # Only loads those, because few of thousands are Share and the page of the trip asks every second or so.
    ids = [i for i in found.values_list("id", flat=True) if votes.get(i) == Vote.SHARE]
    rows = found.select_related("source", "lut", "clip").defer("fingerprint", "clip__fingerprint").in_bulk(ids)
    return [rows[i] for i in ids if i in rows]


def merged(saved, media):
    """Saved groups as [(ids, whatever else is known)], with only these photos and all of them."""
    here, left, out = {m.id: m for m in media}, {m.id for m in media}, []
    if not saved:
        return [([m], None) for m in media]
    for ids, known in saved:
        kept = [i for i in ids if i in left]
        left -= set(kept)
        if kept:
            out.append(([here[i] for i in kept], known))
    for n, m in enumerate(media):
        if m.id in left:
            at = 1 + next(k for k, (group, _) in enumerate(out) if any(x is media[n - 1] for x in group)) if n else 0
            # Behind others that joined there, because those were taken earlier.
            while at < len(out) and out[at][1] is None:
                at += 1
            out.insert(at, ([m], None))
    return out


def picked(saved, where, media):
    """Those of these photos that go in the feed or the stories."""
    ids = saved.picks.get(where) if saved else None
    return media if ids is None else [m for m in media if m.id in set(ids)]


def size(m):
    return analysis.shown_size(m)


def as_posts(photos):
    """A saved post without its videos, and those on their own. The app only saves such a post for photos."""
    return [post for post in ([m for m in photos if m.kind == Media.PHOTO], *([m] for m in photos if m.kind == Media.VIDEO)) if post]


def as_stories(photos, known):
    """A saved story with the photos that are left of it. When that's another number, it gets a layout for those."""
    if len(photos) == 1 or not known:
        return [Story([m]) for m in photos]
    # A video can't be in a layout. It could be saved in one only by something other than the app.
    alone = [m for m in photos if m.kind == Media.VIDEO]
    together = [m for m in photos if m.kind == Media.PHOTO]
    if len(together) == 5:
        alone.insert(0, together.pop())
    if len(together) == len(known["photos"]):
        made = [Story(together, known["layout"], known["lines"], known["gap"])]
    else:
        made = [Story(together, instagram.usual_layout([size(m) for m in together]), None, known["gap"])] if len(together) > 1 else [Story([m]) for m in together]
    return made + [Story([m]) for m in alone]


def plan(trip, media=None):
    """What Share is made of now. `media` is what's in it, when that's known already.

    Each video is a story and a post of its own, because Instagram makes a reel of it. Posts and reels are in one order, so the numbers in their names say when to post each.
    """
    media, saved = shared(trip) if media is None else media, Arrangement.objects.filter(trip=trip).first()
    posts = merged([(ids, True) for ids in saved.posts] if saved else [], picked(saved, FEED, media))
    stories = merged([(s["photos"], s) for s in saved.stories] if saved else [], picked(saved, STORY, media))
    return Plan([post for photos, _ in posts for post in as_posts(photos)], [s for photos, known in stories for s in as_stories(photos, known)], saved.crops if saved else {},
                tuple(where for where, found in ((FEED, saved and saved.posts), (STORY, saved and saved.stories)) if found), saved.matches if saved else {})


def numbered(groups, names, ordered):
    """What the files of posts or stories are called. Once the owner put them in order, sorting them by name gives it. Numbers only go in front when the names alone don't."""
    plain = [names[m.id] for group in groups for m in group]
    if all(len(group) == 1 for group in groups) and (not ordered or plain == sorted(plain, key=same)):
        return [[n] for n in plain]
    wide = max(2, len(str(len(groups))))
    return [[f"{n:0{wide}} {names[group[0].id]}"] if len(group) == 1 else [f"{n:0{wide}}-{k:0{len(str(len(group)))}} {names[m.id]}" for k, m in enumerate(group, 1)] for n, group in enumerate(groups, 1)]


def feed_names(plan, names):
    """{photo: name} in Share/Feed."""
    return {m.id: name for post, called in zip(plan.posts, numbered(plan.posts, names, FEED in plan.ordered)) for m, name in zip(post, called)}


def story_names(plan, names):
    """The name of each story. One with several photos has the name of its first, and how many more there are."""
    if not any(s.layout for s in plan.stories):
        return [name for name, in numbered([s.photos for s in plan.stories], names, STORY in plan.ordered)]
    wide = max(2, len(str(len(plan.stories))))
    return [f"{n:0{wide}} {names[s.photos[0].id]}{f' +{len(s.photos) - 1}' if s.layout else ''}" for n, s in enumerate(plan.stories, 1)]


# Whether the folders still match

def changed(trip):
    """Whether what the owner arranged isn't what the folders were made from."""
    action = trip.finished_at and trip.actions.filter(kind="finish", undone_at=None).order_by("-id").first()
    if not action:
        return False
    if "share" not in action.details:
        # Made before anything could be arranged.
        saved = Arrangement.objects.filter(trip=trip).first()
        return bool(saved and (saved.posts or saved.stories or saved.picks or saved.matches or any(saved.crops.values())))
    return action.details["share"] != plan(trip).says()


# What the page asks and saves

def may_look(person, trip):
    """The owner always. Others once this can't tell them a choice they may not know yet: in a split deck, or when they've chosen for every photo."""
    return person.role == person.OWNER or trip.mode == trip.SPLIT or not choices.left(person, trip)


def as_json(trip):
    found, saved = shared(trip), Arrangement.objects.filter(trip=trip).first()
    now, media = plan(trip, found), {m.id: m for m in found}
    return {
        # Everything there is to choose from, and whether the owner did.
        "shared": list(media),
        "chosen": {where: bool(saved) and where in saved.picks for where in WHERE},
        "posts": [[m.id for m in post] for post in now.posts],
        "stories": [{"photos": [m.id for m in s.photos], "layout": s.layout, "lines": s.lines or (instagram.usual_lines(s.layout) if s.layout else None), "gap": s.gap} for s in now.stories],
        "crops": {where: {i: c for i, m in media.items() if (c := now.crop(m, where))} for where in WHERE},
        "about": {i: {"subject": around_subject(m), "around": instagram.around(m.color)} for i, m in media.items()},
        "revision": saved.revision if saved else 0,
        "sizes": {"feed": instagram.FEED, "story": instagram.STORY, "grid": platforms.GRID, "covered": platforms.COVERED, "seconds": platforms.SECONDS, "most": platforms.MOST_IN_POST,
                  "closest": instagram.CLOSEST, "space": instagram.SPACE, "space_color": instagram.SPACE_COLOR, "least": instagram.LEAST},
        "layouts": [{"key": key, **instagram.usual_lines(key)} for key in instagram.LAYOUTS],
    }


def subject(m):
    faces, focus = analysis.subjects(m)
    return faces or ([focus] if focus else [])


def around_subject(m):
    """One box around every face, or around what stands out. The automatic crop needs no more than that."""
    boxes = subject(m)
    if not boxes:
        return None
    x, y = min(b[0] for b in boxes), min(b[1] for b in boxes)
    return [x, y, max(b[0] + b[2] for b in boxes) - x, max(b[1] + b[3] for b in boxes) - y]


def save(trip, change):
    """Keep what the owner did, as a function that changes the arrangement. The folders only follow when the trip is finished again."""
    with transaction.atomic():
        found, _ = Arrangement.objects.get_or_create(trip=trip)
        change(found)
        found.revision += 1
        found.save()


def crop(trip, media_id, where, sent):
    """The owner's crop of one photo for Feed or Story, or nothing to go back to the automatic one."""
    if where not in WHERE:
        raise UserError("Unknown place")
    if not trip.media.filter(id=media_id, still=None).exists():
        raise UserError("That one isn't in this trip any more")
    made = instagram.read_crop(sent)

    def change(found):
        crops = {w: dict(found.crops.get(w, {})) for w in WHERE}
        crops[where].pop(str(media_id), None)
        if made:
            crops[where][str(media_id)] = made
        found.crops = crops
    save(trip, change)


def forget(m):
    """Back to the automatic crops, because the photo was cropped, or another frame of it was picked, and the owner's were made on what it was before."""
    found = Arrangement.objects.filter(trip=m.trip_id).first()
    if found and any(str(m.id) in crops for crops in found.crops.values()):
        def change(now):
            now.crops = {where: {i: c for i, c in crops.items() if i != str(m.id)} for where, crops in now.crops.items()}
        save(m.trip, change)


def pick(trip, where, seen, ids):
    """What the owner wants in the feed or the stories, of all that's Share. None is everything, also what joins later."""
    if where not in WHERE:
        raise UserError("Unknown place")
    if ids is not None:
        read_ids([[i] for i in ids], set(trip.media.filter(still=None).values_list("id", flat=True)))

    def change(found):
        check(found, seen)
        found.picks = {w: some for w, some in {**found.picks, where: ids}.items() if some is not None}
    save(trip, change)


def check(found, seen):
    if found.revision != seen:
        raise UserError("This was just changed on another device. Take another look and try again.")


def read_ids(groups, known):
    ids = [i for group in groups for i in group]
    if not all(type(i) is int for i in ids) or len(ids) != len(set(ids)) or not all(groups) or not known >= set(ids):
        raise UserError("Those photos aren't in this trip, or are in it twice")


def order(trip, seen, **sent):
    """The `posts` or the `stories` as the owner put them. None goes back to how they were taken, and what isn't sent stays. `seen` is the revision this was made from."""
    posts, stories = sent.get("posts"), sent.get("stories")
    kinds = dict(trip.media.filter(still=None).values_list("id", "kind"))
    read_ids(posts or [], kinds.keys())
    read_ids([s["photos"] for s in stories or []], kinds.keys())
    if any(len(post) > platforms.MOST_IN_POST for post in posts or []):
        raise UserError(f"A post holds up to {platforms.MOST_IN_POST} photos")
    if any(len(post) > 1 and kinds[i] == Media.VIDEO for post in posts or [] for i in post):
        raise UserError("A video is posted on its own, as a reel")
    made = []
    for s in stories or []:
        photos, layout = s["photos"], s["layout"]
        if len(photos) == 1:
            made.append({"photos": photos, "layout": "", "lines": None, "gap": True})
            continue
        if not instagram.is_layout(layout) or sum(instagram.counts(layout)) != len(photos):
            raise UserError("Unknown layout")
        if any(kinds[i] == Media.VIDEO for i in photos):
            raise UserError("Videos can't go in a layout")
        made.append({"photos": photos, "layout": layout, "lines": instagram.read_lines(layout, s["lines"]), "gap": bool(s["gap"])})

    def change(found):
        check(found, seen)
        if "posts" in sent:
            found.posts = posts or []
        if "stories" in sent:
            found.stories = made
    save(trip, change)
