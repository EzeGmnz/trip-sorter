"""The only code that changes anything in Google Drive: what goes to its trash and comes back out of it, and new files in a folder the app makes there.

It has a sign-in of its own that may change files, which the owner only gives when they first tidy a folder. `tidy.py` and `finished.py` say what may be done
and ask everything first. Rule 13 in AGENTS.md has all of it.

https://developers.google.com/workspace/drive/api/guides/delete and https://developers.google.com/workspace/drive/api/guides/manage-uploads, read on 30 December 2026.

Good to know:
- Nothing here can delete for good, empty the trash, or put other contents in a file that's there, and `test_tidy.py` reads the code to keep it that way.
- Desktop apps can't add a permission to a sign-in they have, so this is a second one, for the same app at Google.
- An answer can get lost although Drive did it. Moving to the trash can simply be asked again. A new file gets its ID first (`ids`), so asking again
  never makes a second one: Google says 409 then.
- What's in Drive's trash is deleted by Google after 30 days, and counts toward the storage until then.
- An upload goes on where it stopped as long as this runs. After an interruption that file starts over.
"""
import json
import mimetypes
import re
import urllib.error
import urllib.parse
import urllib.request

from .. import google, stop
from ..auth import UserError
from ..importer import Lost
from .cloud import CloudError, send
from .drive import FIELDS, FOLDER, OURS, Drive, with_keys

# Google takes parts in multiples of 256 KB.
PART = 8 << 20
FULL = "Your Google storage is full. Free some space there first. What's in Drive's trash counts too"


def sent(request, timeout):
    """308 is how Google says that it wants the rest of a file."""
    try:
        return send(request, timeout=timeout)
    except urllib.error.HTTPError as e:
        if e.code == 308:
            return e
        raise


def signed_in(source):
    """Drive with the sign-in that may change it, for the folder of one source."""
    drive = DriveChanges([tuple(source.location.split("/"))] if "/" in source.location else [])
    if not drive.about()["account"]["connected"]:
        raise UserError("Sign in to Google Drive first, so the folder can be tidied")
    return drive


class DriveChanges(Drive):
    private = google.TIDY.removesuffix("-login.json")
    scopes = ["https://www.googleapis.com/auth/drive"]
    callback = "http://127.0.0.1:8000/api/drive/callback"
    send = staticmethod(sent)

    def __init__(self, keys=()):
        super().__init__()
        # For folders that were shared with a link.
        self.keys = list(keys)

    @property
    def uploads(self):
        return self.api.replace("/drive/v3/", "/upload/drive/v3/files")

    def disconnect(self):
        try:
            self.revoke()
        except UserError:
            # Out of reach or already gone. Either way it's forgotten here.
            pass
        finally:
            self.forget()

    def problem(self, status, answer):
        if "storageQuotaExceeded" in json.dumps(answer):
            raise Lost(f"{FULL}.")
        return super().problem(status, answer)

    def look(self, file):
        """What Drive says of a file now, or None when it's gone or this account can't open it."""
        try:
            return self.call(f"files/{file}", self.keys, fields=FIELDS, supportsAllDrives="true")
        except CloudError as e:
            if e.status == 404:
                return None
            raise

    def tell(self, method, path, body, **query):
        """Ask for a change. Stopping waits until there's an answer, so it's always known what became of it."""
        url = f"{self.api}{path}?{urllib.parse.urlencode({'fields': FIELDS, 'supportsAllDrives': 'true', **query})}"
        with stop.after():
            return json.loads(self.ask(url, json.dumps(body).encode(), lambda: {"Content-Type": "application/json", **with_keys(self.keys)}, method=method))

    def trash(self, file):
        return self.tell("PATCH", f"files/{file}", {"trashed": True})

    def put_back(self, file):
        return self.tell("PATCH", f"files/{file}", {"trashed": False})

    def rename(self, file, name):
        """Only for what the app put there itself: a new place in the order is a new number in front."""
        return self.tell("PATCH", f"files/{file}", {"name": name})

    def ids(self, n):
        """IDs for new files, so each can be written down before it's there."""
        return self.call("files/generateIds", count=n, space="drive")["ids"]

    def make_folder(self, id, name, parent):
        try:
            return self.tell("POST", "files", {"id": id, "name": name, "mimeType": FOLDER, "parents": [parent], "appProperties": {OURS: "1"}})
        except CloudError as e:
            if e.status != 409:
                raise
            return self.look(id)

    def upload(self, id, path, name, parent):
        """Send a file. Returns what Drive has under that ID after it, to be compared by whoever asked, or None when the ID can't be used."""
        size, kind = path.stat().st_size, mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        about = {"id": id, "name": name, "parents": [parent], "appProperties": {OURS: "1"}}
        url = f"{self.uploads}?{urllib.parse.urlencode({'uploadType': 'resumable', 'supportsAllDrives': 'true', 'fields': 'id'})}"
        headers = {"Content-Type": "application/json; charset=UTF-8", "X-Upload-Content-Type": kind, "X-Upload-Content-Length": str(size), **with_keys(self.keys)}
        try:
            at = self.ask(url, json.dumps(about).encode(), lambda: headers, use=lambda r: r.headers["Location"], method="POST")
        except CloudError as e:
            if e.status != 409:
                raise
            # Something has that ID already. When it can't be seen, a new one is needed.
            return self.look(id)
        if urllib.parse.urlsplit(at)[:2] != urllib.parse.urlsplit(self.uploads)[:2]:
            raise CloudError("Google Drive wants the file somewhere else, so it wasn't sent")
        with open(path, "rb") as f:
            self.send_parts(at, f, size)
        if not (now := self.look(id)):
            raise CloudError("Google Drive doesn't show it yet. Try again in a while")
        return now

    def send_parts(self, at, f, size):
        start, stuck = 0, 0
        while start is not None:
            f.seek(start)
            part = f.read(PART)
            try:
                now = self.part(at, part, f"bytes {start}-{start + len(part) - 1}/{size}" if part else f"bytes */{size}", tries=1)
            except (Lost, CloudError) as e:
                if isinstance(e, CloudError) and e.status < 500:
                    raise
                # How much of it arrived is only known there.
                now = self.part(at, b"", f"bytes */{size}")
            stuck = stuck + 1 if now == start else 0
            if stuck >= 3:
                raise Lost("Google Drive stopped taking the file.")
            start = now

    def part(self, at, data, which, **how):
        """Returns how much Google has by now, or None once it has all of it."""
        def had(r):
            if r.status != 308:
                return None
            got = re.fullmatch(r"bytes=0-(\d+)", r.headers.get("Range", ""))
            return int(got[1]) + 1 if got else 0
        # The address itself is the permission, so the sign-in isn't sent along.
        return self.persist(lambda: urllib.request.Request(at, data, {"Content-Range": which, "Content-Type": "application/octet-stream"}, method="PUT"), had, **how)
