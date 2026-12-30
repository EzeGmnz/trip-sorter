"""Finds who is in the photos, all on this Mac, so they can be filtered by person. It never chooses or rejects a photo.

Uncertain faces are left alone, because a wrong match is worse than a missing one. What the owner corrects stays that way.
Face data is only ever in the database. It's never logged, and only names, counts and ids are sent to the browser.

Good to know:
- Off until the owner asks. It then runs after each import, without the file lock, and goes back in line when any other task is waiting. It only reads
  previews: cutting small faces from the originals instead barely helped (86% of pairs against 84%).
- `Person` is someone who uses the app, and `Lookalike` is someone found in photos. `Media.faces` comes from Apple Vision and only says where faces are.
  `Face.vector` must never be logged or sent to the browser.
- Apple Vision looks for faces in the whole preview and in 9 overlapping parts of it, and YuNet looks as well. A face counts once YuNet sees it in a
  closer, upright look. SFace then describes it together with its mirror image. On Linux there's only YuNet, with stricter limits.
- The limits below are strict on purpose. On 1,101 real photos from one trip, with no corrections to check against yet, it finds 613 faces instead of 459
  and puts about 350 in groups instead of 337: most of the new ones are strangers. A second recognizer (AuraFace, only used to measure) called 1 of 7,819
  pairs within groups different. The 3 most alike pairs of different people sharing a photo, all above `SAME`, were unclear faces, which is what `CAUTION`
  is for. Without it 20 more were grouped, and the second recognizer doubted 6 instead of 2. With `JOIN` at .5 it called 26 pairs different. Averaging
  several cuts of a face made strangers more alike too.
- Small groups have to be more alike (`FEW`), because helmets, caps and sunglasses made strangers one person. In 193 photos of a triathlon that let go of
  10 of 12 mixed groups and none of the 16 right ones.
- Bump `METHOD` when results change. It lets go of groups nobody named or corrected and keeps the rest.
- One person often ends up in a few groups, with sunglasses or from the side. `people_in` says who a group may be as well (`maybe`), and the owner joins
  them. It never does that on its own.
"""
import math
import os
import urllib.request

import cv2
import numpy as np
from django.conf import settings
from django.db import connection, transaction
from PIL import Image

from . import analysis, choices, files, helper
from .auth import UserError
from .models import Face, Job, Look, Media, Trip

ZOO = "https://github.com/opencv/opencv_zoo/raw/48b10fa505aeb51fbd127fc60a5c660040e823b7/models"
# YuNet finds faces (MIT license) and SFace tells them apart (Apache 2.0). Both may be used for anything.
MODELS = {
    "yunet": (f"{ZOO}/face_detection_yunet/face_detection_yunet_2023mar.onnx", "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"),
    "sface": (f"{ZOO}/face_recognition_sface/face_recognition_sface_2021dec.onnx", "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79"),
}
# Changing the models, the search or the limits below starts over with every photo, except for what the owner corrected.
METHOD = "3"
# How sure the closer look must be when Apple Vision found the face too, and when it didn't. Without Vision it also has to be LARGE.
SURE, ALONE, LARGE = .7, .9, 48
# The least size of a face, in the 2048 px view. Smaller ones say too little about who it is.
SMALL = 22
# The whole picture is searched at these sizes, on top of what Vision finds.
SIZES = (1280, 480)
# The closer look is a square this large, and a face fills this much of it.
CLOSE, FILL = 256, .45
# SFace calls .363 the same person. These are stricter, because strangers must not be mixed in.
# SAME is for whole groups on average, and JOIN for the few faces of a person that one looks most like.
SAME, JOIN, APART = .5, .6, .07
# A face that shows this badly has to be more alike by this much. Different people looked most alike among these.
UNCLEAR, CAUTION = .2, .1
# Two groups at least this alike, seen as a whole, are shown to the owner as maybe one person. They're never joined for them.
MAYBE = .6
# A group needs this many photos before it's suggested. Until it has MANY, its faces also have to be this much alike on average.
ENOUGH, MANY, FEW = 3, 6, .62
# How much two boxes overlap to be the same face after looking again.
OVERLAP = .5
# Groups that aren't in the database yet are numbered from here, which is more than any that is.
NEW = 1 << 40
# Photos given to Vision at a time. What it did is lost when something else has to run.
BATCH = 96


def model(name):
    """A model's file, fetched once. One that isn't exactly the expected file is never used."""
    url, sha = MODELS[name]
    out = settings.DATA_DIR / "models" / f"{name}-{sha[:12]}.onnx"
    if not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        part = out.with_name(f".{out.name}-{os.getpid()}.part")
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                part.write_bytes(r.read())
            if files.hash_file(part) != sha:
                raise UserError("The files for finding people didn't download correctly. Try again.")
            os.replace(part, out)
        except OSError:
            raise UserError("The files for finding people couldn't be downloaded. Check this Mac's connection and try again.")
        finally:
            part.unlink(missing_ok=True)
    return str(out)


class Finder:
    """Both models, loaded once for a whole job."""

    def __init__(self):
        self.detector = cv2.FaceDetectorYN.create(model("yunet"), "", (320, 320), SURE, .3, 500)
        self.recognizer = cv2.FaceRecognizerSF.create(model("sface"), "")

    def look(self, photos):
        """Yield each photo with its faces, as [(box as shares of the picture as shown, 128 numbers, quality)], or None if it can't be read."""
        for start in range(0, len(photos), BATCH):
            by_path = {str(analysis.folder(m.id) / "view.jpg"): m for m in photos[start:start + BATCH]}
            for out in helper.stream("faces", lines=by_path):
                try:
                    found = self.faces(out["path"], out["faces"])
                except OSError:
                    found = None
                yield by_path[out["path"]], found

    def faces(self, path, seen):
        """Apple Vision finds small and turned faces, and this detector finds others. Each one gets a closer look before it counts."""
        with Image.open(path) as im:
            picture = np.asarray(im.convert("RGB"))[:, :, ::-1].copy()
        h, w = picture.shape[:2]
        spots = [((f[0] * w, f[1] * h, f[2] * w, f[3] * h), -math.degrees(f[4]), f[5]) for f in seen]
        spots += [(box, 0, None) for box in self.search(picture)]
        kept = []
        # The one that shows best stands for every time the same face was found.
        for spot, turn, quality in sorted(spots, key=lambda s: -1 if s[2] is None else s[2], reverse=True):
            if any(overlap(spot, k[0]) >= .3 for k in kept):
                continue
            close = self.closer(picture, spot, turn)
            sure, least = (ALONE, LARGE) if quality is None else (SURE, SMALL)
            if close and close[1][14] >= sure and min(close[0][2:]) >= least * max(w, h) / 2048 and all(overlap(close[0], k[0]) < .3 for k in kept):
                kept.append((*close, quality))
        return [([box[0] / w, box[1] / h, box[2] / w, box[3] / h], self.describe(cut_out(picture, cut), face), quality or 0) for box, face, cut, quality in kept]

    def describe(self, square, face):
        """What a face looks like. It and its mirror image are the same person, and together they say it more reliably."""
        straight = self.recognizer.alignCrop(square, face)
        vector = sum(self.recognizer.feature(c).flatten() for c in (straight, straight[:, ::-1].copy()))
        return vector / np.linalg.norm(vector)

    def search(self, picture):
        """Where faces of every size may be. The detector misses close ones in a large picture and small ones in a small picture."""
        kept = []
        for longest in SIZES:
            scale = min(1, longest / max(picture.shape[:2]))
            small = cv2.resize(picture, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else picture
            kept += [f[:4] / scale for f in self.detect(small)]
        return kept

    def detect(self, picture):
        self.detector.setInputSize((picture.shape[1], picture.shape[0]))
        _, found = self.detector.detect(picture)
        return found if found is not None else []

    def closer(self, picture, box, turn):
        """Look at one face again, larger and upright. Returns (box, face in the square, how the square was cut), or None if there isn't one."""
        best = None
        # Vision's turn is rough, so upright is tried as well, and then the turn the eyes show.
        for angle in dict.fromkeys((turn if abs(turn) > 15 else 0, 0)):
            best = max(best, self.once(picture, box, angle), key=sureness)
        if best:
            off = math.degrees(math.atan2(best[1][7] - best[1][5], best[1][6] - best[1][4]))
            if abs(off) > 10:
                best = max(best, self.once(picture, box, best[3] + off), key=sureness)
        return best and best[:3]

    def once(self, picture, box, angle):
        cut = square(box, angle)
        faces = self.detect(cut_out(picture, cut))
        # Only the one in the middle. A neighbor gets its own look.
        face = min(faces, key=lambda f: math.dist(middle(f), (CLOSE / 2, CLOSE / 2)), default=None)
        if face is None or math.dist(middle(face), (CLOSE / 2, CLOSE / 2)) > CLOSE / 5:
            return None
        x, y = cv2.invertAffineTransform(cut) @ (*middle(face), 1)
        w, h = face[2:4] / math.hypot(*cut[0, :2])
        if round(angle / 90) % 2:
            w, h = h, w
        return [float(v) for v in (x - w / 2, y - h / 2, w, h)], face, cut, angle


def middle(b):
    return float(b[0] + b[2] / 2), float(b[1] + b[3] / 2)


def sureness(found):
    return found[1][14] if found else 0


def square(box, angle):
    """How to cut a turned square around a box, with the face upright in it."""
    scale, (x, y) = CLOSE * FILL / max(box[2], box[3]), middle(box)
    cut = cv2.getRotationMatrix2D((x, y), angle, scale)
    cut[:, 2] += CLOSE / 2 - x, CLOSE / 2 - y
    return cut


def cut_out(picture, cut):
    scale = math.hypot(*cut[0, :2])
    if scale < .5:
        # Shrinking a lot in one step leaves out most pixels.
        near = 2 * scale
        picture, cut = cv2.resize(picture, None, fx=near, fy=near, interpolation=cv2.INTER_AREA), np.hstack([cut[:, :2] / near, cut[:, 2:]])
    return cv2.warpAffine(picture, cut, (CLOSE, CLOSE), flags=cv2.INTER_LINEAR if scale < 1 else cv2.INTER_CUBIC)


def key_of(m):
    """What a photo was like when it was looked at. Turning it or picking another frame means looking again."""
    return f"{METHOD}:{m.orientation}:{m.frame}"


def waiting(trip):
    """Photos to look at. Previews have to be ready, and videos and broken files have none."""
    seen = dict(Look.objects.filter(media__trip=trip).values_list("media_id", "key"))
    photos = trip.media.filter(kind=Media.PHOTO, analyzed=True, error="").exclude(state=Media.TRASHED).defer("fingerprint")
    return [m for m in photos if seen.get(m.id) != key_of(m)]


def later(trip):
    """Look at new photos once nothing else is waiting. Does nothing unless the owner turned it on."""
    trip = Trip.objects.get(id=trip.id)
    if trip.find_faces and waiting(trip) and not trip.jobs.filter(kind=Job.FACES, state__in=[Job.QUEUED, Job.RUNNING]).exists():
        Job.objects.create(trip=trip, kind=Job.FACES)


def find(trip, progress, busy=lambda: False):
    """Look at the photos that are new and suggest who is who. Steps aside as soon as anything else has to run."""
    todo = waiting(trip)
    start_over(trip, todo)
    threads = cv2.getNumThreads()
    # Leaves the Mac to whoever is sorting.
    cv2.setNumThreads(2)
    try:
        for n, (m, found) in enumerate(Finder().look(todo) if todo else []):
            if found is not None:
                keep(m, found)
            progress(n + 1, len(todo), "")
            if busy():
                return None
    finally:
        cv2.setNumThreads(threads)
    progress(len(todo), len(todo), "")
    suggest(trip)
    return {"looked": len(todo)}


def start_over(trip, todo):
    """After METHOD changed, let go of groups nobody named or corrected, because they'd come out better now."""
    if not Look.objects.filter(media__in=todo).exclude(key__startswith=f"{METHOD}:").exists():
        return
    with transaction.atomic():
        found = Face.objects.filter(media__trip=trip)
        seen = {who for never in found.exclude(never=[]).values_list("never", flat=True) for who in never}
        trip.lookalikes.filter(name="").exclude(id__in=seen).exclude(faces__fixed=True).delete()


def overlap(a, b):
    w = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    h = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    both = max(0, w) * max(0, h)
    return both / (a[2] * a[3] + b[2] * b[3] - both)


def keep(m, found):
    """Save a photo's faces. Ones that were there before keep their person and any corrections."""
    with transaction.atomic():
        # It may have been turned meanwhile, or everything may have been deleted.
        now = Media.objects.select_related("trip").defer("fingerprint").get(id=m.id)
        if key_of(now) != key_of(m) or not now.trip.find_faces:
            return
        old = list(m.found.all())
        for shown, vector, quality in found:
            box = analysis.unturn_box(shown, m.orientation)
            same = max(old, key=lambda f: overlap(f.box, box), default=None)
            if same and overlap(same.box, box) < OVERLAP:
                same = None
            face = same or Face(media=m)
            if same:
                old.remove(same)
            face.box, face.vector, face.quality = box, vector.astype(np.float32).tobytes(), quality
            face.save()
        # A correction is worth more than one look that missed the face.
        Face.objects.filter(id__in=[f.id for f in old if not f.fixed]).delete()
        Look.objects.update_or_create(media=m, defaults={"key": key_of(m)})


def vectors(faces):
    return np.stack([np.frombuffer(f.vector, np.float32) for f in faces]) if faces else np.zeros((0, 128), np.float32)


def suggest(trip):
    """Give faces that belong to nobody yet to a person they clearly look like, or to a new group. Nobody's faces are taken away."""
    faces, saved = Face.objects.filter(media__trip=trip).exclude(media__state=Media.TRASHED).order_by("id"), False
    while not saved:
        # Worked out before the transaction, because every vote waits for that and thousands of faces take seconds.
        known = list(faces.all())
        before = [(f.id, f.who_id, f.ignored, f.never) for f in known]
        passed = match(known)
        with transaction.atomic():
            if not Trip.objects.filter(id=trip.id, find_faces=True).exists():
                return
            # If the owner corrected something meanwhile, that comes first.
            saved = before == list(faces.values_list("id", "who", "ignored", "never"))
            if saved:
                joined = [f for f, (_, who, _, _) in zip(known, before) if f.who_id != who]
                made = {who: trip.lookalikes.create().id for who in sorted({f.who_id for f in joined if f.who_id >= NEW})}
                for f in joined:
                    f.who_id = made.get(f.who_id, f.who_id)
                Face.objects.bulk_update(joined, ["who"])
                Face.objects.bulk_update(passed, ["ignored"])
                if joined:
                    choices.touch(trip.id, {f.media_id for f in joined})


def match(faces):
    """Say who each loose face is, where that's clear. New groups are numbered from NEW. Returns the ones of someone the owner didn't want to find."""
    looks, strangers = vectors(faces), [i for i, f in enumerate(faces) if f.ignored]
    passed = join(faces, looks, strangers)
    loose, new = [i for i, f in enumerate(faces) if not f.who_id and not f.ignored], NEW
    for members in cluster(looks[loose], [faces[i].media_id for i in loose], caution([faces[i] for i in loose])):
        group = [faces[loose[k]] for k in members]
        if len({f.media_id for f in group}) >= ENOUGH and (len(group) >= MANY or together(looks[[loose[k] for k in members]]) >= FEW):
            for f in group:
                f.who_id = new
            new += 1
    # Some of what's left may clearly look like one of the new groups.
    return passed + join(faces, looks, strangers)


def together(looks):
    """How alike some faces are on average, each with each."""
    n = len(looks)
    return float((np.sum(looks.sum(0) ** 2) - n) / (n * (n - 1)))


def caution(faces):
    """How much more alike each face has to be, because it shows too little."""
    return np.array([CAUTION if f.quality < UNCLEAR else 0. for f in faces])


def join(faces, looks, strangers):
    """Give loose faces to who they clearly look like, the surest first. Returns those of someone the owner didn't want to find."""
    groups, sure, passed, wary = {}, [], [], caution(faces)
    for i, f in enumerate(faces):
        if f.who_id:
            groups.setdefault(f.who_id, []).append(i)
    for i, f in enumerate(faces):
        if f.who_id or f.ignored:
            continue
        near = sorted(((closest(looks[g] @ looks[i]), who) for who, g in groups.items()), reverse=True)
        if strangers and closest(looks[strangers] @ looks[i]) >= max(SAME, near[0][0] if near else 0):
            # Someone the owner already didn't want to find.
            f.ignored = True
            passed.append(f)
        elif near and near[0][0] >= JOIN + wary[i] and (len(near) == 1 or near[0][0] - near[1][0] >= APART) and near[0][1] not in f.never:
            sure.append((*near[0], i))
    # Two faces in one photo are never the same person.
    taken = {(f.media_id, f.who_id) for f in faces if f.who_id}
    for _, who, i in sorted(sure, reverse=True):
        if (faces[i].media_id, who) not in taken:
            faces[i].who_id = who
            taken.add((faces[i].media_id, who))
    return passed


def closest(alike):
    """How alike a face is to the few it looks most like, so a person can have a side view and a front view. At most half of a small group."""
    return float(np.sort(alike)[-min(3, (len(alike) + 1) // 2):].mean())


def cluster(looks, photos, wary):
    """Join the two most alike groups until none are alike enough on average. Two faces in one photo are never the same person."""
    n = len(looks)
    if n < 2:
        return [[i] for i in range(n)]
    total, size, members = looks @ looks.T - np.maximum(wary[:, None], wary), np.ones(n), {i: [i] for i in range(n)}
    photos = np.array(photos)
    apart = photos[:, None] == photos[None, :]
    alike = np.where(apart, -1., total)
    # The most alike in each row, and where that is. Looking through all of it for each pair takes minutes with some thousand faces.
    most, where = alike.max(1), alike.argmax(1)
    while True:
        a = int(most.argmax())
        b = int(where[a])
        if most[a] < SAME:
            return list(members.values())
        members[a] += members.pop(b)
        total[a] += total[b]
        total[:, a] += total[:, b]
        size[a] += size[b]
        apart[a] |= apart[b]
        apart[:, a] |= apart[:, b]
        left = list(members)
        alike[b] = alike[:, b] = -1
        alike[a] = -1
        alike[a, left] = np.where(apart[a, left], -1, total[a, left] / (size[a] * size[left]))
        alike[a, a] = -1
        alike[:, a] = alike[a]
        again = (where == a) | (where == b)
        again[[a, b]] = True
        closer = (alike[a] > most) | (alike[a] == most) & (where > a)
        most[closer], where[closer] = alike[a][closer], a
        most[again], where[again] = alike[again].max(1), alike[again].argmax(1)


# What the owner sees and corrects

def people_in(trip):
    """Who was found: {id, name, photos, faces to show, who it may be}. A name is empty while it's only a suggestion."""
    out, looks = {}, {}
    for who, name, face, media, vector in Face.objects.filter(media__trip=trip).exclude(who=None).exclude(media__state=Media.TRASHED).order_by("media__taken_at", "id").values_list("who", "who__name", "id", "media", "vector"):
        p = out.setdefault(who, {"id": who, "name": name, "media": set(), "faces": []})
        p["media"].add(media)
        p["faces"].append(face)
        looks[who] = looks.get(who, 0) + np.frombuffer(vector, np.float32)
    maybe = {who: maybe_same(p, out, looks) for who, p in out.items()}
    rows = [{**p, "maybe": maybe[p["id"]], "media": len(p["media"]), "faces": p["faces"] if len(p["faces"]) <= 4 else [p["faces"][len(p["faces"]) * k // 4] for k in range(4)]} for p in out.values()]
    return sorted(rows, key=lambda p: (not p["name"], p["name"].lower(), -p["media"], p["id"]))


def maybe_same(p, people, looks):
    """Who a suggestion may be as well: someone named or in more photos, never in the same one. Glasses or a hat can split a person in two."""
    if p["name"]:
        return None
    rank = {who: (bool(o["name"]), len(o["media"]), -who) for who, o in people.items()}
    alike = {who: float(looks[who] @ looks[p["id"]] / np.linalg.norm(looks[who]) / np.linalg.norm(looks[p["id"]]))
             for who, o in people.items() if rank[who] > rank[p["id"]] and not o["media"] & p["media"]}
    best = max(alike, key=alike.get, default=None)
    return best if best and alike[best] >= MAYBE else None


def named(trip):
    """{photo: [ids of people in it]}, for the ones that have a name."""
    out = {}
    for media, who in Face.objects.filter(media__trip=trip).exclude(who=None).exclude(who__name="").values_list("media_id", "who").distinct():
        out.setdefault(media, []).append(who)
    return out


def picture(face):
    """A face cut out of its photo. Made when it's asked for and never stored."""
    m = face.media
    x, y, w, h = analysis.turn_box(face.box, m.orientation)
    with Image.open(analysis.folder(m.id) / "view.jpg") as im:
        side = 1.7 * max(w * im.width, h * im.height)
        cx, cy = (x + w / 2) * im.width, (y + h / 2) * im.height
        return im.convert("RGB").crop((round(cx - side / 2), round(cy - side / 2), round(cx + side / 2), round(cy + side / 2))).resize((224, 224), Image.Resampling.LANCZOS)


def correct(trip, action, data):
    """One correction by the owner. Every one is kept through later imports."""
    with transaction.atomic():
        all_faces = Face.objects.filter(media__trip=trip)

        def person(key):
            found = trip.lookalikes.filter(id=int(data[key])).first()
            if not found:
                raise UserError("That person changed meanwhile. Take another look.")
            return found
        faces = all_faces.filter(id__in=[int(i) for i in data.get("faces", [])])
        touched = set(faces.values_list("media_id", flat=True))
        if action == "name":
            who, name = person("who"), str(data["name"]).strip()[:60]
            if not name:
                raise UserError("Enter a name")
            same = trip.lookalikes.filter(name__iexact=name).exclude(id=who.id).first()
            touched |= set(who.faces.values_list("media_id", flat=True))
            if same:
                # Two groups with one name are one person.
                who.faces.update(who=same, fixed=True)
                who.delete()
            else:
                who.name = name
                who.save()
        elif action == "merge":
            who, into = person("who"), person("into")
            if who == into:
                raise UserError("Choose two different people")
            touched |= set(who.faces.values_list("media_id", flat=True))
            into.name = into.name or who.name
            into.save()
            who.faces.update(who=into, fixed=True)
            who.delete()
        elif action == "split":
            faces.update(who=trip.lookalikes.create(), fixed=True)
        elif action == "move":
            faces.update(who=person("into"), fixed=True)
        elif action == "remove":
            for f in faces.exclude(who=None):
                f.never, f.who, f.fixed = [*f.never, f.who_id], None, True
                f.save()
        elif action == "ignore":
            who = person("who")
            touched |= set(who.faces.values_list("media_id", flat=True))
            who.faces.update(who=None, ignored=True, fixed=True)
            who.delete()
        else:
            raise UserError("Unknown action")
        trip.lookalikes.filter(faces=None).delete()
        choices.touch(trip.id, touched)


def forget_everything():
    """Delete all face data of every trip and stop looking. Overwritten on disk, not only marked as free."""
    with connection.cursor() as c:
        c.execute("PRAGMA secure_delete=ON")
    with transaction.atomic():
        trips = list(Trip.objects.filter(find_faces=True).values_list("id", flat=True))
        Trip.objects.filter(id__in=trips).update(find_faces=False)
        Job.objects.filter(kind=Job.FACES, state=Job.QUEUED).delete()
        Face.objects.all().delete()
        Look.objects.all().delete()
        for t in Trip.objects.exclude(lookalikes=None).distinct():
            t.lookalikes.all().delete()
            trips.append(t.id)
        for i in set(trips):
            choices.touch(i)
    if not connection.in_atomic_block:
        with connection.cursor() as c:
            c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
