"""Finds who is in the photos, all on this Mac, so they can be filtered by person. It never chooses or rejects a photo.

Uncertain faces are left alone, because a wrong match is worse than a missing one. What the owner corrects stays that way.
Face data is only ever in the database. It's never logged, and only names, counts and ids are sent to the browser.
"""
import os
import urllib.request

import cv2
import numpy as np
from django.conf import settings
from django.db import connection, transaction
from PIL import Image

from . import analysis, choices, files
from .auth import UserError
from .models import Face, Job, Look, Media, Trip

ZOO = "https://github.com/opencv/opencv_zoo/raw/48b10fa505aeb51fbd127fc60a5c660040e823b7/models"
# YuNet finds faces (MIT license) and SFace tells them apart (Apache 2.0). Both may be used for anything.
MODELS = {
    "yunet": (f"{ZOO}/face_detection_yunet/face_detection_yunet_2023mar.onnx", "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"),
    "sface": (f"{ZOO}/face_recognition_sface/face_recognition_sface_2021dec.onnx", "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79"),
}
# Changing the models or the limits below starts over with every photo, except for what the owner corrected.
METHOD = "1"
# How sure a face must be, and its least size in the 2048 px view. Smaller ones say too little about who it is.
SURE, SMALL = .85, 48
# The picture is searched at these sizes.
SIZES = (1280, 480)
# SFace calls .363 the same person. These are stricter, because strangers must not be mixed in.
SAME, APART = .5, .07
# A group needs this many photos before it's suggested.
ENOUGH = 3
# How much two boxes overlap to be the same face after looking again.
OVERLAP = .5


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

    def look(self, path):
        """The faces in an upright picture, as [(box as shares of the picture, 128 numbers)]."""
        with Image.open(path) as im:
            picture = np.asarray(im.convert("RGB"))[:, :, ::-1].copy()
        h, w = picture.shape[:2]
        out = []
        for f in self.detect(picture):
            if min(f[2], f[3]) >= SMALL * max(w, h) / 2048:
                vector = self.recognizer.feature(self.recognizer.alignCrop(picture, f)).flatten()
                out.append(([float(f[0] / w), float(f[1] / h), float(f[2] / w), float(f[3] / h)], vector / np.linalg.norm(vector)))
        return out

    def detect(self, picture):
        """Faces of every size. The detector misses close ones in a large picture and small ones in a small picture."""
        kept = []
        for longest in SIZES:
            scale = min(1, longest / max(picture.shape[:2]))
            small = cv2.resize(picture, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else picture
            self.detector.setInputSize((small.shape[1], small.shape[0]))
            _, found = self.detector.detect(small)
            for f in found if found is not None else []:
                f = np.concatenate([f[:14] / scale, f[14:]])
                if all(overlap(f, k) < .3 for k in kept):
                    kept.append(f)
        return kept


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
    finder = Finder() if todo else None
    threads = cv2.getNumThreads()
    # Leaves the Mac to whoever is sorting.
    cv2.setNumThreads(2)
    try:
        for n, m in enumerate(todo):
            if busy():
                return None
            progress(n, len(todo), "")
            try:
                found = finder.look(analysis.folder(m.id) / "view.jpg")
            except OSError:
                continue
            keep(m, found)
    finally:
        cv2.setNumThreads(threads)
    progress(len(todo), len(todo), "")
    suggest(trip)
    return {"looked": len(todo)}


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
        for shown, vector in found:
            box = analysis.unturn_box(shown, m.orientation)
            same = max(old, key=lambda f: overlap(f.box, box), default=None)
            if same and overlap(same.box, box) < OVERLAP:
                same = None
            face = same or Face(media=m)
            if same:
                old.remove(same)
            face.box, face.vector = box, vector.astype(np.float32).tobytes()
            face.save()
        # A correction is worth more than one look that missed the face.
        Face.objects.filter(id__in=[f.id for f in old if not f.fixed]).delete()
        Look.objects.update_or_create(media=m, defaults={"key": key_of(m)})


def vectors(faces):
    return np.stack([np.frombuffer(f.vector, np.float32) for f in faces]) if faces else np.zeros((0, 128), np.float32)


def suggest(trip):
    """Give faces that belong to nobody yet to a person they clearly look like, or to a new group. Nobody's faces are taken away."""
    with transaction.atomic():
        if not Trip.objects.filter(id=trip.id, find_faces=True).exists():
            return
        faces = list(Face.objects.filter(media__trip=trip).exclude(media__state=Media.TRASHED).order_by("id"))
        looks, groups = vectors(faces), {}
        for i, f in enumerate(faces):
            if f.who_id:
                groups.setdefault(f.who_id, []).append(i)
        strangers = [i for i, f in enumerate(faces) if f.ignored]
        loose, joined, passed = [], [], []
        for i, f in enumerate(faces):
            if f.who_id or f.ignored:
                continue
            # The few it looks most like, so a person can have a side view and a front view.
            near = sorted(((float(np.sort(looks[g] @ looks[i])[-3:].mean()), who) for who, g in groups.items()), reverse=True)
            if strangers and np.sort(looks[strangers] @ looks[i])[-3:].mean() >= max(SAME, near[0][0] if near else 0):
                # Someone the owner already didn't want to find.
                f.ignored = True
                passed.append(f)
                continue
            taken = {faces[j].who_id for j in range(len(faces)) if faces[j].media_id == f.media_id}
            clear = near and near[0][0] >= SAME and (len(near) == 1 or near[0][0] - near[1][0] >= APART)
            if clear and near[0][1] not in f.never and near[0][1] not in taken:
                joined.append((f, near[0][1]))
            else:
                loose.append(i)
        for f, who in joined:
            f.who_id = who
        for members in cluster(looks[loose], [faces[i].media_id for i in loose]):
            group = [faces[loose[k]] for k in members]
            if len({f.media_id for f in group}) >= ENOUGH:
                who = trip.lookalikes.create()
                for f in group:
                    f.who_id = who.id
                    joined.append((f, who.id))
        Face.objects.bulk_update([f for f, _ in joined], ["who"])
        Face.objects.bulk_update(passed, ["ignored"])
        if joined:
            choices.touch(trip.id, {f.media_id for f, _ in joined})


def cluster(looks, photos):
    """Join the two most alike groups until none are alike enough on average. Two faces in one photo are never the same person."""
    n = len(looks)
    if n < 2:
        return [[i] for i in range(n)]
    total, size, members = looks @ looks.T, np.ones(n), {i: [i] for i in range(n)}
    photos = np.array(photos)
    apart = photos[:, None] == photos[None, :]
    alike = np.where(apart, -1., total)
    while True:
        a, b = divmod(int(alike.argmax()), n)
        if alike[a, b] < SAME:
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


# What the owner sees and corrects

def people_in(trip):
    """Who was found: {id, name, photos, faces to show}. A name is empty while it's only a suggestion."""
    out = {}
    for who, name, face, media in Face.objects.filter(media__trip=trip).exclude(who=None).exclude(media__state=Media.TRASHED).order_by("media__taken_at", "id").values_list("who", "who__name", "id", "media"):
        p = out.setdefault(who, {"id": who, "name": name, "media": set(), "faces": []})
        p["media"].add(media)
        p["faces"].append(face)
    rows = [{**p, "media": len(p["media"]), "faces": p["faces"] if len(p["faces"]) <= 4 else [p["faces"][len(p["faces"]) * k // 4] for k in range(4)]} for p in out.values()]
    return sorted(rows, key=lambda p: (not p["name"], p["name"].lower(), -p["media"], p["id"]))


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
