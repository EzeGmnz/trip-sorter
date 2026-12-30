"""Stands in for Google's sign-in and its Photos Picker over real HTTP, so dropped connections are real ones too.

Follows https://developers.google.com/photos/picker and https://developers.google.com/identity/protocols/oauth2/native-app as they were on 30 December 2026.
Anything they don't describe is refused, like asking for the rest of a file, so a test fails when the app counts on it.
"""
import base64
import hashlib
import json
import re
import secrets
import socket
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock
from urllib.parse import parse_qsl, urlencode, urlsplit

SCOPE = "https://www.googleapis.com/auth/photospicker.mediaitems.readonly"
UPLOADING = "https://www.googleapis.com/auth/photoslibrary.appendonly"


def stamp(at):
    # With nanoseconds, as Google writes it.
    return datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.123456789Z")


class FakePicker(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port=0):
        super().__init__(("127.0.0.1", port), Handler)
        self.calls, self.codes, self.refresh, self.access, self.sessions, self.library, self.at = [], {}, {}, {}, {}, {}, {}
        # What goes wrong next: {"sessions": [500, ...]}, and after how many bytes a download is cut off.
        self.fail, self.cut = {}, []
        # After how many bytes a download goes quiet, what to tell then, and what to wait for.
        self.hang = None
        self.enabled, self.scopes, self.page, self.sized, self.chunked, self.moved = True, None, 2, True, False, ""
        self.stop_waiting, self.lives = False, 3600
        threading.Thread(target=self.serve_forever, args=(0.01,), daemon=True).start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_port}"

    def close(self):
        self.shutdown()
        self.server_close()

    def pretend(self):
        """Send the app here instead of to Google."""
        return mock.patch.multiple("media.sources.picker.GooglePhotos", authorize=f"{self.url}/o/oauth2/v2/auth", token=f"{self.url}/token", revoking=f"{self.url}/revoke",
                                   api=f"{self.url}/v1/", keeps=re.compile(re.escape(f"{self.url}/file/")), opens=re.compile(re.escape(f"{self.url}/picker/")))

    def add(self, name, data, taken=1777626000, kind="PHOTO", mime="image/jpeg", status="READY", id=None):
        """Something in the library. `data` is what Google would hand over."""
        id = id or f"item-{len(self.library)}"
        about = {"videoMetadata": {"fps": 30, "processingStatus": status}} if kind == "VIDEO" else {"photoMetadata": {"isoEquivalent": 200}}
        self.library[id] = {"data": data, "json": {"id": id, "createTime": stamp(taken), "type": kind, "mediaFile": {"mimeType": mime, "filename": name, "mediaFileMetadata": {"width": 900, "height": 600, "cameraMake": "TEST", "cameraModel": "TEST CAM", **about}}}}
        return id

    def pick(self, *ids, session=None):
        """The owner chooses these and presses Done. Without any it's all there is."""
        self.sessions[session or list(self.sessions)[-1]]["picked"] = list(ids or self.library)

    def allow(self, challenge, scope):
        code = secrets.token_urlsafe(8)
        self.codes[code] = challenge, scope if self.scopes is None else self.scopes
        return code

    def expire(self):
        self.access.clear()

    def stale(self):
        """The hour of every address is over."""
        self.at.clear()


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

    def handle(self):
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError):
            # The app stopped listening, like when it closes.
            pass

    def refuse(self, status, code, message, **details):
        self.answer(status, {"error": {"code": status, "message": message, "status": code, **({"details": [{"@type": "type.googleapis.com/google.rpc.ErrorInfo", **details}]} if details else {})}})

    def do_GET(self):
        at = urlsplit(self.path)
        if at.path == "/o/oauth2/v2/auth":
            return self.consent(dict(parse_qsl(at.query)))
        if at.path.startswith("/picker/"):
            return self.choosing(at.path.split("/")[2])
        if at.path.startswith("/file/"):
            return self.download(at.path.removeprefix("/file/"))
        self.endpoint("GET", at)

    def do_POST(self):
        at = urlsplit(self.path)
        if at.path in ("/token", "/revoke"):
            form = dict(parse_qsl(self.rfile.read(int(self.headers["Content-Length"])).decode()))
            return self.trade(form) if at.path == "/token" else self.revoke(form)
        self.endpoint("POST", at)

    def do_DELETE(self):
        self.endpoint("DELETE", urlsplit(self.path))

    def do_PATCH(self):
        self.endpoint("PATCH", urlsplit(self.path))

    # Signing in

    def consent(self, q):
        assert q["code_challenge_method"] == "S256" and q["access_type"] == "offline" and q["prompt"] == "consent" and q["response_type"] == "code"
        # Google says that this doesn't work for desktop apps.
        assert "include_granted_scopes" not in q
        assert re.fullmatch(r"http://127\.0\.0\.1:\d+/.*", q["redirect_uri"])
        back = {"state": q["state"], "code": self.server.allow(q["code_challenge"], q["scope"]), "scope": q["scope"]}
        page = "<title>Google stand-in</title><h1>Trip Sorter wants to see the photos you choose</h1>" + "".join(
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
        self.server.refresh.clear()
        self.server.access.clear()
        self.answer(200, {})

    # The Picker

    def allowed(self):
        refresh = self.server.access.get(self.headers.get("Authorization", "").removeprefix("Bearer "))
        return SCOPE in self.server.refresh.get(refresh, "").split()

    def failing(self, name):
        if self.server.fail.get(name):
            status = self.server.fail[name].pop(0)
            self.refuse(status, {429: "RESOURCE_EXHAUSTED"}.get(status, "INTERNAL"), "Trouble")
            return True

    def endpoint(self, method, at):
        fake, (name, _, id), q = self.server, at.path.removeprefix("/v1/").partition("/"), dict(parse_qsl(at.query))
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        fake.calls.append(f"{method} {name}")
        if (method, name, bool(id)) not in {("POST", "sessions", False), ("GET", "sessions", True), ("DELETE", "sessions", True), ("GET", "mediaItems", False)}:
            return self.refuse(404, "UNIMPLEMENTED", f"The Picker has no {method} {at.path}")
        assert not body or method == "POST"
        if not self.allowed():
            return self.refuse(401, "UNAUTHENTICATED", "Request had invalid authentication credentials.")
        if not fake.enabled:
            return self.refuse(403, "PERMISSION_DENIED", "Google Photos Picker API has not been used in project 1 before or it is disabled.", reason="SERVICE_DISABLED", domain="googleapis.com")
        if self.failing(name):
            return
        if method == "POST":
            assert set(json.loads(body)) <= {"pickingConfig"}
            id = secrets.token_hex(8)
            fake.sessions[id] = {"picked": None, "until": time.time() + fake.lives}
            return self.answer(200, self.session(id))
        id = id or q["sessionId"]
        s = fake.sessions.get(id)
        if not s:
            return self.refuse(404, "NOT_FOUND", "Session does not exist.")
        if method == "DELETE":
            del fake.sessions[id]
            return self.answer(200, {})
        if time.time() > s["until"]:
            return self.refuse(403, "PERMISSION_DENIED", "Access to the session has expired.")
        if name == "sessions":
            return self.answer(200, self.session(id))
        assert set(q) <= {"sessionId", "pageSize", "pageToken"} and 0 < int(q["pageSize"]) <= 100
        if s["picked"] is None:
            return self.refuse(400, "FAILED_PRECONDITION", "The user has not finished picking.")
        start = int(q.get("pageToken") or 0)
        out = []
        for i in s["picked"][start:start + fake.page]:
            key = secrets.token_hex(8)
            fake.at[key] = i
            item = json.loads(json.dumps(fake.library[i]["json"]))
            item["mediaFile"]["baseUrl"] = f"{fake.url}/file/{key}"
            out.append(item)
        self.answer(200, {"mediaItems": out, **({"nextPageToken": str(start + fake.page)} if start + fake.page < len(s["picked"]) else {})})

    def session(self, id):
        s = self.server.sessions[id]
        done = s["picked"] is not None
        return {"id": id, "pickerUri": f"{self.server.url}/picker/{id}", "expireTime": stamp(s["until"]), "pickingConfig": {"maxItemCount": "2000"},
                **({"mediaItemsSet": True} if done else {"pollingConfig": {"pollInterval": "3.5s", "timeoutIn": "0s" if self.server.stop_waiting else "1800s"}})}

    def choosing(self, id):
        """Google's own page, for looking at the app by hand: opening it chooses everything."""
        self.server.pick(session=id)
        self.answer(200, b"<title>Google Photos stand-in</title><h1>Done. You can go back to Trip Sorter.</h1><script>window.close()</script>", {"Content-Type": "text/html"})

    def download(self, what):
        fake, (key, _, how) = self.server, what.partition("=")
        fake.calls.append("file")
        # Nothing says that a part of a file can be asked for.
        assert self.headers.get("Range") is None and how in ("d", "dv")
        if not self.allowed():
            return self.answer(401, b"<html>", {"Content-Type": "text/html"})
        if key not in fake.at:
            return self.answer(403, b"<html>", {"Content-Type": "text/html"})
        if self.failing("file"):
            return
        if fake.moved:
            to, fake.moved = fake.moved, ""
            return self.answer(302, b"", {"Location": f"{to}{self.path}"})
        found = fake.library[fake.at[key]]
        # `=d` of a video is only a picture of it.
        data = found["data"] if (how == "dv") == (found["json"]["type"] == "VIDEO") else b"a still"
        self.send_response(200)
        if fake.chunked:
            self.send_header("Transfer-Encoding", "chunked")
        elif fake.sized:
            self.send_header("Content-Length", str(len(data)))
        else:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        if fake.hang and len(data) > fake.hang[0]:
            size, hanging, done = fake.hang
            self.wfile.write(data[:size])
            self.wfile.flush()
            hanging.set()
            done.wait(60)
            self.close_connection = True
        elif fake.cut:
            n = fake.cut.pop(0)
            self.wfile.write(b"%x\r\n%s" % (len(data), data[:n]) if fake.chunked else data[:n])
            self.wfile.flush()
            self.close_connection = True
            self.connection.shutdown(socket.SHUT_RDWR)
        else:
            self.wfile.write(b"%x\r\n%s\r\n0\r\n\r\n" % (len(data), data) if fake.chunked else data)
