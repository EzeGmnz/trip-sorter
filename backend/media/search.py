"""Finds photos by what's in them, all on this Mac, so "tiles" or "perro en la playa" can be searched for. It never chooses or moves a photo.

SigLIP 2 turns a picture into numbers and words into numbers of the same kind. The closer they are, the better they match. It's never certain,
so the best come first and nobody is told that the rest don't match. It was made for many languages, so Spanish needs no translation.
The numbers are only ever in the database. They're never logged or sent to the browser, which only gets the order. Neither are the words.
"""
import hashlib
import http.client
import os
import struct
import threading
import urllib.error
import urllib.request

import cv2
import numpy as np
from django.conf import settings
from django.db import connection, transaction
from PIL import Image

from . import analysis
from .auth import UserError
from .models import Gist, Job, Media, Trip

# Google's SigLIP 2 (Apache 2.0) in the form that OpenCV opens, with its numbers rounded to a quarter of the size. Hugging Face made it from Google's.
HOME = "https://huggingface.co/onnx-community/siglip2-base-patch16-224-ONNX/resolve/dedd1e35000301332db9d8d769b3c0f9d5af72ad"
FILES = {
    "pictures": ("onnx/vision_model_quantized.onnx", 94553333, "5f2b401c1a4fc095702a5d45348e17ad46c4f87064085365b43c6e8eaa5c0070"),
    "words": ("onnx/text_model_quantized.onnx", 283438275, "3a0603d3a00c05a80a6ded4743c16aaac7b1e62cdcc7e362e7ce418659b96400"),
    "pieces": ("tokenizer.model", 4241003, "61a7b147390c64585d6c3543dd6fc636906c9af3865a5548f27f31aee1d4c8e2"),
}
SIZE = sum(size for _, size, _ in FILES.values())
# Changing the model or how pictures are shown to it starts over with every photo.
METHOD = "1"
THREADS = 2
# The side of the square it sees, how many pieces of words it reads, and how many numbers it gives.
SIDE, LONGEST, NUMBERS = 224, 64, 768
END, NOTHING = 1, 0
# Seconds after the last search until the words model leaves the memory. It takes about 300 MB.
KEEP = 300
CHUNK = 1 << 20
LOST = (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError)


# The model's files

def place(name):
    path, _, sha = FILES[name]
    return settings.DATA_DIR / "models" / f"search-{name}-{sha[:12]}{os.path.splitext(path)[1]}"


def fetch(progress, busy):
    """Get what's missing, going on where it was. False when something else has to run first. A file that isn't exactly the expected one is never used."""
    before = 0
    for name, (path, size, sha) in FILES.items():
        out = place(name)
        if not out.exists():
            out.parent.mkdir(parents=True, exist_ok=True)
            part = out.with_name(f".{out.name}.part")
            have = part.stat().st_size if part.exists() else 0
            try:
                if have < size:
                    with urllib.request.urlopen(urllib.request.Request(f"{HOME}/{path}", headers={"Range": f"bytes={have}-"}), timeout=60) as r, open(part, "ab" if have and r.status == 206 else "wb") as f:
                        while chunk := r.read(CHUNK):
                            f.write(chunk)
                            progress((before + f.tell()) >> 20, SIZE >> 20, "download")
                            if busy():
                                return False
            except LOST:
                raise UserError("The files for search couldn't be downloaded. Check this Mac's connection and try again.")
            with open(part, "rb") as f:
                right = hashlib.file_digest(f, "sha256").hexdigest() == sha
            if not right:
                part.unlink()
                raise UserError("The files for search didn't download correctly. Try again.")
            os.replace(part, out)
        before += size
    return True


# Pictures

class Eye:
    """Looks at pictures, loaded once for a whole job."""

    def __init__(self):
        self.net = cv2.dnn.readNetFromONNX(str(place("pictures")))

    def look(self, im):
        x = np.asarray(im.resize((SIDE, SIDE), Image.Resampling.BILINEAR), np.float32) / 127.5 - 1
        self.net.setInput(x.transpose(2, 0, 1)[None])
        v = self.net.forward("pooler_output")[0]
        return v / np.linalg.norm(v)

    def see(self, m):
        """What a photo shows, or each frame of a video."""
        home = analysis.folder(m.id)
        paths = [home / "view.jpg"] if m.kind == Media.PHOTO else sorted(home.glob("frame[0-5].jpg"))
        out = []
        for p in paths:
            with Image.open(p) as im:
                im.draft("RGB", (2 * SIDE, 2 * SIDE))
                out.append(self.look(im.convert("RGB")))
        return np.stack(out) if out else None


def key_of(orientation, frame):
    return f"{METHOD}:{orientation}:{frame}"


def usable(trip):
    return trip.media.filter(still=None, analyzed=True, error="").exclude(state=Media.TRASHED)


def waiting(trip):
    """Photos to look at, because they're new or were turned."""
    rows = usable(trip).order_by("id").values_list("id", "orientation", "frame", "gist__key")
    return [i for i, orientation, frame, key in rows if key != key_of(orientation, frame)]


def later(trip):
    """Look at new photos once nothing else is waiting. Does nothing unless the owner turned it on."""
    trip = Trip.objects.get(id=trip.id)
    if trip.find_things and waiting(trip) and not trip.jobs.filter(kind=Job.THINGS, state__in=[Job.QUEUED, Job.RUNNING]).exists():
        Job.objects.create(trip=trip, kind=Job.THINGS)


def learn(trip, progress, busy=lambda: False):
    """Look at the photos that are new. Steps aside as soon as anything else has to run."""
    if not fetch(progress, busy):
        return None
    todo, eye = waiting(trip), Eye()
    threads = cv2.getNumThreads()
    # Leaves the Mac to whoever is sorting.
    cv2.setNumThreads(THREADS)
    try:
        for n, i in enumerate(todo):
            m = Media.objects.defer("fingerprint").filter(id=i).first()
            try:
                seen = m and eye.see(m)
            except OSError:
                seen = None
            if seen is not None and not keep(m, seen):
                # Turned off meanwhile.
                return {"looked": n}
            progress(n + 1, len(todo), "")
            if busy():
                return None
    finally:
        cv2.setNumThreads(threads)
    progress(len(todo), len(todo), "")
    return {"looked": len(todo)}


def keep(m, seen):
    with transaction.atomic():
        if not Trip.objects.filter(id=m.trip_id, find_things=True).exists():
            return False
        # Turned while it was looked at, so it's still waiting. Its key says how it was.
        if Media.objects.filter(id=m.id).exists():
            Gist.objects.update_or_create(media_id=m.id, defaults={"key": key_of(m.orientation, m.frame), "vectors": seen.astype(np.float16).tobytes()})
        return True


# Words

def fields(data):
    """The fields of a protocol buffer, as (number, value)."""
    def number(at):
        n = shift = 0
        while True:
            byte = data[at]
            at += 1
            n |= (byte & 127) << shift
            shift += 7
            if byte < 128:
                return n, at
    at = 0
    while at < len(data):
        key, at = number(at)
        kind = key & 7
        if kind == 0:
            value, at = number(at)
        else:
            size, at = number(at) if kind == 2 else ({1: 8, 5: 4}[kind], at)
            value, at = data[at:at + size], at + size
        yield key >> 3, value


class Reader:
    """Turns words into numbers. Only one search at a time uses it."""
    WHOLE = (1, 4)

    def __init__(self):
        self.net = cv2.dnn.readNetFromONNX(str(place("words")))
        self.pieces = {}
        for n, value in enumerate(v for field, v in fields(place("pieces").read_bytes()) if field == 1):
            piece = dict(fields(value))
            # Its number, how early it's joined, and what kind of piece it is.
            self.pieces.setdefault(piece[1].decode(), (n, struct.unpack("<f", piece.get(2, bytes(4)))[0], piece.get(3, 1)))

    def split(self, text):
        """The numbers of the pieces a text is made of. Joins the two that go together best until none do, as SentencePiece does."""
        parts = list(text.replace(" ", "▁"))
        while True:
            pairs = [(self.pieces[a + b], -i) for i, (a, b) in enumerate(zip(parts, parts[1:])) if a + b in self.pieces]
            best = max(((score, at) for (_, score, kind), at in pairs if kind in self.WHOLE), default=None)
            if not best:
                break
            at = -best[1]
            parts[at:at + 2] = [parts[at] + parts[at + 1]]
        return [i for p in parts for i in ([self.pieces[p][0]] if p in self.pieces else [self.pieces[f"<0x{b:02X}>"][0] for b in p.encode()])]

    def read(self, text):
        ids = [*self.split(text.lower())[:LONGEST - 1], END]
        self.net.setInput(np.array([ids + [NOTHING] * (LONGEST - len(ids))], np.int64))
        v = self.net.forward("pooler_output")[0]
        return v / np.linalg.norm(v)


reading, reader, resting = threading.Lock(), None, None


def rest():
    global reader
    with reading:
        reader = None


def read(text=None):
    """What some words mean. The model stays in memory for a while, because one search often follows another. Without words it only gets ready."""
    global reader, resting
    with reading:
        reader = reader or Reader()
        if resting:
            resting.cancel()
        resting = threading.Timer(KEEP, rest)
        resting.daemon = True
        resting.start()
        return reader.read(text) if text else None


# Searching

def clean(words):
    # Half of an emoji can't be written as bytes.
    return " ".join(words.encode("utf-8", "ignore").decode().split())[:120]


def find(trip, words):
    raise NotImplementedError


def status(trip):
    raise NotImplementedError


def forget_everything():
    raise NotImplementedError
