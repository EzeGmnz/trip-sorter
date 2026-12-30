"""What the clouds have in common: signing in with OAuth and PKCE, asking again when a connection drops, and downloads that go on where they stopped.

Importing only reads. A `Cloud` asks for permission to read and nothing else, and has no code to change or delete anything there. The one exception is `drive_changes.py`.
Its sign-in stays in a private file in the data folder. It's never logged, and the browser only hears whether there is one.

Good to know:
- Ask only for permission to read, and never write code that changes or deletes there. `tests/fake_dropbox.py` answers over real HTTP and refuses anything
  else, and so do `tests/fake_picker.py` for Google Photos and `tests/fake_drive.py` for a sign-in that only reads.
- Files are compared by their contents before downloading, and with the service's own sum after.
"""
import base64
import hashlib
import http.client
import json
import os
import re
import secrets
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager

from django.conf import settings

from .. import stop
from ..auth import UserError
from ..files import exclusive
from ..google import load, store
from ..importer import Item, Lost
from ..models import Source
from ..pairs import together
from .base import Kind

TRIES = 5
# Small enough that little is lost when a slow connection drops.
PIECE = 256 << 10
# This many files in a row that the service can't send means the trouble isn't with the files.
IN_A_ROW = 3
MINUTES = 10


class CloudError(UserError):
    def __init__(self, message, status=0):
        super().__init__(message)
        self.status = status


class File:
    """A file in a cloud. `rev` names this exact version, and `digest` is what the service says its contents add up to."""
    def __init__(self, id, path, size, mtime, rev, digest=""):
        self.id, self.path, self.size, self.mtime, self.rev, self.digest = id, path, size, mtime, rev, digest

    @property
    def origin(self):
        # A new version is a different photo, even with the same name and size.
        return f"{self.id} {self.digest or self.rev}"


class StayPut(urllib.request.HTTPRedirectHandler):
    """Following a redirect would hand the sign-in to wherever it leads."""
    def redirect_request(self, *args):
        return None


send = urllib.request.build_opener(StayPut).open


class Cloud(Kind):
    choose, account = "folders", True
    authorize = token = ""
    scopes = []
    # Anything else the sign-in page needs, such as asking for a sign-in that lasts.
    extras = {}
    # What the files with its sign-in start with.
    private = ""
    send = staticmethod(send)

    def __init__(self):
        self.access = ("", "", 0)
        self.private = self.private or self.id

    # What each service does its own way

    def who(self):
        """The account that's signed in, as its owner knows it."""
        return ""

    def revoke(self):
        """Ask the service to forget the sign-in."""

    def files(self, location):
        """Every `File` in a folder and the folders inside it."""
        raise NotImplementedError

    def address(self, file):
        """Where to download a file, as (address, headers)."""
        raise NotImplementedError

    def digest(self, path):
        """What the service would say a file here adds up to."""
        raise NotImplementedError

    def busy(self, status, answer):
        """Whether the service asks to slow down."""
        return status == 429

    def matches(self, file, path):
        """Whether what's here is what the service says it has."""
        return self.digest(path) == file.digest

    def one_shot(self, raw, ready):
        """Whether a RAW and a JPEG with one name were taken together, by what the service says. Neither is here to look at yet."""
        return False

    def problem(self, status, answer):
        """What went wrong, in words, from the service's answer."""
        return f"{self.name} couldn't do that ({status})"

    # Signing in

    @property
    def app(self):
        """The key that names this app to the service. It isn't a secret: with PKCE there's none to keep."""
        return os.environ.get(f"SORTER_{self.id.upper()}_KEY") or (load(f"{self.id}-app.json") or {}).get("key", "")

    @property
    def callback(self):
        return f"{settings.ADDRESS or 'http://localhost:3000'}/api/sources/{self.id}/callback"

    def about(self):
        login = load(f"{self.private}-login.json")
        return {**super().about(), "account": {"configured": bool(self.app), "connected": bool(self.app and login), "name": (login or {}).get("name", ""), "callback": self.callback}}

    def setup(self, key):
        key = str(key).strip()
        if not re.fullmatch(r"[\w.-]{8,100}", key):
            raise UserError("That doesn't look like an app key. Copy it again.")
        store(f"{self.id}-app.json", {"key": key})
        store(f"{self.private}-login.json", None)

    def start(self, trip):
        """The page where someone signs in. They come back to this trip."""
        if not self.app:
            raise UserError(f"Set up {self.name} first")
        verifier, state = secrets.token_urlsafe(64), secrets.token_urlsafe(32)
        store(f"{self.private}-pending.json", {"state": state, "verifier": verifier, "trip": trip, "until": time.time() + MINUTES * 60})
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        return f"{self.authorize}?" + urllib.parse.urlencode({
            "client_id": self.app, "redirect_uri": self.callback, "response_type": "code", "scope": " ".join(self.scopes), "state": state,
            "code_challenge": challenge, "code_challenge_method": "S256", **self.extras})

    def finish(self, params):
        """Handle the way back. The one-time state proves this app started it. Returns the trip and what went wrong, if anything."""
        pending = load(f"{self.private}-pending.json")
        if not pending or time.time() > pending["until"] or not secrets.compare_digest(pending["state"].encode(), params.get("state", "").encode()):
            return None, "expired"
        store(f"{self.private}-pending.json", None)
        if params.get("error"):
            return pending["trip"], "cancelled" if params["error"] == "access_denied" else "failed"
        try:
            got = self.trade(grant_type="authorization_code", code=params.get("code", ""), code_verifier=pending["verifier"], redirect_uri=self.callback)
        except UserError:
            return pending["trip"], "failed"
        if set(self.scopes) - set(got.get("scope", "").split()):
            return pending["trip"], "permissions"
        if not got.get("refresh_token"):
            return pending["trip"], "failed"
        login = {"refresh_token": got["refresh_token"], "name": ""}
        store(f"{self.private}-login.json", login)
        self.keep(login, got)
        try:
            store(f"{self.private}-login.json", {**login, "name": self.who()})
        except UserError:
            # The sign-in works without a name to show.
            pass
        return pending["trip"], ""

    def disconnect(self):
        try:
            self.revoke()
        except UserError:
            # Out of reach or already gone. Either way it's forgotten here.
            pass
        finally:
            self.forget()
        with exclusive() as free:
            # An import that's still running needs its part. The next one tidies up after it.
            for s in Source.objects.filter(kind=self.id) if free else ():
                shutil.rmtree(self.folder(s), ignore_errors=True)

    def forget(self):
        store(f"{self.private}-login.json", None)
        self.access = ("", "", 0)

    def trade(self, **form):
        """Swap a code or a lasting sign-in for a short one."""
        form = urllib.parse.urlencode({"client_id": self.app, **form}).encode()
        return json.loads(self.persist(lambda: urllib.request.Request(self.token, form), lambda r: r.read()))

    def keep(self, login, got):
        self.access = (login["refresh_token"], got["access_token"], time.time() + got.get("expires_in", 3600))

    def bearer(self, renew=False):
        """A sign-in that works now. The worker and the server each keep one, and notice when the account changes."""
        login = load(f"{self.private}-login.json")
        if not login or not self.app:
            raise Lost(f"Connect {self.name} first.")
        if renew or self.access[0] != login["refresh_token"] or time.time() > self.access[2] - 120:
            try:
                got = self.trade(grant_type="refresh_token", refresh_token=login["refresh_token"])
            except CloudError as e:
                if e.status not in (400, 401):
                    raise
                self.forget()
                raise Lost(f"{self.name} needs you to connect it again.")
            # Some services replace the lasting one each time.
            if got.get("refresh_token", login["refresh_token"]) != login["refresh_token"]:
                login["refresh_token"] = got["refresh_token"]
                store(f"{self.private}-login.json", login)
            self.keep(login, got)
        return self.access[1]

    # Asking

    def persist(self, request, use, tries=TRIES):
        """Send a request and use its answer, waiting and asking again when the service is busy or the connection drops."""
        for attempt in range(tries):
            wait, last = 2 ** attempt, attempt == tries - 1
            try:
                with stop.Cut(), self.send(request(), timeout=60) as r:
                    return use(r)
            except urllib.error.HTTPError as e:
                status, answer = e.code, read(e)
                busy = self.busy(status, answer)
                if busy and not last:
                    after = e.headers.get("Retry-After", "")
                    wait = min(int(after), 300) if after.isdigit() else 30 * (attempt + 1)
                elif busy or status == 503 and last:
                    raise Lost(f"{self.name} is too busy right now.")
                elif status < 500 or last:
                    raise CloudError(self.problem(status, answer), status)
            except (OSError, http.client.HTTPException) as e:
                if last:
                    raise Lost(f"Can't reach {self.name} ({getattr(e, 'reason', '') or type(e).__name__}).")
            with stop.Cut():
                time.sleep(wait)

    def ask(self, url, data=None, headers=dict, use=lambda r: r.read(), method=None, tries=TRIES):
        """A request as the person who signed in. `headers` is called for every try, so a download can go on from where it is."""
        renew = False
        while True:
            token = self.bearer(renew)
            try:
                return self.persist(lambda: urllib.request.Request(url, data, {"Authorization": f"Bearer {token}", **headers()}, method=method), use, tries)
            except CloudError as e:
                if e.status != 401:
                    raise
                if renew:
                    self.forget()
                    raise Lost(f"{self.name} needs you to connect it again.")
                renew = True

    # Importing

    def check(self, location):
        if not self.about()["account"]["connected"]:
            raise UserError(f"Connect {self.name} first")
        if not location:
            raise UserError("Choose a folder")

    def again(self, source):
        return True

    @contextmanager
    def items(self, source):
        try:
            with self.listed(source) as items:
                yield items
        except stop.Stopped:
            self.clear(source)
            raise

    @contextmanager
    def listed(self, source):
        folder = self.folder(source)
        folder.mkdir(parents=True, exist_ok=True)
        found = {f.path: f for f in self.files(source.location)}
        items = [self.item(found[p], [found[c] for c in companions], folder) for p, companions in together(found, lambda raw, ready: self.one_shot(found[raw], found[ready]))]
        # Parts of files that were deleted or changed since are of no use.
        wanted = {self.spot(f, folder) for f in found.values()}
        for p in folder.iterdir():
            if p not in wanted:
                p.unlink()
        self.bad = 0
        try:
            yield items
        finally:
            if not any(folder.iterdir()):
                folder.rmdir()

    def clear(self, source):
        # A long video can be most of the disk, and whoever stopped it may never come back for it.
        shutil.rmtree(self.folder(source), ignore_errors=True)

    def folder(self, source):
        return settings.DATA_DIR / "downloads" / str(source.id)

    def spot(self, file, folder):
        """Where a file is kept while it's being downloaded. The name depends on its contents, so two versions never mix."""
        return folder / (hashlib.sha256(file.origin.encode()).hexdigest()[:24] + file.path.suffix)

    def item(self, file, companions, folder):
        @contextmanager
        def fetch():
            wanted = [file, *companions]
            for f in wanted:
                self.download(f, self.spot(f, folder))
            here = [self.spot(f, folder) for f in wanted]
            item.opener, item.companions = lambda: open(here[0], "rb"), here[1:]
            try:
                yield
            finally:
                for p in here:
                    p.unlink(missing_ok=True)
        same = (lambda path: self.matches(file, path)) if file.digest else None
        item = Item(file.path.name, file.origin, None, file.mtime, size=file.size, fetch=fetch, same=same, beside=[(c.path.suffix, c.size) for c in companions])
        return item

    def download(self, file, path):
        """Get a whole file and compare it with what the service says it has. What an interruption left is used, unless it turns out wrong."""
        for again in (True, False):
            try:
                self.receive(file, path)
            except CloudError as e:
                self.bad = self.bad + 1 if e.status >= 500 else 0
                if self.bad >= IN_A_ROW:
                    raise Lost(str(e))
                raise
            self.bad = 0
            if path.stat().st_size == file.size and (not file.digest or self.matches(file, path)):
                if file.mtime:
                    os.utime(path, (file.mtime, file.mtime))
                return
            path.unlink()
        raise CloudError("It arrived damaged twice, so it was left out")

    def receive(self, file, path):
        url, extra = self.address(file)
        with open(path, "ab") as out:
            def rest():
                return {**extra, **({"Range": f"bytes={out.tell()}-"} if out.tell() else {})}

            def take(r):
                if r.status != 206:
                    # The whole file came instead of the rest of it.
                    out.truncate(0)
                    out.seek(0)
                elif not r.headers.get("Content-Range", "").startswith(f"bytes {out.tell()}-"):
                    raise CloudError(f"{self.name} sent a different part of the file than it was asked for")
                while b := r.read(PIECE):
                    try:
                        out.write(b)
                    except OSError as e:
                        # Trouble with this disk, not with the connection.
                        raise CloudError(f"It couldn't be saved ({e.strerror})")

            while (start := out.tell()) < file.size:
                try:
                    self.ask(url, headers=rest, use=take)
                except Lost:
                    # A long file can outlast many dropped connections, as long as more of it arrives each time.
                    if out.tell() <= start:
                        raise
                if out.tell() <= start:
                    raise Lost(f"{self.name} stopped sending.")


def read(answer):
    """The details of an error, if the service gave any."""
    try:
        with answer:
            found = json.loads(answer.read(100_000))
    except (OSError, ValueError, http.client.HTTPException):
        return {}
    return found if isinstance(found, dict) else {}
