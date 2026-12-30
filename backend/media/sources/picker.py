"""Photos from Google Photos that the owner chooses in Google's own window, which is all Google lets an app read since March 2025.

https://developers.google.com/photos/picker/guides/get-started-picker. The app asks for a session, which has an address to open. Once the owner presses Done there,
the app may list what they chose and download it. Google takes the place out of photos and converts videos, and says neither how large a file is nor what it adds
up to. It doesn't say that a download can go on halfway either, and two halves couldn't be checked, so one that was cut off starts over.

The only thing this ever deletes is its own session, as Google asks. It has no other way to change anything there.

Good to know:
- It shares the project of `google.py` but has a sign-in of its own. Google revokes all of the project's at once, so never revoke one while another is connected.
- A photo from a camera can be here twice. SOURCES.md has what Google says and what only a real account can show.
"""
import hashlib
import http.client
import json
import mimetypes
import re
import time
import urllib.parse
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath

from django.conf import settings
from django.db.models.functions import Coalesce

from .. import files, formats, google, importer, system
from ..auth import UserError
from ..google import load, store
from ..importer import Lost
from ..models import Media, Source
from .cloud import PIECE, Cloud, CloudError, File

# Addresses of files work for 60 minutes. A long video still has to arrive with the one it got.
FRESH = 40 * 60
OVER = "Google keeps what you chose only for a while, and that time is over."
THEN = "Choose the photos in Google Photos again. What's already here isn't added twice."
OFF = "The Google Photos Picker API isn't on yet for your project at Google. Turn it on, wait a few minutes and try again"
# What Google converts to, and the endings that go with it.
CONVERTED = {"mp4": (".mp4", ".m4v"), "jpeg": (".jpg", ".jpeg", ".jpe", ".jfif")}


class NearRedirects(urllib.request.HTTPRedirectHandler):
    """The sign-in goes along with a redirect, so it only follows one to where Google keeps files."""
    def redirect_request(self, request, fp, code, msg, headers, url):
        return super().redirect_request(request, fp, code, msg, headers, url) if GooglePhotos.keeps.match(url) else None


class Picked(File):
    # The same photo has the same ID each time it's chosen, and there's nothing that tells one version from another.
    @property
    def origin(self):
        return self.id


class GooglePhotos(Cloud):
    id, name, choose = Source.GOOGLE, "Google Photos", "picker"
    # Google sends people who signed in to a desktop app back to this computer, and nowhere else.
    nearby = True
    private = google.PICKER.removesuffix("-login.json")
    authorize, token, revoking = google.AUTH, google.TOKEN, google.REVOKE
    api = "https://photospicker.googleapis.com/v1/"
    # Only this. Google doesn't add permissions to an earlier sign-in for desktop apps, so this one is its own and leaves the one for uploading as it is.
    scopes = ["https://www.googleapis.com/auth/photospicker.mediaitems.readonly"]
    extras = {"access_type": "offline", "prompt": "consent"}
    callback = "http://127.0.0.1:8000/api/sources/google/callback"
    # Where the sign-in may be sent to get a file, and what may be opened in the browser.
    keeps, opens = re.compile(r"https://[\w-]+\.googleusercontent\.com/"), re.compile(r"https://photos\.google\.com/")
    send = staticmethod(urllib.request.build_opener(NearRedirects).open)

    def __init__(self):
        super().__init__()
        self.urls, self.since, self.names = {}, 0, {}

    # Signing in, with the same app at Google as for uploading

    @property
    def app(self):
        return (load("google-app.json") or {}).get("client_id", "")

    def setup(self, key):
        # Another file would end the sign-in for uploading.
        if not self.app and (path := system.choose("google")):
            google.configure(path)

    def trade(self, **form):
        return super().trade(client_secret=(load("google-app.json") or {}).get("client_secret", ""), **form)

    def revoke(self):
        """Google takes back everything it gave this app at once, so while another sign-in is connected this one is only forgotten here."""
        login = load(google.PICKER)
        if login and not google.others(google.PICKER):
            form = urllib.parse.urlencode({"token": login["refresh_token"]}).encode()
            self.persist(lambda: urllib.request.Request(self.revoking, form), lambda r: r.read(), tries=1)

    def disconnect(self):
        for path, _ in self.sessions():
            self.end(path)
        super().disconnect()

    # Asking

    def call(self, path, method="GET", body=None, tries=2):
        data = None if body is None else json.dumps(body).encode()
        return json.loads(self.ask(self.api + path, data, lambda: {"Content-Type": "application/json"} if data else {}, method=method, tries=tries) or b"{}")

    def problem(self, status, answer):
        error = answer.get("error") if isinstance(answer.get("error"), dict) else {}
        if any(d.get("reason") == "SERVICE_DISABLED" for d in error.get("details", []) if isinstance(d, dict)):
            return OFF
        return f"Google Photos said: {error['message']}" if error.get("message") else f"Google Photos didn't hand it over ({status})"

    # What the owner is choosing. Each session has a file here until it's over, so closing the page or the app loses nothing.

    @property
    def home(self):
        return settings.DATA_DIR / "picked"

    def spot_of(self, session):
        return self.home / f"{hashlib.sha256(session.encode()).hexdigest()[:24]}.json"

    def sessions(self):
        """The ones that Google still keeps, as [(file, what's known)]."""
        found = [(p, load(p)) for p in sorted(self.home.glob("*.json"))]
        for p, s in found:
            if not s or time.time() > s["until"]:
                p.unlink(missing_ok=True)
        return [(p, s) for p, s in found if s and time.time() <= s["until"]]

    def end(self, path):
        """Tell Google that a session isn't needed anymore. It's noted as done, for an import of the same choice that's still in line."""
        s = load(path)
        if not s or s.get("done"):
            return
        store(path, {**s, "done": True})
        try:
            self.call(f"sessions/{urllib.parse.quote(s['id'], safe='')}", "DELETE", tries=1)
        except UserError:
            # It ends by itself.
            pass

    def waiting(self, trip):
        """The session of a trip that nothing was imported from yet."""
        used = set(trip.sources.filter(kind=self.id).values_list("location", flat=True))
        return next(((p, s) for p, s in self.sessions() if s["trip"] == trip.id and not s.get("done") and s["id"] not in used), (None, None))

    def look(self, trip):
        """How far the owner is with choosing."""
        path, s = self.waiting(trip)
        if not s:
            return {"over": True}
        try:
            now = self.call(f"sessions/{urllib.parse.quote(s['id'], safe='')}")
        except CloudError as e:
            if str(e) == OFF or e.status not in (403, 404):
                raise
            path.unlink(missing_ok=True)
            return {"over": True}
        polling = now.get("pollingConfig") or {}
        if not now.get("mediaItemsSet") and seconds(polling.get("timeoutIn"), 1) <= 0:
            self.end(path)
            return {"over": True}
        return {"page": s["page"], "session": s["id"], "picked": bool(now.get("mediaItemsSet")), "every": min(max(seconds(polling.get("pollInterval"), 5), 1), 60)}

    def begin(self, trip):
        """A page of Google where the owner can choose. One that's still open is used again, because Google limits how many there are."""
        if not self.about()["account"]["connected"]:
            raise UserError("Connect Google Photos first")
        there = self.look(trip)
        if "over" not in there:
            return there
        made = self.call("sessions", "POST", {})
        if not self.opens.match(made["pickerUri"]):
            raise CloudError("Google sent an unexpected address")
        self.home.mkdir(parents=True, exist_ok=True)
        until = moment(made.get("expireTime"))
        store(self.spot_of(made["id"]), {"id": made["id"], "trip": trip.id, "page": made["pickerUri"], "until": until if until is not None else time.time() + 24 * 3600})
        return {"page": made["pickerUri"], "session": made["id"], "picked": False, "every": min(max(seconds((made.get("pollingConfig") or {}).get("pollInterval"), 5), 1), 60)}

    def kept(self, session):
        """What's known of a session, or nothing once it's over."""
        s = load(self.spot_of(session))
        return s if s and time.time() <= s["until"] else None

    # Importing

    def check(self, location):
        if not self.about()["account"]["connected"]:
            raise UserError("Connect Google Photos first")
        if not self.kept(location):
            raise UserError(f"{OVER} {THEN}")

    def again(self, source):
        s = self.kept(source.location)
        return bool(s) and not s.get("done")

    def seen(self, source):
        # Every choice is a source of its own, and the same photo can be in several.
        return {"source__kind": self.id}

    def chosen(self, session):
        """Everything that was chosen, with addresses that work for an hour."""
        page, out, since = "", [], time.monotonic()
        while True:
            try:
                got = self.call("mediaItems?" + urllib.parse.urlencode({"sessionId": session, "pageSize": 100, **({"pageToken": page} if page else {})}), tries=5)
            except CloudError as e:
                if e.status in (403, 404) and str(e) != OFF:
                    raise Lost(OVER, THEN)
                raise Lost(f"{e}.")
            out += got.get("mediaItems", [])
            page = got.get("nextPageToken", "")
            if not page:
                break
        self.urls, self.since = {i["id"]: (i["mediaFile"]["baseUrl"], i.get("type")) for i in out}, since
        return out

    def files(self, location):
        for i in self.chosen(location):
            # Many cameras use the same names, so each is in a folder of its own.
            file = Picked(i["id"], PurePosixPath(hashlib.sha256(i["id"].encode()).hexdigest()[:16]) / named(i["mediaFile"]), None, moment(i.get("createTime")), "")
            status = ((i["mediaFile"].get("mediaFileMetadata") or {}).get("videoMetadata") or {}).get("processingStatus")
            file.wait = {"PROCESSING": "Google is still getting this video ready. Import again in a few minutes",
                         "FAILED": "Google couldn't process this video, so it can't hand it over. Takeout may still have it"}.get(status, "")
            yield file

    @contextmanager
    def listed(self, source):
        s = self.kept(source.location)
        if not s:
            raise Lost(OVER, THEN)
        if s.get("done"):
            # Another import of the same choice brought everything.
            yield []
            return
        self.session, self.names = source.location, {}
        # What's known by its ID isn't fetched again, as long as the trip still has it. The size is only how the importer recognizes it.
        self.sizes = {origin: size for origin, size, path, state in source.trip.media.filter(source__kind=self.id).values_list("origin", "size", "path", "state")
                      if state in (Media.TRASHED, Media.AWAY) or Path(path).is_file()}
        with super().listed(source) as items:
            yield items

    def item(self, file, companions, folder):
        item = super().item(file, companions, folder)
        item.size, item.left, fetch = self.sizes.get(file.id), file.wait, item.fetch
        if file.mtime is not None:
            # Only for a file that doesn't say it itself. Like everywhere, in the time of this computer.
            item.extra = {"taken_at": datetime.fromtimestamp(file.mtime)}

        @contextmanager
        def fetched():
            with fetch():
                item.size, item.name = file.size, called(item.name, self.spot(file, folder))
                self.names[file.id] = item.name
                yield
        item.fetch = fetched
        return item

    def digest(self, path):
        return files.hash_file(path)

    def receive(self, file, path):
        """Get all of a file, and note how large it is and what it adds up to on the way. `download` compares that with what's on the disk."""
        if time.monotonic() - self.since > FRESH:
            self.chosen(self.session)
        while True:
            url, kind = self.urls.get(file.id, ("", ""))
            if not self.keeps.match(url):
                raise CloudError("Google didn't say where to get it" if not url else "Google sent an unexpected address")
            try:
                file.size, file.digest = self.ask(f"{url}={'dv' if kind == 'VIDEO' else 'd'}", use=lambda r: self.take(r, path))
                return
            except Lost as e:
                # Half of it is of no use, and may be what filled the disk.
                path.unlink(missing_ok=True)
                if not isinstance(e.__context__, Cut):
                    raise
                # The connection works, but this file never gets here whole. A few of those in a row still end the import.
                raise CloudError("It was cut off each time, so it wasn't added. Import again to try once more", 500)
            except CloudError as e:
                path.unlink(missing_ok=True)
                # Addresses can end early too. A new one doesn't help if this one was new.
                if e.status not in (403, 404) or time.monotonic() - self.since < 60:
                    raise
                self.chosen(self.session)

    def take(self, answer, path):
        says, sha, size = answer.headers.get("Content-Length"), hashlib.sha256(), 0
        if says is None and answer.headers.get("Transfer-Encoding", "").lower() != "chunked":
            raise CloudError("Google didn't say how large it is, so there's no telling if all of it came")
        try:
            # It's here twice for a moment: as it came, and as the copy in the trip.
            importer.check_space(2 * int(says or 0))
        except UserError as e:
            raise Lost(str(e))
        with open(path, "wb") as out:
            while b := piece(answer):
                sha.update(b)
                size += len(b)
                try:
                    out.write(b)
                    # Told right away, so it isn't taken for trouble with the connection.
                    out.flush()
                except OSError as e:
                    raise Lost(f"It couldn't be saved ({e.strerror}).")
        if says is not None and size != int(says):
            raise Cut
        return size, sha.hexdigest()

    def bring(self, importer):
        last = importer.source.media.order_by("-id").values_list("id", flat=True).first() or 0
        super().bring(importer)
        new = list(importer.source.media.filter(id__gt=last, kind=Media.PHOTO))
        details = {m.id: files.read_exif(m.path) for m in new}
        notes = {"alike": sum(alike(m, self.names.get(m.origin, m.filename), details[m.id]) for m in new), "still": sum(bool(d.get("live_id")) for d in details.values())}
        if any(notes.values()):
            importer.notes["google"] = notes
        if not importer.problems:
            self.end(self.spot_of(importer.source.location))


class Cut(http.client.HTTPException):
    """Less arrived than Google said."""


def piece(answer):
    try:
        return answer.read(PIECE)
    except http.client.IncompleteRead:
        raise Cut


def alike(m, name, details):
    """Whether the trip most likely has this very photo from somewhere else too. Google's copy has other bytes, so nothing proves it, and both stay."""
    taken = details.get("taken_at")
    if not taken:
        return False
    second = taken.replace(microsecond=0)
    others = m.trip.media.exclude(source__kind=Source.GOOGLE).exclude(state=Media.TRASHED).annotate(said=Coalesce("read_at", "taken_at")).filter(kind=Media.PHOTO, camera=details["camera"], said__gte=second, said__lt=second + timedelta(seconds=1))
    return any(files.same(Path(other).stem) == files.same(Path(name).stem) for other in others.values_list("filename", flat=True))


def named(about):
    """What to call a file. Without a known ending its name gets one, because that says if it's a photo while it isn't here yet."""
    name = PurePosixPath(files.safe_name(about.get("filename") or "Photo.").replace("..", "."))
    whole = PurePosixPath(about.get("filename") or "").suffix
    ending = whole if formats.kind_of(f"x{whole}") else mimetypes.guess_extension(about.get("mimeType", "")) or ""
    return (name.stem if formats.kind_of(name.name) else name.name)[:100].rstrip(". ") + ending


def called(name, path):
    """A name whose ending says what it is now that Google converted it."""
    normal = CONVERTED.get(formats.sniff(formats.head(path)))
    return name if not normal or formats.ending(name) in normal else Path(name).stem + normal[0]


def seconds(said, otherwise):
    """How long "3.5s" is."""
    found = re.fullmatch(r"(\d+(?:\.\d+)?)s", str(said or ""))
    return float(found[1]) if found else otherwise


def moment(said):
    """When "2026-05-01T09:00:00.123456789Z" is, or nothing when it isn't clear."""
    try:
        when = datetime.fromisoformat(said)
        return when.timestamp() if when.tzinfo and when.year > 1800 else None
    except (TypeError, ValueError, OverflowError):
        return None
