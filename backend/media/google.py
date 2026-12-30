"""Uploads the Album folder to Google Photos and confirms every file arrived. Each part of the trip also gets its own album.

Google only shows an app what the app itself uploaded, so nothing else in the library is visible here.

Good to know:
- Its Library API can take photos out of an album but not delete them, and can't delete an album, so one from a removed part stays in Google Photos.
- Google only takes a position for new items, and adds existing ones at the end. So a new title goes in between without moving photos, and
  `Filling.arrange` moves only what comes after the first one out of place: a photo that leaves a shared album loses its comments. It counts on Google
  listing an album in its order, which its documentation doesn't promise. Albums that were never divided are never put in order.
- Each named part gets its own album with the items already uploaded for the trip's album, so nothing uploads twice. Only the trip's album counts for
  `album_verified_at`: a problem with a part never unlocks or blocks freeing a camera.
"""
import base64
import hashlib
import json
import mimetypes
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime
from pathlib import Path

from django.conf import settings

from . import away, files, folders, system
from .auth import UserError
from .models import Collection, Part, Trip, Upload

API = "https://photoslibrary.googleapis.com/v1/"
AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
REVOKE = "https://oauth2.googleapis.com/revoke"
REDIRECT = "http://127.0.0.1:8000/google/callback"
SCOPES = [f"https://www.googleapis.com/auth/photoslibrary.{s}" for s in ("appendonly", "readonly.appcreateddata", "edit.appcreateddata")]
BATCH = 20
# The sign-in for choosing photos (sources/picker.py). It's for the same app at Google, but only allows that.
PICKER = "picker-login.json"
# The one for reading a folder in Drive (sources/drive.py).
DRIVE = "drive-login.json"
# The one for tidying that folder (sources/drive_changes.py), which may change files there.
TIDY = "drive-tidy-login.json"
# Every sign-in of that app. Google takes back all of them when it takes back one.
LOGINS = ("google-login.json", PICKER, DRIVE, TIDY)
TRIES = 5


class GoogleError(UserError):
    def __init__(self, message, status=0):
        super().__init__(message)
        self.status = status


# Credentials stay in private files in the data folder

def store(name, value):
    path = settings.DATA_DIR / name
    if value is None:
        path.unlink(missing_ok=True)
        return
    temp = path.with_suffix(".part")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(value, f)
    os.replace(temp, path)


def load(name):
    try:
        return json.loads((settings.DATA_DIR / name).read_text())
    except (OSError, ValueError):
        return None


def others(name):
    """Whether another sign-in than this one is connected, so taking this one back at Google would end that too."""
    return any(load(n) for n in LOGINS if n != name)


def status():
    return {"configured": bool(load("google-app.json")), "connected": bool(load("google-login.json")), "account": ""}


def configure(path):
    """Read the credentials file Google offers for download."""
    try:
        app = json.loads(Path(path).read_text())["installed"]
        app = {"client_id": app["client_id"], "client_secret": app["client_secret"]}
    except (OSError, ValueError, KeyError, TypeError):
        raise UserError("That isn't the right file. Choose the JSON file for a \"Desktop app\" that you downloaded from Google.")
    store("google-app.json", app)
    for name in LOGINS:
        store(name, None)


def start_login():
    app = load("google-app.json")
    if not app:
        raise UserError("Add the file from Google first")
    verifier, state = secrets.token_urlsafe(64), secrets.token_urlsafe(32)
    store("google-pending.json", {"state": state, "verifier": verifier, "until": time.time() + 600})
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    query = {"client_id": app["client_id"], "redirect_uri": REDIRECT, "response_type": "code", "scope": " ".join(SCOPES), "state": state,
             "code_challenge": challenge, "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent"}
    system.open_page(f"{AUTH}?{urllib.parse.urlencode(query)}")


def finish_login(params):
    """Handle Google's redirect. The one-time state proves this app started the sign-in."""
    pending, app = load("google-pending.json"), load("google-app.json")
    if not pending or not app or time.time() > pending["until"] or not secrets.compare_digest(pending["state"].encode(), params.get("state", "").encode()):
        raise UserError("This sign-in has expired. Start again from Trip Sorter.")
    store("google-pending.json", None)
    if params.get("error"):
        raise UserError("Google sign-in was cancelled.")
    got = post_form(TOKEN, {**app, "code": params.get("code", ""), "code_verifier": pending["verifier"], "grant_type": "authorization_code", "redirect_uri": REDIRECT})
    if set(SCOPES) - set(got.get("scope", "").split()):
        raise UserError("Trip Sorter needs all the permissions listed. Sign in again and tick every box.")
    if not got.get("refresh_token"):
        raise UserError("Google didn't finish the sign-in. Try again.")
    store("google-login.json", {"refresh_token": got["refresh_token"]})


def disconnect():
    login = load("google-login.json")
    store("google-login.json", None)
    if login:
        # Google takes back everything it gave this app at once.
        for name in LOGINS:
            store(name, None)
        try:
            post_form(REVOKE, {"token": login["refresh_token"]})
        except GoogleError:
            pass


# Requests

def send(request, timeout=120):
    try:
        with urllib.request.urlopen(request, timeout=timeout) as r:
            return r.headers, r.read()
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        try:
            error = json.loads(body).get("error")
            detail = error.get("message", "") if isinstance(error, dict) else str(error or "")
        except (ValueError, AttributeError):
            detail = ""
        raise GoogleError(f"Google Photos said: {detail or e.reason}", e.code)
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        raise GoogleError(f"Can't reach Google Photos ({getattr(e, 'reason', e)})")


def post_form(url, data):
    _, body = send(urllib.request.Request(url, urllib.parse.urlencode(data).encode()))
    return json.loads(body or b"{}")


class Client:
    def __init__(self):
        self.token, self.until = "", 0

    def bearer(self):
        if time.time() > self.until - 120:
            app, login = load("google-app.json"), load("google-login.json")
            if not app or not login:
                raise GoogleError("Sign in to Google first")
            try:
                got = post_form(TOKEN, {**app, "refresh_token": login["refresh_token"], "grant_type": "refresh_token"})
            except GoogleError as e:
                if e.status in (400, 401):
                    store("google-login.json", None)
                    raise GoogleError("Your Google sign-in has expired. Sign in again.", 401)
                raise
            self.token, self.until = got["access_token"], time.time() + got.get("expires_in", 3600)
        return self.token

    def request(self, method, url, data=None, headers=None, timeout=120):
        """Send with a fresh sign-in, waiting and retrying when Google is busy or the connection drops."""
        for attempt in range(TRIES):
            try:
                body = data() if callable(data) else data
                return send(urllib.request.Request(url, body, {"Authorization": f"Bearer {self.bearer()}", **(headers or {})}, method=method), timeout)
            except GoogleError as e:
                if attempt == TRIES - 1 or not (e.status == 0 or e.status == 429 or e.status >= 500):
                    raise
                time.sleep(30 * (attempt + 1) if e.status == 429 else 2 ** attempt)

    def json(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        return json.loads(self.request(method, API + path, data, {"Content-Type": "application/json"} if data else None)[1] or b"{}")

    def upload(self, path):
        """Send a file's bytes and return Google's token for them."""
        size = path.stat().st_size
        kind = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        headers, _ = self.request("POST", API + "uploads", b"", {
            "X-Goog-Upload-Command": "start", "X-Goog-Upload-Content-Type": kind, "X-Goog-Upload-Protocol": "resumable", "X-Goog-Upload-Raw-Size": str(size)})
        url = headers["X-Goog-Upload-URL"]
        if urllib.parse.urlsplit(url).scheme != "https" or not (urllib.parse.urlsplit(url).hostname or "").endswith(".googleapis.com"):
            raise GoogleError("Google sent an unexpected upload address")
        # Large parts keep it quick while a dropped connection only repeats one of them.
        grain = int(headers.get("X-Goog-Upload-Chunk-Granularity") or 262144)
        part = max(1, (32 << 20) // grain) * grain
        with open(path, "rb") as f:
            start = 0
            while True:
                f.seek(start)
                chunk = f.read(part)
                last = start + len(chunk) >= size
                _, body = self.request("POST", url, chunk, {"X-Goog-Upload-Command": "upload, finalize" if last else "upload",
                                                            "X-Goog-Upload-Offset": str(start), "Content-Type": "application/octet-stream"}, timeout=600)
                if last:
                    return body.decode()
                start += len(chunk)


# The album

def album_files(trip):
    """What to upload, in the order of the album: {name to remember it by: photo}, and [(how many photos come before it, name, title picture)]."""
    album, (photos, cards) = files.photo_dir(trip) / "Album", folders.album_files(trip)
    seen = Counter(p.name for p in photos)
    # Photos go by their own name, so they aren't sent again when the album is divided in another way.
    named = {p.name if seen[p.name] == 1 else os.path.relpath(p, album): p for p in photos}
    return named, [(at, os.path.relpath(p, album), p) for at, p in cards]


def new_album(client, title):
    """Make an album, or take the empty one that was made just before an interruption."""
    taken, page = {*Trip.objects.values_list("google_album_id", flat=True), *Part.objects.values_list("google_album_id", flat=True), *Collection.objects.values_list("google_album_id", flat=True)}, ""
    while True:
        got = client.json("GET", f"albums?pageSize=50{f'&pageToken={urllib.parse.quote(page, safe="")}' if page else ''}")
        for album in got.get("albums", []):
            if album.get("title") == title and album["id"] not in taken and not int(album.get("mediaItemsCount") or 0):
                return album
        page = got.get("nextPageToken", "")
        if not page:
            return client.json("POST", "albums", {"album": {"title": title}})


def find_album(trip, client):
    if trip.google_album_id:
        try:
            return client.json("GET", f"albums/{urllib.parse.quote(trip.google_album_id, safe='')}")
        except GoogleError as e:
            if e.status not in (400, 404):
                raise
            # Deleted in Google Photos, so start over.
            trip.uploads.all().delete()
    album = new_album(client, trip.name)
    trip.google_album_id, trip.google_album_url = album["id"], album.get("productUrl", "")
    trip.save(update_fields=["google_album_id", "google_album_url"])
    return album


class Processing(GoogleError):
    """Everything is there, but Google hasn't made its videos playable yet. Until then it may not be able to give them back."""
    def __init__(self, count):
        super().__init__(f"Everything is uploaded, but Google is still processing {'1 video' if count == 1 else f'{count:,} videos'}, so the album isn't confirmed yet. Check again in a few minutes.")
        self.count = count


def contents(album_id, client, videos=None):
    """{id: file name} of everything in an album that Google received, in the order of the album. `videos` gets how far Google is with each video."""
    found, page = {}, ""
    while True:
        got = client.json("POST", "mediaItems:search", {"albumId": album_id, "pageSize": 100, **({"pageToken": page} if page else {})})
        for item in got.get("mediaItems", []):
            video = item.get("mediaMetadata", {}).get("video")
            if videos is not None and video is not None:
                videos[item["id"]] = video.get("status", "")
            if (video or {}).get("status") != "FAILED":
                found[item["id"]] = item.get("filename", "")
        page = got.get("nextPageToken", "")
        if not page:
            return found


def forget(trip):
    if trip.album_verified_at:
        trip.album_verified_at = None
        trip.save(update_fields=["album_verified_at"])


class Filling:
    """Puts uploaded files in the trip's album, and keeps track of the order it has."""

    def __init__(self, trip, client, ordered):
        self.trip, self.client, self.ordered = trip, client, ordered
        self.path = f"albums/{urllib.parse.quote(trip.google_album_id, safe='')}"
        self.there = contents(trip.google_album_id, client)
        # What comes next goes after `last`.
        self.order, self.last, self.waiting = list(self.there), None, []

    def back(self, ids):
        """Put files that Google has but that left the album in it again, without sending them. One it no longer knows is sent like a new one."""
        for i in range(0, len(ids), 50):
            try:
                self.client.json("POST", f"{self.path}:batchAddMediaItems", {"mediaItemIds": ids[i:i + 50]})
            except GoogleError as e:
                if e.status not in (400, 404):
                    raise
        if ids:
            self.there = contents(self.trip.google_album_id, self.client)
            self.order = list(self.there)

    def create(self):
        """Turn what's waiting into photos in the album. Google takes several at once and answers for each, with an id or a problem."""
        body = {"albumId": self.trip.google_album_id, "newMediaItems": [{"simpleMediaItem": {"fileName": p.name, "uploadToken": t}} for _, p, t in self.waiting]}
        at = len(self.order)
        if self.ordered and self.order and self.last != self.order[-1]:
            at = self.order.index(self.last) + 1 if self.last else 0
            place = {"position": "AFTER_MEDIA_ITEM", "relativeMediaItemId": self.last} if self.last else {"position": "FIRST_IN_ALBUM"}
            try:
                got = self.client.json("POST", "mediaItems:batchCreate", {**body, "albumPosition": place})
            except GoogleError as e:
                if e.status != 400:
                    raise
                # At the end for now. arrange() puts it right.
                at, got = len(self.order), self.client.json("POST", "mediaItems:batchCreate", body)
        else:
            got = self.client.json("POST", "mediaItems:batchCreate", body)
        results, out = got.get("newMediaItemResults", []), []
        for i, (name, p, _) in enumerate(self.waiting):
            r = results[i] if i < len(results) else {}
            out.append((name, p, r.get("mediaItem", {}).get("id", ""), r.get("status", {}).get("message") or "Google didn't accept this file"))
        new = [i for i in dict.fromkeys(i for _, _, i, _ in out) if i and i not in self.order]
        self.order[at:at] = new
        self.last = new[-1] if new else self.last
        self.waiting = []
        return out

    def arrange(self, wanted):
        """Make the album follow this order. Google only adds existing photos at the end, so everything after the first one out of place moves there.

        A photo that moves loses its comments in a shared album, so as few as possible do. They go a few at a time, so an interruption leaves few out.
        """
        fine = 0
        for i in self.order:
            fine += fine < len(wanted) and i == wanted[fine]
        for i in range(fine, len(wanted), 50):
            some = {"mediaItemIds": wanted[i:i + 50]}
            self.client.json("POST", f"{self.path}:batchRemoveMediaItems", some)
            self.client.json("POST", f"{self.path}:batchAddMediaItems", some)

    def uncover(self, cards, photo):
        """A title picture that comes first would also become the album's cover."""
        if self.client.json("GET", self.path).get("coverPhotoMediaItemId") in cards:
            self.client.json("PATCH", f"{self.path}?updateMask=coverPhotoMediaItemId", {"coverPhotoMediaItemId": photo})


def upload(trip, progress, client=None):
    client = client or Client()
    if not trip.finished_at:
        raise UserError("Finish the trip first")
    away.all_here(trip.away.filter(copy__role=away.ALBUM))
    photos, cards = album_files(trip)
    if not photos:
        raise UserError("The Album folder is empty")
    forget(trip)
    find_album(trip, client)
    # Title pictures are counted apart in everything, because they aren't the owner's photos and say nothing about what's safe.
    paths, titles = list(photos.items()), {name for _, name, _ in cards}
    for at, name, p in reversed(cards):
        paths.insert(at, (name, p))
    names, saved, once = {name for name, _ in paths}, {u.name: u for u in trip.uploads.all()}, folders.title_names(trip)
    album = Filling(trip, client, bool(cards))
    # One that was never divided stays in whatever order it has in Google Photos.
    album.ordered |= any(name in once and u.google_id in album.there for name, u in saved.items())
    hashes = {name: files.hash_file(p) for name, p in paths if name in saved and saved[name].google_id not in album.there}
    album.back([saved[name].google_id for name, h in hashes.items() if saved[name].sha256 == h])
    known, problems, refused, uploaded, already, size = {u.sha256: u.google_id for u in saved.values()}, [], [], 0, 0, 0

    def failed(name, problem):
        (refused if name in titles else problems).append({"file": Path(name).name, "problem": problem})

    def add():
        nonlocal uploaded, size
        for name, p, google_id, problem in album.create() if album.waiting else []:
            if google_id:
                Upload.objects.update_or_create(trip=trip, name=name, defaults={"sha256": hashes[name], "google_id": google_id})
                uploaded += name not in titles
                size += p.stat().st_size if name not in titles else 0
            else:
                failed(name, problem)

    for n, (name, p) in enumerate(paths):
        progress(n, len(paths), p.name)
        hashes[name] = hashes.get(name) or files.hash_file(p)
        google_id = known.get(hashes[name])
        if google_id in album.there:
            if album.ordered:
                # What's waiting goes in front of this one.
                add()
            Upload.objects.update_or_create(trip=trip, name=name, defaults={"sha256": hashes[name], "google_id": google_id})
            album.last = google_id
            already += name not in titles
            continue
        try:
            album.waiting.append((name, p, client.upload(p)))
        except (GoogleError, OSError) as e:
            if getattr(e, "status", None) in (401, 403):
                raise
            failed(name, str(e))
        if len(album.waiting) >= BATCH:
            add()
    add()

    now, inside = dict(trip.uploads.filter(name__in=names).values_list("name", "google_id")), set(album.order)
    wanted = [i for i in dict.fromkeys(now.get(name) for name, _ in paths) if i in inside]
    # A version that was replaced just before an interruption, or whose answer got lost, isn't in any list but has the name of a file here.
    listed, called = set(Upload.objects.values_list("google_id", flat=True)), {p.name for _, p in paths}
    ours = {u.google_id for u in saved.values()} | {i for i, name in album.there.items() if name in called and i not in listed}
    old_titles = {u.google_id for name, u in saved.items() if name in once} - set(wanted)
    removed = remove(trip.google_album_id, client, (ours & inside) - set(wanted) - old_titles)
    trip.uploads.exclude(name__in=names | once).delete()
    if album.ordered:
        try:
            album.arrange(wanted)
            # Last, because while there are any the album is known to need its order checked.
            remove(trip.google_album_id, client, old_titles & inside)
            first = next((now[name] for name, _ in photos.items() if now.get(name) in inside), None)
            if titles and first:
                album.uncover({now.get(name) for name in titles}, first)
        except GoogleError as e:
            refused.append({"file": "Order of the album", "problem": str(e)})
    processing = 0
    if not problems:
        try:
            verify(trip, client)
        except Processing as e:
            processing = e.count
        except UserError as e:
            problems.append({"file": "Album", "problem": str(e)})
    # Only once the trip's own album is settled. That's the one that says what's safe, so nothing here can change it.
    problems += refused + part_albums(trip, client, photos)
    if refused:
        Trip.objects.filter(id=trip.id).update(parts_changed=True)
    progress(len(paths), len(paths), "")
    return {"album_url": trip.google_album_url, "uploaded": uploaded, "already": already, "removed": removed, "count": len(photos), "titles": len(cards), "bytes": size, "processing": processing, "problems": problems}


def confirm(trip, progress, client=None):
    """Ask Google about the album again, without sending anything. The rest of what the last upload said still holds."""
    last = trip.jobs.filter(kind="upload", state="done").order_by("-id").first()
    before = {**(last.result if last else {}), "processing": 0, "problems": []}
    try:
        verify(trip, client)
    except Processing as e:
        return {**before, "processing": e.count}
    return before


def part_albums(trip, client, photos):
    """Bring the album of every part and collection up to date. The photos are the ones already uploaded, so nothing is sent or stored twice."""
    # Before reading the parts, so a change made meanwhile still counts as one.
    Trip.objects.filter(id=trip.id).update(parts_changed=False)
    named, problems, sent = [*trip.parts.exclude(name=""), *trip.collections.order_by("id")], [], {}
    names = {files.same(name): i for name, i in folders.album_names(trip).items()}
    uploads = dict(trip.uploads.values_list("name", "google_id"))
    for name, p in photos.items():
        sent[names.get(files.same(p.stem))] = uploads.get(name)
    try:
        present = contents(trip.google_album_id, client) if named else {}
    except GoogleError as e:
        named, problems = [], [{"file": "Albums for the parts and collections", "problem": str(e)}]
    for part in named:
        photos = part.media.order_by("taken_at", "filename", "id").values_list("id", flat=True)
        try:
            fill_album(part, [sent[i] for i in photos if sent.get(i) in present], client, f"{part.name} ({trip.name})")
        except GoogleError as e:
            problems.append({"file": part.name, "problem": str(e)})
    if problems:
        Trip.objects.filter(id=trip.id).update(parts_changed=True)
    return problems


def fill_album(part, wanted, client, title):
    """Make the album of one part or collection hold exactly these photos, in this order. Without any, there's no album to make."""
    path, there = f"albums/{urllib.parse.quote(part.google_album_id, safe='')}", {}
    if part.google_album_id:
        try:
            if client.json("GET", path).get("title") != title:
                client.json("PATCH", f"{path}?updateMask=title", {"title": title})
            there = contents(part.google_album_id, client)
        except GoogleError as e:
            if e.status not in (400, 404):
                raise
            # Deleted in Google Photos, so start over.
            part.google_album_id = ""
    if not part.google_album_id:
        if not wanted:
            return
        album = new_album(client, title)
        part.google_album_id, part.google_album_url = album["id"], album.get("productUrl", "")
        part.save(update_fields=["google_album_id", "google_album_url"])
        path = f"albums/{urllib.parse.quote(part.google_album_id, safe='')}"
    new = [i for i in dict.fromkeys(wanted) if i not in there]
    for i in range(0, len(new), 50):
        client.json("POST", f"{path}:batchAddMediaItems", {"mediaItemIds": new[i:i + 50]})
    remove(part.google_album_id, client, set(there) - set(wanted))


def remove(album_id, client, ids):
    """Take replaced versions out of the album. They stay in the library, because Google doesn't let apps delete."""
    ids = sorted(ids)
    for i in range(0, len(ids), 50):
        client.json("POST", f"albums/{urllib.parse.quote(album_id, safe='')}:batchRemoveMediaItems", {"mediaItemIds": ids[i:i + 50]})
    return len(ids)


def verify(trip, client=None):
    """Ask Google whether every file now in the Album folder is in the album, and ready if it's a video. Raises UserError if not."""
    # Google still has what it had, so that isn't forgotten because of this.
    away.all_here(trip.away.filter(copy__role=away.ALBUM))
    client = client or Client()
    (photos, _), saved = album_files(trip), {u.name: u for u in trip.uploads.all()}
    try:
        if not trip.finished_at or not trip.google_album_id or not photos:
            raise UserError("Upload the album to Google Photos first")
        changed = [name for name, p in photos.items() if name not in saved or saved[name].sha256 != files.hash_file(p)]
        if changed:
            raise UserError(f"{len(changed)} files in Album changed since the upload. Upload the album again.")
        videos = {}
        missing = {saved[name].google_id for name in photos} - contents(trip.google_album_id, client, videos).keys()
        if missing:
            raise UserError(f"{len(missing)} files are missing from the Google Photos album. Upload the album again.")
        # Only what Google calls ready counts, so also not a video that it says nothing about.
        unready = {i for name, p in photos.items() if ((i := saved[name].google_id) in videos or files.kind_of(p.name) == "video") and videos.get(i) != "READY"}
        if unready:
            raise Processing(len(unready))
    except UserError:
        forget(trip)
        raise
    trip.album_verified_at = datetime.now()
    trip.save(update_fields=["album_verified_at"])
