"""A folder in Google Drive. Files come exactly as they are there, with their dates and places, and nothing in Drive is changed by reading it.

https://developers.google.com/workspace/drive/api/guides/about-files and https://developers.google.com/workspace/drive/api/reference/rest/v3, read on 30 December 2026.

Good to know:
- It shares the project of `google.py` and has a sign-in of its own that can only read. Tidying the folder has another one (`drive_changes.py`). Google takes back all of a project's sign-ins at once, so `revoke` only
  asks for it when no other one is connected (`google.LOGINS`).
- A sign-in ends by itself after 7 days when the owner's project is in what Google calls testing. In a project for personal use it doesn't. Google says neither
  before it happens, so an import that's cut off by it says to connect again and goes on from there.
- Google slows down with 403 as well as with 429, and only the reason in the answer tells it from a file that nobody may have.
- A folder can have two files with one name, and names can have a slash in them. So a file's `path` is made up: the ID of its folder and a name that fits.
- `DriveFile` has which file in Drive each photo and each file next to one came from. `note` writes it after every import from what's known by its contents, so
  one that was interrupted is made up for the next time.
- Google works out when a photo was taken only some time after it's uploaded. Until it has, a RAW and its JPEG can't be told to be one shot, and both show.
"""
import hashlib
import json
import re
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime
from pathlib import PurePosixPath

from django.db import transaction

from .. import files, formats, google, pairs, stop, system
from ..auth import UserError
from ..google import load
from ..importer import SYSTEM, Lost
from ..models import DriveFile, Source
from .cloud import Cloud, CloudError, File
from .dropbox import skipped

FOLDER, SHORTCUT = "application/vnd.google-apps.folder", "application/vnd.google-apps.shortcut"
# The places at the top of Drive. The first is a folder like any other, and the others only show what's in them.
TOP, SHARED, DRIVES = "root", "shared", "drives"
PLACES = {TOP: "My Drive", SHARED: "Shared with me", DRIVES: "Shared drives"}
OFF = "The Google Drive API isn't on yet for your project at Google. Turn it on, wait a few minutes and try again"
SLOW = {"userRateLimitExceeded", "rateLimitExceeded", "sharingRateLimitExceeded"}
WHY = {"notFound": "That isn't in Google Drive anymore, or this account can't open it",
       "fileNotDownloadable": "Google Drive can't hand this one over as a file",
       "cannotDownloadFile": "Its owner doesn't let others download it",
       "cannotDownloadAbusiveFile": "Google says this file is harmful, so it wasn't fetched",
       "downloadQuotaExceeded": "Too many people downloaded this file today, so Google Drive holds it back. Try again tomorrow",
       "insufficientFilePermissions": "This account may not change it there",
       "domainPolicy": "The company this account belongs to doesn't let apps read its Drive"}
FIELDS = ("id,name,mimeType,size,sha256Checksum,md5Checksum,modifiedTime,version,parents,trashed,explicitlyTrashed,driveId,resourceKey,ownedByMe,shared,appProperties,shortcutDetails(targetMimeType),"
          "capabilities(canDownload,canListChildren,canTrash,canAddChildren),imageMediaMetadata(time,cameraMake,cameraModel)")
# What the app notes on a folder it makes in Drive, so it's never imported.
OURS = "tripSorter"


class InDrive(File):
    def __init__(self, about, folder, path, left=""):
        super().__init__(about["id"], path, int(about["size"]) if "size" in about else None, moment(about.get("modifiedTime")), about.get("version", ""),
                         about.get("sha256Checksum") or about.get("md5Checksum") or "")
        self.about, self.folder, self.left = about, folder, left


class Drive(Cloud):
    id, name = Source.DRIVE, "Google Drive"
    # Google sends people who signed in to a desktop app back to this computer, and nowhere else.
    nearby = True
    private = google.DRIVE.removesuffix("-login.json")
    authorize, token, revoking = google.AUTH, google.TOKEN, google.REVOKE
    api = "https://www.googleapis.com/drive/v3/"
    scopes = ["https://www.googleapis.com/auth/drive.readonly"]
    extras = {"access_type": "offline", "prompt": "consent"}
    callback = "http://127.0.0.1:8000/api/sources/drive/callback"

    # Signing in, with the same app at Google as for uploading

    @property
    def app(self):
        return (load("google-app.json") or {}).get("client_id", "")

    def setup(self, key):
        # Another file would end the other sign-ins.
        if not self.app and (path := system.choose("google")):
            google.configure(path)

    def trade(self, **form):
        return super().trade(client_secret=(load("google-app.json") or {}).get("client_secret", ""), **form)

    def revoke(self):
        login = load(f"{self.private}-login.json")
        if login and not google.others(f"{self.private}-login.json"):
            form = urllib.parse.urlencode({"token": login["refresh_token"]}).encode()
            self.persist(lambda: urllib.request.Request(self.revoking, form), lambda r: r.read(), tries=1)

    def who(self):
        return self.call("about", fields="user(emailAddress)")["user"]["emailAddress"]

    # Asking

    def call(self, path, keys=(), **query):
        return json.loads(self.ask(f"{self.api}{path}?{urllib.parse.urlencode(query)}", headers=lambda: with_keys(keys)))

    def busy(self, status, answer):
        return super().busy(status, answer) or status == 403 and bool(reasons(answer) & SLOW)

    def problem(self, status, answer):
        why, error = reasons(answer), answer.get("error") if isinstance(answer.get("error"), dict) else {}
        # These are about all of it, so there's no use in trying the next file.
        if why & {"SERVICE_DISABLED", "accessNotConfigured"}:
            raise Lost(f"{OFF}.")
        if "dailyLimitExceeded" in why:
            raise Lost("Google Drive doesn't answer this app anymore today.", "Import again tomorrow to carry on.")
        known = next((WHY[r] for r in WHY if r in why), WHY["notFound"] if status == 404 else "")
        return known or (f"Google Drive said: {error['message']}" if error.get("message") else super().problem(status, answer))

    # Looking around

    def place(self, at):
        if not re.fullmatch(r"root|[\w-]{10,200}(/[\w-]{1,100})?", at):
            raise UserError("Unknown folder")

    def check(self, location):
        super().check(location)
        self.place(location)

    def about_folder(self, location):
        """What Drive says of a folder, by its ID and the key that some shared links need."""
        file, _, key = location.partition("/")
        top = self.call(f"files/{file}", [(file, key)], fields=FIELDS, supportsAllDrives="true")
        if top.get("trashed"):
            raise CloudError("That folder is in Drive's trash")
        if top["mimeType"] != FOLDER:
            raise CloudError("That isn't a folder")
        return top

    def pages(self, path, what, keys=(), **query):
        """Everything in a list, however long. The same one twice, because something was added meanwhile, counts once."""
        seen, page = {}, ""
        while True:
            got = self.call(path, keys, fields=f"nextPageToken,{what}", **query, **({"pageToken": page} if page else {}))
            seen |= {f["id"]: f for f in got.get(what.split("(")[0].split(",")[-1], [])}
            if got.get("incompleteSearch"):
                raise CloudError("Google Drive couldn't list everything just now. Try again in a while")
            page = got.get("nextPageToken")
            if not page:
                return list(seen.values())

    def inside(self, folder, drive="", keys=(), query=None):
        """What's directly in a folder and not in the trash."""
        where = {"corpora": "drive", "driveId": drive} if drive else {}
        return self.pages("files", f"incompleteSearch,files({FIELDS})", keys, q=query or f"'{folder}' in parents and trashed = false", pageSize=1000,
                          supportsAllDrives="true", includeItemsFromAllDrives="true", **where)

    def drives(self):
        return [{"id": d["id"], "name": d["name"]} for d in self.pages("drives", "drives(id,name)", pageSize=100)]

    def browse(self, at):
        """One folder. The places at the top have folders to open but can't be imported as a whole, and a link that was pasted says which folder it is."""
        if not at:
            shown = [TOP, SHARED, *([DRIVES] if self.drives() else [])]
            return {"folders": [{"id": p, "name": PLACES[p]} for p in shown], "photos": 0, "whole": False}
        if at == DRIVES:
            return {"folders": by_name(self.drives()), "photos": 0, "whole": False}
        if at == SHARED:
            here, about = self.inside("", query=f"sharedWithMe = true and mimeType = '{FOLDER}' and trashed = false"), {"whole": False}
        else:
            link = "/" in at and at.partition("/")[0].rstrip(":").lower() in ("https", "http", "drive.google.com")
            at = folder_of(at) if link else at
            self.place(at)
            top = self.about_folder(at)
            here, about = self.inside(top["id"], top.get("driveId", ""), [at.split("/")]), {"id": at, "name": top["name"]} if link else {}
        found = [f for f in here if not f["name"].startswith(".")]
        folders = [{"id": "/".join(filter(None, (f["id"], f.get("resourceKey")))), "name": f["name"]} for f in found if f["mimeType"] == FOLDER and not skipped(f["name"]) and not made_here(f)]
        return {"folders": by_name(folders), "photos": sum(f["mimeType"] not in (FOLDER, SHORTCUT) and bool(formats.kind_of(called(f))) for f in found), **about}

    # Importing

    def seen(self, source):
        # The same file can be reached through more than one folder that was added.
        return {"source__kind": self.id}

    def files(self, location):
        top = self.about_folder(location)
        keys = [tuple(location.split("/"))] if "/" in location else []
        self.keys, entered, waiting = keys, {top["id"]}, [top["id"]]
        while waiting:
            folder = waiting.pop()
            here = self.inside(folder, top.get("driveId", ""), keys)
            left = {f["id"]: why for f in here if (why := left_out(f))}
            alike = unclear([f for f in here if f["id"] not in left and f["mimeType"] != FOLDER])
            for f in here:
                if f["mimeType"] == FOLDER and f["id"] not in left:
                    if f["id"] not in entered:
                        entered.add(f["id"])
                        waiting.append(f["id"])
                    continue
                name = called(f)
                if f["name"] in SYSTEM or f["name"].startswith("._"):
                    continue
                why = left.get(f["id"]) or f["id"] in alike and formats.ending(name) in formats.SIDECARS and "Two photos next to it have its name, so there's no telling which one it belongs to" or ""
                # One that can't be told from another by its name is in a folder of its own, so nothing else is taken for part of it.
                yield InDrive(f, folder, PurePosixPath(folder, *([f["id"]] if why or f["id"] in alike else []), name), why)

    def listed(self, source):
        # One that's a photo of its own in this trip stays one, also when Drive says later what it belongs to.
        self.own, self.offered = set(source.trip.media.filter(source__kind=self.id).values_list("origin", flat=True)), []
        return super().listed(source)

    def one_shot(self, raw, ready):
        a, b = (f.about.get("imageMediaMetadata") or {} for f in (raw, ready))
        return ready.origin not in self.own and bool(a.get("time")) and all(a.get(k) == b.get(k) for k in ("time", "cameraMake", "cameraModel"))

    def item(self, file, companions, folder):
        item = super().item(file, companions, folder)
        item.left = file.left
        self.offered.append((file, companions))
        return item

    def address(self, file):
        return f"{self.api}files/{file.id}?alt=media&supportsAllDrives=true", with_keys([*self.keys, (file.id, file.about.get("resourceKey"))])

    def matches(self, file, path):
        return (files.hash_file(path) if len(file.digest) == 64 else self.sums(path)) == file.digest

    def sums(self, path):
        """What Drive calls the MD5 of a file, for when it says nothing better."""
        whole = hashlib.md5(usedforsecurity=False)
        with open(path, "rb") as f:
            while b := f.read(files.CHUNK):
                whole.update(b)
                stop.check()
        return whole.hexdigest()

    def download(self, file, path):
        try:
            super().download(file, path)
        except CloudError:
            # What arrived isn't what was listed. When it's another file by now, that's why.
            try:
                now = self.call(f"files/{file.id}", [*self.keys, (file.id, file.about.get("resourceKey"))], fields=FIELDS, supportsAllDrives="true")
            except CloudError:
                now = file.about
            if any(now.get(k) != file.about.get(k) for k in ("sha256Checksum", "md5Checksum", "size")):
                raise CloudError("It was replaced in Google Drive while it was being copied. Import again to get the new one")
            raise

    def bring(self, importer):
        self.offered = []
        try:
            super().bring(importer)
        finally:
            with stop.after():
                note(importer.source, self.offered)


def note(source, offered):
    """Remember which files in Drive the photos of this trip came from. Only what's proven by its contents: a photo was imported from this very file, and what
    stands next to it here is what stands next to it there."""
    photos = {m.origin: m for m in source.trip.media.filter(source__kind=Source.DRIVE).prefetch_related("in_drive")}
    with transaction.atomic():
        for file, companions in offered:
            if not (m := photos.get(file.origin)):
                continue
            known = {d.file: d for d in m.in_drive.all()}
            for f in (file, *companions):
                ending = "" if f is file else formats.ending(f.path)
                if ending and m.beside.get(ending, {}).get("sha") != f.about.get("sha256Checksum"):
                    continue
                now = {"source": source, "name": f.about["name"], "ending": ending, "digest": f.digest, "size": f.size, "version": f.rev, "folder": f.folder}
                was = known.get(f.id)
                if not was or any(getattr(was, k) != v for k, v in now.items()):
                    DriveFile.objects.update_or_create(media=m, file=f.id, defaults=now)


def reasons(answer):
    """The words Google has for what went wrong."""
    error = answer.get("error")
    if not isinstance(error, dict):
        return set()
    return {str(d.get("reason")) for part in ("errors", "details") for d in error.get(part) or [] if isinstance(d, dict)}


def with_keys(keys):
    """Some files that are shared with a link only open with the key that's in it."""
    found = ",".join(f"{k[0]}/{k[1]}" for k in keys if len(k) > 1 and k[1])
    return {"X-Goog-Drive-Resource-Keys": found} if found else {}


def folder_of(link):
    """The folder that a link leads to, with its key if it has one."""
    at = urllib.parse.urlsplit(link if "://" in link else f"https://{link}")
    query = dict(urllib.parse.parse_qsl(at.query))
    if at.hostname != "drive.google.com":
        raise UserError("That isn't a link to Google Drive. Open the folder there and copy its address")
    if "/file/" in at.path:
        raise UserError("That's the link of one file. Paste the link of the folder it's in")
    found = re.search(r"/folders/([\w-]+)", at.path)
    id = found[1] if found else query.get("id", "")
    if not id:
        raise UserError("That link doesn't lead to a folder. Open the folder in Google Drive and copy its address")
    return "/".join(filter(None, (id, query.get("resourcekey"))))


def made_here(f):
    return OURS in (f.get("appProperties") or {})


def left_out(f):
    """Why something in a folder isn't imported, or nothing."""
    can, kind = f.get("capabilities") or {}, f["mimeType"]
    if kind == SHORTCUT:
        return "It's a shortcut. What it leads to is in another folder, so add that one"
    if kind == FOLDER:
        name = f["name"]
        return ("Trip Sorter put it there, so it holds finished copies" if made_here(f) else "It's a hidden folder" if name.startswith(".") else
                "It has the name of a folder this app makes, or holds the library or small previews of another app" if skipped(name) else
                "Its owner doesn't let this account look inside" if can.get("canListChildren") is False else "")
    if f["name"].startswith("."):
        return "It's a hidden file"
    if kind.startswith("application/vnd.google-apps."):
        return "It's a document of Google's own, not a file"
    if can.get("canDownload") is False:
        return WHY["cannotDownloadFile"]
    if not (f.get("sha256Checksum") or f.get("md5Checksum")) or "size" not in f:
        return "Google Drive doesn't say what's in it, so a copy couldn't be checked"
    return ""


def unclear(here):
    """The files whose name says nothing about what belongs together, because another one there has it too."""
    sets = defaultdict(list)
    for f in here:
        sets[pairs.stem(PurePosixPath(called(f)))].append(f)
    return {f["id"] for near in sets.values() if len({files.same(called(f)) for f in near}) < len(near) for f in near}


def called(f):
    """A name that a file can have here. A photo without an ending gets the one of what Drive says it is."""
    name = files.safe_name(f["name"]) if not f["name"].startswith(".") else "." + files.safe_name(f["name"])
    whole = PurePosixPath(f["name"]).suffix
    if formats.kind_of(name) or whole and formats.ending(name) in formats.SIDECARS:
        return name
    if formats.kind_of(f"x{whole}") or whole.lower() in formats.SIDECARS:
        # It was too long, and lost its ending.
        return name[:100].rstrip(". ") + whole
    return name + ENDINGS.get(f["mimeType"], "")


# What Drive calls the kinds that phones and cameras make.
ENDINGS = {"image/jpeg": ".jpg", "image/heic": ".heic", "image/heif": ".heif", "image/png": ".png", "image/tiff": ".tif", "image/webp": ".webp", "image/x-adobe-dng": ".dng",
           "video/mp4": ".mp4", "video/quicktime": ".mov"}


def by_name(folders):
    return sorted(folders, key=lambda f: f["name"].lower())


def moment(said):
    try:
        return datetime.fromisoformat(said).timestamp()
    except (TypeError, ValueError, OverflowError):
        return None
