"""Stands in for Google's sign-in and Drive over real HTTP, so dropped connections, lost answers and partial downloads are real ones too.

Follows https://developers.google.com/workspace/drive/api/reference/rest/v3 and https://developers.google.com/identity/protocols/oauth2/native-app as they were on
30 December 2026. It only answers with the fields that were asked for, and refuses whatever the app has no business asking. Deleting for good and emptying the
trash go in `forbidden`, and a test fails when anything is in there.
"""
import base64
import hashlib
import json
import re
import secrets
import socket
import sys
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock
from urllib.parse import parse_qsl, urlencode, urlsplit

READING, CHANGING = "https://www.googleapis.com/auth/drive.readonly", "https://www.googleapis.com/auth/drive"
UPLOADING = "https://www.googleapis.com/auth/photoslibrary.appendonly"
FOLDER, SHORTCUT = "application/vnd.google-apps.folder", "application/vnd.google-apps.shortcut"
ROOT = "0AStandInRootUk9PVA"
TYPES = {"jpg": "image/jpeg", "heic": "image/heif", "mov": "video/quicktime", "mp4": "video/mp4", "nef": "image/x-nikon-nef", "xmp": "application/rdf+xml", "txt": "text/plain"}
PIECE = 256 << 10


class FakeDrive(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port=0):
        super().__init__(("127.0.0.1", port), Handler)
        self.lock, self.calls, self.ranges, self.forbidden = threading.RLock(), [], [], []
        self.codes, self.refresh, self.access, self.sessions, self.made = {}, {}, {}, {}, set()
        # {ID: what it is}, with `data` for a file.
        self.files, self.drives = {ROOT: self.new(ROOT, "My Drive", FOLDER, None)}, {}
        # What goes wrong next: {"files.list": [500, (403, "userRateLimitExceeded"), ...]}, after how many bytes a download is cut off, how many arrive wrong, and
        # {"files.update": 1} for answers that get lost although it was done.
        self.fail, self.cut, self.garble, self.lose = {}, [], 0, {}
        # {"files.get": [something to do right before it's answered]}
        self.meanwhile = {}
        # After how many bytes a download goes quiet, what to tell then, and what to wait for.
        self.hang = None
        self.enabled, self.scopes, self.page, self.ignore_ranges, self.email, self.room = True, None, 2, False, "sam@example.com", None
        threading.Thread(target=self.serve_forever, args=(0.01,), daemon=True).start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_port}"

    def handle_error(self, request, address):
        # When the app stops listening, like when it's killed, that's fine. A request that makes no sense isn't.
        if not isinstance(e := sys.exception(), OSError):
            self.forbidden.append(f"{type(e).__name__}: {e} at {traceback.extract_tb(e.__traceback__)[-1].line}")

    def close(self):
        self.shutdown()
        self.server_close()

    def addresses(self):
        return {"authorize": f"{self.url}/o/oauth2/v2/auth", "token": f"{self.url}/token", "revoking": f"{self.url}/revoke", "api": f"{self.url}/drive/v3/"}

    def pretend(self):
        """Send the app here instead of to Google."""
        return mock.patch.multiple("media.sources.drive.Drive", **self.addresses())

    # What's in it

    def new(self, id, name, mime, parent, **more):
        return {"id": id, "name": name, "mimeType": mime, "parents": [parent] if parent else [], "trashed": False, "modifiedTime": "2026-05-01T09:00:00.000Z", "version": 1, "mine": True, "shared": False,
                "drive": None, "can": {}, "data": None, "sums": True, **more}

    def add(self, name, data=None, parent=ROOT, mime=None, **more):
        """A file, or a folder without data. Two can have one name. Returns its ID."""
        with self.lock:
            id = more.pop("id", None) or f"1{hashlib.sha256(f'{len(self.files)} {name}'.encode()).hexdigest()[:32]}"
            mime = mime or (FOLDER if data is None else TYPES.get(name.rpartition(".")[2].lower(), "application/octet-stream"))
            self.files[id] = self.new(id, name, mime, parent, data=data, drive=self.files[parent]["drive"] if parent else None, **more)
        return id

    def shared_drive(self, name):
        id = f"0A{hashlib.sha256(name.encode()).hexdigest()[:17]}"
        self.drives[id] = name
        self.files[id] = self.new(id, name, FOLDER, None, drive=id)
        return id

    def replace(self, id, data):
        """Another file in the place of this one, as Drive keeps versions."""
        with self.lock:
            self.files[id] |= {"data": data, "version": self.files[id]["version"] + 1}

    def gone(self, f):
        """In the trash, itself or with a folder it's in."""
        while f:
            if f["trashed"]:
                return True
            f = self.files.get(f["parents"][0]) if f["parents"] else None
        return False

    def about(self, f):
        """What Drive says of a file. Items in shared drives have no owner."""
        out = {k: f[k] for k in ("id", "name", "mimeType", "modifiedTime")} | {"version": str(f["version"]), "trashed": self.gone(f), "explicitlyTrashed": f["trashed"]}
        out |= {"parents": f["parents"]} if f["parents"] else {}
        out |= {"driveId": f["drive"]} if f["drive"] else {"ownedByMe": f["mine"], "shared": f["shared"], "owners": [{"emailAddress": self.email if f["mine"] else "alex@example.com", "me": f["mine"]}]}
        may = {"canDownload": f["data"] is not None, "canListChildren": f["mimeType"] == FOLDER, "canTrash": f["mine"], "canUntrash": f["mine"], "canAddChildren": f["mimeType"] == FOLDER, "canEdit": f["mine"]}
        out["capabilities"] = {**may, **f["can"]}
        if f["data"] is not None:
            out["size"] = str(len(f["data"]))
            if f["sums"]:
                out |= {"md5Checksum": hashlib.md5(f["data"]).hexdigest()} | ({"sha256Checksum": hashlib.sha256(f["data"]).hexdigest()} if f["sums"] is True else {})
        for k in ("appProperties", "resourceKey", "imageMediaMetadata", "shortcutDetails"):
            if f.get(k):
                out[k] = f[k]
        return out

    # Signing in

    def allow(self, challenge, scope):
        code = secrets.token_urlsafe(8)
        self.codes[code] = challenge, scope if self.scopes is None else self.scopes
        return code

    def expire(self):
        self.access.clear()

    def end(self):
        """As after 7 days, or when the owner takes it back at Google."""
        self.access.clear()
        self.refresh.clear()


def fields(mask):
    """{"files": {"id": {}, ...}} from "files(id,...)"."""
    out, depth, word, start = {}, 0, "", 0
    for i, c in enumerate(f"{mask},"):
        if c == "(":
            depth += 1
            if depth == 1:
                word, start = mask[start:i], i + 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                out[word], word, start = fields(mask[start:i]), "", i + 1
        elif c == "," and depth == 0:
            if mask[start:i]:
                assert re.fullmatch(r"\w+", mask[start:i]), mask
                out[mask[start:i]] = {}
            start = i + 1
    assert depth == 0 and out
    return out


def only(what, mask):
    if isinstance(what, list):
        return [only(w, mask) for w in what]
    return what if not mask else {k: only(what[k], inner) for k, inner in mask.items() if k in what}


class Refused(Exception):
    def __init__(self, status, reason="backendError", message="Trouble", headers=()):
        self.status, self.reason, self.message, self.headers = status, reason, message, dict(headers)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def answer(self, status, body, headers=()):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        for k, v in dict(headers).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def whole(self):
        """What was sent. When the app is killed in the middle of it there's nothing to answer, as with a real server."""
        size = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(size)
        if len(body) < size:
            raise ConnectionResetError
        return body

    def do_GET(self):
        at = urlsplit(self.path)
        if at.path == "/o/oauth2/v2/auth":
            return self.consent(dict(parse_qsl(at.query)))
        self.endpoint("GET", at)

    def do_POST(self):
        at = urlsplit(self.path)
        if at.path in ("/token", "/revoke"):
            form = dict(parse_qsl(self.whole().decode()))
            return self.trade(form) if at.path == "/token" else self.revoke(form)
        self.endpoint("POST", at)

    def do_PATCH(self):
        self.endpoint("PATCH", urlsplit(self.path))

    def do_PUT(self):
        self.endpoint("PUT", urlsplit(self.path))

    def do_DELETE(self):
        self.endpoint("DELETE", urlsplit(self.path))

    # Signing in

    def consent(self, q):
        assert q["code_challenge_method"] == "S256" and q["access_type"] == "offline" and q["prompt"] == "consent" and q["response_type"] == "code"
        # Google says that this doesn't work for desktop apps.
        assert "include_granted_scopes" not in q
        assert re.fullmatch(r"http://127\.0\.0\.1:\d+/.*", q["redirect_uri"])
        back = {"state": q["state"], "code": self.server.allow(q["code_challenge"], q["scope"]), "scope": q["scope"]}
        page = "<title>Google stand-in</title><h1>Trip Sorter wants to see your files in Google Drive</h1>" + "".join(
            f'<p><a href="{q["redirect_uri"]}?{urlencode(a)}">{text}</a>' for text, a in (("Allow", back), ("Cancel", {"state": q["state"], "error": "access_denied"})))
        self.answer(200, page.encode(), {"Content-Type": "text/html"})

    def trade(self, form):
        fake = self.server
        fake.calls.append(f"token:{form['grant_type']}")
        assert form["client_id"] and form["client_secret"]
        if form["grant_type"] == "authorization_code":
            challenge, scope = fake.codes.pop(form["code"], ("", ""))
            if base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).rstrip(b"=").decode() != challenge:
                return self.answer(400, {"error": "invalid_grant", "error_description": "Malformed auth code."})
            refresh = "1//" + secrets.token_urlsafe(16)
            fake.refresh[refresh] = scope
        else:
            refresh = form["refresh_token"]
            if refresh not in fake.refresh:
                return self.answer(400, {"error": "invalid_grant", "error_description": "Token has been expired or revoked."})
        access = "ya29." + secrets.token_urlsafe(16)
        fake.access[access] = refresh
        self.answer(200, {"access_token": access, "expires_in": 3599, "token_type": "Bearer", "scope": fake.refresh[refresh], **({"refresh_token": refresh} if form["grant_type"] == "authorization_code" else {})})

    def revoke(self, form):
        """Takes back everything the app was ever given, for all of its sign-ins."""
        self.server.calls.append("revoke")
        if form["token"] not in self.server.refresh:
            return self.answer(400, {"error": "invalid_token"})
        self.server.end()
        self.answer(200, {})

    # Drive

    def endpoint(self, method, at):
        fake, q = self.server, dict(parse_qsl(at.query))
        body = self.whole()
        rest = at.path.removeprefix("/drive/v3/")
        name, id = self.which(method, at.path, rest, q)
        fake.calls.append(name)
        try:
            self.allowed(name)
            for do in fake.meanwhile.pop(name, []):
                do()
            if fake.fail.get(name):
                what = fake.fail[name].pop(0)
                status, reason = what if isinstance(what, tuple) else (what, "backendError")
                raise Refused(status, reason, headers={429: {"Retry-After": "7"}, 302: {"Location": f"{fake.url}/drive/v3/elsewhere"}}.get(status, {}))
            if name == "download":
                return self.download(self.find(id, q))
            with fake.lock:
                status, out, headers = {"files.list": self.list, "files.get": self.get, "drives.list": self.list_drives, "about.get": self.who, "files.update": self.update,
                                        "files.create": self.create, "files.generateIds": self.ids, "upload.start": self.start, "upload.put": self.put}[name](id, q, body)
        except Refused as e:
            error = {"code": e.status, "message": e.message, "errors": [{"domain": "global", "reason": e.reason, "message": e.message}]}
            if e.reason == "accessNotConfigured":
                error["details"] = [{"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": "SERVICE_DISABLED", "domain": "googleapis.com"}]
            return self.answer(e.status, {"error": error}, e.headers)
        if fake.lose.get(name):
            fake.lose[name] -= 1
            self.close_connection = True
            return self.connection.shutdown(socket.SHUT_RDWR)
        self.answer(status, out, headers)

    def which(self, method, path, rest, q):
        fixed = {("GET", "files"): "files.list", ("POST", "files"): "files.create", ("GET", "drives"): "drives.list", ("GET", "about"): "about.get", ("GET", "files/generateIds"): "files.generateIds"}
        if (method, rest) in fixed:
            return fixed[method, rest], ""
        # Other contents for a file that's there would be the same address with its ID. The app never does that.
        if (method, path) == ("POST", "/upload/drive/v3/files"):
            return "upload.start", ""
        if m := re.fullmatch(r"/upload/session/(\w+)", path):
            if method == "PUT":
                return "upload.put", m[1]
        if m := re.fullmatch(r"files/([\w-]+)", rest):
            if method in ("GET", "PATCH"):
                return "files.update" if method == "PATCH" else "download" if q.get("alt") == "media" else "files.get", m[1]
        self.server.forbidden.append(f"{method} {path}")
        return f"{method} {path}", ""

    def allowed(self, name):
        fake = self.server
        scope = fake.refresh.get(fake.access.get(self.headers.get("Authorization", "").removeprefix("Bearer ")), "").split()
        if fake.forbidden:
            raise Refused(400, "badRequest", "The app has no business here")
        if name == "upload.put" or READING in scope or CHANGING in scope:
            if name in ("files.update", "files.create", "upload.start") and CHANGING not in scope:
                fake.forbidden.append(f"{name} with a sign-in that only reads")
                raise Refused(403, "insufficientPermissions", "Request had insufficient authentication scopes.")
        else:
            raise Refused(401, "authError", "Invalid Credentials")
        if not fake.enabled:
            raise Refused(403, "accessNotConfigured", "Google Drive API has not been used in project 1 before or it is disabled.")

    def find(self, id, q):
        fake = self.server
        f = fake.files.get(ROOT if id == "root" else id)
        keys = dict(k.split("/") for k in self.headers.get("X-Goog-Drive-Resource-Keys", "").split(",") if k)
        if not f or f["drive"] and q.get("supportsAllDrives") != "true" or f.get("resourceKey") and keys.get(f["id"]) != f["resourceKey"]:
            raise Refused(404, "notFound", f"File not found: {id}.")
        return f

    def list(self, _, q, body):
        fake = self.server
        assert set(q) <= {"q", "pageSize", "pageToken", "fields", "supportsAllDrives", "includeItemsFromAllDrives", "corpora", "driveId"} and 0 < int(q["pageSize"]) <= 1000
        every = q.get("supportsAllDrives") == q.get("includeItemsFromAllDrives") == "true"
        assert ("driveId" in q) == (q.get("corpora") == "drive")
        if m := re.fullmatch(r"'([\w-]+)' in parents and trashed = false", q["q"]):
            top = self.find(m[1], q)
            found = [f for f in fake.files.values() if f["parents"] == [top["id"]] and not fake.gone(f)]
        elif q["q"] == f"sharedWithMe = true and mimeType = '{FOLDER}' and trashed = false":
            found = [f for f in fake.files.values() if f.get("with_me") and f["mimeType"] == FOLDER and not fake.gone(f)]
        else:
            raise Refused(400, "invalid", f"Invalid Value: {q['q']}")
        found = [f for f in found if not f["drive"] or every and q.get("driveId") == f["drive"]]
        # Google answers with fewer than were asked for when it likes.
        start, size = int(q.get("pageToken") or 0), min(fake.page, int(q["pageSize"]))
        out = {"files": [fake.about(f) for f in found[start:start + size]], "incompleteSearch": False, **({"nextPageToken": str(start + size)} if start + size < len(found) else {})}
        return 200, only(out, fields(q["fields"])), {}

    def list_drives(self, _, q, body):
        return 200, only({"drives": [{"id": i, "name": n} for i, n in self.server.drives.items()]}, fields(q["fields"])), {}

    def who(self, _, q, body):
        return 200, only({"user": {"emailAddress": self.server.email, "displayName": "Sam"}}, fields(q["fields"])), {}

    def get(self, id, q, body):
        return 200, only(self.server.about(self.find(id, q)), fields(q["fields"])), {}

    def download(self, f):
        fake = self.server
        if f["data"] is None:
            raise Refused(403, "fileNotDownloadable", "Only files with binary content can be downloaded.")
        if f["can"].get("canDownload") is False:
            raise Refused(403, "cannotDownloadFile", "This file cannot be downloaded by the user.")
        data, start, wanted = f["data"], 0, self.headers.get("Range")
        fake.ranges.append(wanted)
        if wanted and not fake.ignore_ranges:
            start = int(re.fullmatch(r"bytes=(\d+)-", wanted)[1])
            if start >= len(data):
                raise Refused(416, "requestedRangeNotSatisfiable", "Request range not satisfiable")
        part = data[start:]
        if fake.garble:
            fake.garble -= 1
            part = bytes([part[0] ^ 1]) + part[1:]
        self.send_response(206 if start else 200)
        self.send_header("Content-Length", str(len(part)))
        if start:
            self.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
        self.end_headers()
        if fake.hang and len(part) > fake.hang[0]:
            size, hanging, done = fake.hang
            self.wfile.write(part[:size])
            self.wfile.flush()
            hanging.set()
            done.wait(60)
            self.close_connection = True
        elif fake.cut:
            self.wfile.write(part[:fake.cut.pop(0)])
            self.wfile.flush()
            self.close_connection = True
            self.connection.shutdown(socket.SHUT_RDWR)
        else:
            self.wfile.write(part)

    # Changing it, with a sign-in that may

    def update(self, id, q, body):
        f, change = self.find(id, q), json.loads(body)
        # Only its place in the trash, and the name of what the app put there itself.
        if set(change) != {"trashed"} and not (set(change) == {"name"} and f.get("appProperties")):
            self.server.forbidden.append(f"changing {sorted(change)}")
            raise Refused(400, "badRequest", "The app has no business here")
        if "name" in change:
            f.update(name=change["name"], version=f["version"] + 1)
            return 200, only(self.server.about(f), fields(q["fields"])), {}
        can = self.server.about(f)["capabilities"]
        if not can["canTrash" if change["trashed"] else "canUntrash"]:
            raise Refused(403, "insufficientFilePermissions", "The user does not have sufficient permissions for this file.")
        if f["trashed"] != change["trashed"]:
            f.update(trashed=change["trashed"], version=f["version"] + 1)
        return 200, only(self.server.about(f), fields(q["fields"])), {}

    def ids(self, _, q, body):
        out = [f"1new{secrets.token_hex(14)}" for _ in range(int(q["count"]))]
        self.server.made |= set(out)
        return 200, {"ids": out, "space": "drive", "kind": "drive#generatedIds"}, {}

    def taken(self, about, q):
        """Checks what a new file is to be. With an ID that was used before, Google says so instead of making another."""
        assert set(about) <= {"id", "name", "mimeType", "parents", "appProperties", "modifiedTime"} and len(about["parents"]) == 1
        if about["id"] in self.server.files:
            raise Refused(409, "conflict", "A file already exists with the provided ID.")
        if about["id"] not in self.server.made:
            raise Refused(400, "invalid", "The provided file ID is not usable")
        parent = self.find(about["parents"][0], q)
        if not self.server.about(parent)["capabilities"]["canAddChildren"]:
            raise Refused(403, "insufficientFilePermissions", "Insufficient permissions for the specified parent.")

    def create(self, _, q, body):
        about = json.loads(body)
        assert about["mimeType"] == FOLDER
        self.taken(about, q)
        self.server.add(about["name"], None, about["parents"][0], id=about["id"], appProperties=about.get("appProperties"))
        return 200, only(self.server.about(self.server.files[about["id"]]), fields(q["fields"])), {}

    def start(self, id, q, body):
        fake, about, size = self.server, json.loads(body), int(self.headers["X-Upload-Content-Length"])
        assert q["uploadType"] == "resumable" and self.headers["X-Upload-Content-Type"]
        if fake.room is not None and size > fake.room:
            raise Refused(403, "storageQuotaExceeded", "The user's Drive storage quota has been exceeded.")
        self.taken(about, q)
        key = secrets.token_hex(12)
        fake.sessions[key] = {"about": about, "size": size, "data": b"", "fields": q["fields"]}
        return 200, b"", {"Location": f"{fake.url}/upload/session/{key}?upload_id={key}"}

    def put(self, key, q, body):
        fake, s = self.server, self.server.sessions.get(key)
        if not s:
            raise Refused(404, "notFound", "Upload session not found")
        asks = re.fullmatch(r"bytes (?:(\d+)-(\d+)|\*)/(\d+)", self.headers["Content-Range"])
        assert int(asks[3]) == s["size"]
        if asks[1]:
            start, end = int(asks[1]), int(asks[2])
            assert end - start + 1 == len(body) and (end + 1 == s["size"] or len(body) % PIECE == 0)
            if start != len(s["data"]):
                raise Refused(400, "badRequest", "Invalid request. The number of bytes uploaded is required to be equal or greater than 262144")
            if fake.garble:
                fake.garble -= 1
                body = bytes([body[0] ^ 1]) + body[1:]
            s["data"] += body
        else:
            assert not body
        if len(s["data"]) < s["size"]:
            return 308, b"", {"Range": f"bytes=0-{len(s['data']) - 1}"} if s["data"] else {}
        if not s.get("done"):
            about = s["about"]
            fake.add(about["name"], s["data"], about["parents"][0], about.get("mimeType"), id=about["id"], appProperties=about.get("appProperties"), modifiedTime=about.get("modifiedTime") or "2026-05-01T09:00:00.000Z")
            s["done"] = about["id"]
        return 200, only(fake.about(fake.files[s["done"]]), fields(s["fields"])), {}
