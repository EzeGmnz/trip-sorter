"""Uploads the Album folder to Google Photos and confirms every file arrived. Each part of the trip also gets its own album.

Google only shows an app what the app itself uploaded, so nothing else in the library is visible here.
"""
import base64
import hashlib
import json
import mimetypes
import os
import secrets
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

from django.conf import settings

from . import files, finish
from .auth import UserError
from .models import Trip, Upload

API = "https://photoslibrary.googleapis.com/v1/"
AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
REVOKE = "https://oauth2.googleapis.com/revoke"
REDIRECT = "http://127.0.0.1:8000/google/callback"
SCOPES = [f"https://www.googleapis.com/auth/photoslibrary.{s}" for s in ("appendonly", "readonly.appcreateddata", "edit.appcreateddata")]
BATCH = 20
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
    store("google-login.json", None)


def start_login():
    app = load("google-app.json")
    if not app:
        raise UserError("Add the file from Google first")
    verifier, state = secrets.token_urlsafe(64), secrets.token_urlsafe(32)
    store("google-pending.json", {"state": state, "verifier": verifier, "until": time.time() + 600})
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    query = {"client_id": app["client_id"], "redirect_uri": REDIRECT, "response_type": "code", "scope": " ".join(SCOPES), "state": state,
             "code_challenge": challenge, "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent"}
    subprocess.run(["open", f"{AUTH}?{urllib.parse.urlencode(query)}"], check=True)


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
    folder = files.photo_dir(trip) / "Album"
    return sorted(p for p in folder.iterdir() if p.is_file() and not p.name.startswith(".") and files.kind_of(p.name)) if folder.exists() else []


def find_album(trip, client):
    if trip.google_album_id:
        try:
            return client.json("GET", f"albums/{urllib.parse.quote(trip.google_album_id, safe='')}")
        except GoogleError as e:
            if e.status not in (400, 404):
                raise
            # Deleted in Google Photos, so start over.
            trip.uploads.all().delete()
    album = client.json("POST", "albums", {"album": {"title": trip.name}})
    trip.google_album_id, trip.google_album_url = album["id"], album.get("productUrl", "")
    trip.save(update_fields=["google_album_id", "google_album_url"])
    return album


def contents(album_id, client):
    """Ids of everything in an album that Google has finished receiving."""
    ids, page = set(), ""
    while True:
        got = client.json("POST", "mediaItems:search", {"albumId": album_id, "pageSize": 100, **({"pageToken": page} if page else {})})
        for item in got.get("mediaItems", []):
            if item.get("mediaMetadata", {}).get("video", {}).get("status") != "FAILED":
                ids.add(item["id"])
        page = got.get("nextPageToken", "")
        if not page:
            return ids


def forget(trip):
    if trip.album_verified_at:
        trip.album_verified_at = None
        trip.save(update_fields=["album_verified_at"])


def upload(trip, progress, client=None):
    client = client or Client()
    if not trip.finished_at:
        raise UserError("Finish the trip first")
    paths = album_files(trip)
    if not paths:
        raise UserError("The Album folder is empty")
    forget(trip)
    find_album(trip, client)
    present, saved = contents(trip.google_album_id, client), {u.name: u for u in trip.uploads.all()}
    hashes, waiting, problems, uploaded, already, size = {}, [], [], 0, 0, 0

    def add():
        """Put uploaded files in the album. Google takes several at once and answers for each."""
        nonlocal uploaded, size
        if not waiting:
            return
        body = {"albumId": trip.google_album_id, "newMediaItems": [{"simpleMediaItem": {"fileName": p.name, "uploadToken": t}} for p, t in waiting]}
        results = client.json("POST", "mediaItems:batchCreate", body).get("newMediaItemResults", [])
        for i, (p, _) in enumerate(waiting):
            r = results[i] if i < len(results) else {}
            if r.get("mediaItem", {}).get("id"):
                Upload.objects.update_or_create(trip=trip, name=p.name, defaults={"sha256": hashes[p.name], "google_id": r["mediaItem"]["id"]})
                uploaded += 1
                size += p.stat().st_size
            else:
                problems.append({"file": p.name, "problem": r.get("status", {}).get("message") or "Google didn't accept this file"})
        waiting.clear()

    stale = {u.google_id for name, u in saved.items() if name not in {p.name for p in paths}}
    for n, p in enumerate(paths):
        progress(n, len(paths), p.name)
        hashes[p.name] = files.hash_file(p)
        old = saved.get(p.name)
        if old and old.sha256 == hashes[p.name] and old.google_id in present:
            already += 1
            continue
        if old and old.sha256 != hashes[p.name]:
            stale.add(old.google_id)
        try:
            waiting.append((p, client.upload(p)))
        except (GoogleError, OSError) as e:
            if getattr(e, "status", None) in (401, 403):
                raise
            problems.append({"file": p.name, "problem": str(e)})
        if len(waiting) >= BATCH:
            add()
    add()
    removed = remove(trip.google_album_id, client, (stale & present) - set(trip.uploads.values_list("google_id", flat=True)))
    trip.uploads.exclude(name__in=[p.name for p in paths]).delete()
    if not problems:
        try:
            verify(trip, client)
        except UserError as e:
            problems.append({"file": "Album", "problem": str(e)})
    # Only once the trip's own album is settled. That's the one that says what's safe, so nothing here can change it.
    problems += part_albums(trip, client)
    progress(len(paths), len(paths), "")
    return {"album_url": trip.google_album_url, "uploaded": uploaded, "already": already, "removed": removed, "count": len(paths), "bytes": size, "problems": problems}


def part_albums(trip, client):
    """Bring the album of every part up to date. The photos are the ones already uploaded, so nothing is sent or stored twice."""
    # Before reading the parts, so a change made meanwhile still counts as one.
    Trip.objects.filter(id=trip.id).update(parts_changed=False)
    named, problems, names, sent = list(trip.parts.exclude(name="")), [], finish.album_names(trip), {}
    for name, google_id in trip.uploads.values_list("name", "google_id"):
        sent[names.get(Path(name).stem)] = google_id
    try:
        present = contents(trip.google_album_id, client) if named else set()
    except GoogleError as e:
        named, problems = [], [{"file": "Albums for the parts", "problem": str(e)}]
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
    """Make one part's album hold exactly these photos, in this order. Without any, there's no album to make."""
    path, there = f"albums/{urllib.parse.quote(part.google_album_id, safe='')}", set()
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
        album = client.json("POST", "albums", {"album": {"title": title}})
        part.google_album_id, part.google_album_url = album["id"], album.get("productUrl", "")
        part.save(update_fields=["google_album_id", "google_album_url"])
        path = f"albums/{urllib.parse.quote(part.google_album_id, safe='')}"
    new = [i for i in dict.fromkeys(wanted) if i not in there]
    for i in range(0, len(new), 50):
        client.json("POST", f"{path}:batchAddMediaItems", {"mediaItemIds": new[i:i + 50]})
    remove(part.google_album_id, client, there - set(wanted))


def remove(album_id, client, ids):
    """Take replaced versions out of the album. They stay in the library, because Google doesn't let apps delete."""
    ids = sorted(ids)
    for i in range(0, len(ids), 50):
        client.json("POST", f"albums/{urllib.parse.quote(album_id, safe='')}:batchRemoveMediaItems", {"mediaItemIds": ids[i:i + 50]})
    return len(ids)


def verify(trip, client=None):
    """Ask Google whether every file now in the Album folder is in the album. Raises UserError if not."""
    client = client or Client()
    paths, saved = album_files(trip), {u.name: u for u in trip.uploads.all()}
    try:
        if not trip.finished_at or not trip.google_album_id or not paths:
            raise UserError("Upload the album to Google Photos first")
        changed = [p.name for p in paths if p.name not in saved or saved[p.name].sha256 != files.hash_file(p)]
        if changed:
            raise UserError(f"{len(changed)} files in Album changed since the upload. Upload the album again.")
        missing = {saved[p.name].google_id for p in paths} - contents(trip.google_album_id, client)
        if missing:
            raise UserError(f"{len(missing)} files are missing from the Google Photos album. Upload the album again.")
    except UserError:
        forget(trip)
        raise
    trip.album_verified_at = datetime.now()
    trip.save(update_fields=["album_verified_at"])
