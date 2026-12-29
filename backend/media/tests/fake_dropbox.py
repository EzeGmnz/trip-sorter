"""Stands in for Dropbox over real HTTP, so dropped connections and partial downloads are real ones too.

Follows https://docs.dropboxapi.com. Anything a read-only app has no business asking for isn't here, and fails the test.
"""
import base64
import hashlib
import json
import secrets
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import PurePosixPath
from unittest import mock
from urllib.parse import parse_qs, urlencode, urlsplit

READS = {"files/list_folder", "files/list_folder/continue", "files/get_metadata", "files/download", "users/get_current_account", "auth/token/revoke"}


def content_hash(data):
    return hashlib.sha256(b"".join(hashlib.sha256(data[i:i + (4 << 20)]).digest() for i in range(0, len(data), 4 << 20))).hexdigest()


class FakeDropbox(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port=0):
        super().__init__(("127.0.0.1", port), Handler)
        self.entries, self.calls, self.ranges, self.codes, self.refresh, self.access = {}, [], [], {}, {}, {}
        # What goes wrong next: {"files/download": [500, 429, ...]}, and after how many bytes a download is cut off.
        self.fail, self.cut, self.page = {}, [], 2
        # After how many bytes a download goes quiet, what to tell then, and what to wait for.
        self.hang = None
        self.ignore_ranges, self.garble, self.scopes, self.email = False, 0, None, "sam@example.com"
        self.add("/")
        threading.Thread(target=self.serve_forever, args=(0.01,), daemon=True).start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_port}"

    def close(self):
        self.shutdown()
        self.server_close()

    def pretend(self):
        """Send the app here instead of to Dropbox."""
        return mock.patch.multiple("media.sources.dropbox.Dropbox", authorize=f"{self.url}/oauth2/authorize", token=f"{self.url}/oauth2/token",
                                   api=f"{self.url}/2/", content=f"{self.url}/2/files/download")

    def add(self, path, data=None, modified="2026-05-01T09:00:00Z"):
        """A file, or a folder without data. The folders around it are made too."""
        path = PurePosixPath(path)
        for p in reversed(path.parents):
            if str(p) not in ("/", str(path)) and str(p).lower() not in self.entries:
                self.add(p)
        key, old = str(path).lower(), self.entries.get(str(path).lower())
        meta = {".tag": "folder", "name": path.name, "id": old["id"] if old else f"id:{len(self.entries):022}", "path_lower": key, "path_display": key}
        if data is not None:
            meta |= {".tag": "file", "rev": secrets.token_hex(8), "size": len(data), "client_modified": modified, "server_modified": modified,
                     "is_downloadable": True, "content_hash": content_hash(data), "data": data}
        self.entries[key] = meta
        return meta

    def find(self, path):
        if path == "":
            return self.entries["/"]
        return next((e for k, e in self.entries.items() if path.lower() == k or path in (e["id"], f"rev:{e.get('rev')}")), None)

    def allow(self, challenge, scope):
        code = secrets.token_urlsafe(8)
        self.codes[code] = challenge, scope if self.scopes is None else self.scopes
        return code

    def expire(self):
        self.access.clear()

    def revoke(self):
        self.access.clear()
        self.refresh.clear()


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

    def do_GET(self):
        fake, at = self.server, urlsplit(self.path)
        if at.path == "/oauth2/authorize":
            q = {k: v[0] for k, v in parse_qs(at.query).items()}
            assert q["code_challenge_method"] == "S256" and q["token_access_type"] == "offline"
            answer = {"state": q["state"], "code": fake.allow(q["code_challenge"], q["scope"])}
            page = "<title>Dropbox stand-in</title><h1>Trip Sorter would like to read your files</h1>" + "".join(
                f'<p><a href="{q["redirect_uri"]}?{urlencode(a)}">{text}</a>' for text, a in (("Allow", answer), ("Cancel", {"state": q["state"], "error": "access_denied"})))
            return self.answer(200, page.encode(), {"Content-Type": "text/html"})
        self.endpoint()

    def do_POST(self):
        if self.path == "/oauth2/token":
            return self.sign_in({k: v[0] for k, v in parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode()).items()})
        self.endpoint()

    def sign_in(self, form):
        fake = self.server
        fake.calls.append(f"token:{form['grant_type']}")
        assert "client_secret" not in form and form["client_id"]
        if form["grant_type"] == "authorization_code":
            challenge, scope = fake.codes.pop(form["code"], ("", ""))
            proof = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).rstrip(b"=").decode()
            if proof != challenge:
                return self.answer(400, {"error": "invalid_grant"})
            refresh = secrets.token_urlsafe(16)
            fake.refresh[refresh] = scope
        else:
            refresh = form["refresh_token"]
            if refresh not in fake.refresh:
                return self.answer(400, {"error": "invalid_grant", "error_description": "refresh token is invalid or revoked"})
        access = "sl." + secrets.token_urlsafe(16)
        fake.access[access] = refresh
        got = {"access_token": access, "expires_in": 14400, "token_type": "bearer", "scope": fake.refresh[refresh]}
        self.answer(200, got | ({"refresh_token": refresh} if form["grant_type"] == "authorization_code" else {}))

    def endpoint(self):
        fake, name = self.server, urlsplit(self.path).path.removeprefix("/2/")
        fake.calls.append(name)
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if name not in READS:
            return self.answer(400, {"error_summary": f"a read-only app asked for {name}"})
        if self.headers.get("Authorization", "").removeprefix("Bearer ") not in fake.access:
            return self.answer(401, {"error_summary": "expired_access_token/..", "error": {".tag": "expired_access_token"}})
        if fake.fail.get(name):
            status = fake.fail[name].pop(0)
            return self.answer(status, {"error_summary": "trouble/.."}, {429: {"Retry-After": "7"}, 302: {"Location": f"{fake.url}/2/elsewhere"}}.get(status, {}))
        if name == "files/download":
            return self.download()
        assert self.headers["Content-Type"] == "application/json"
        self.answer(*getattr(self, name.replace("/", "_"))(json.loads(body)))

    def users_get_current_account(self, _):
        return 200, {"account_id": "dbid:1", "email": self.server.email}

    def auth_token_revoke(self, _):
        self.server.revoke()
        return 200, b"null"

    def files_get_metadata(self, arg):
        found = self.server.find(arg["path"])
        return (200, clean(found)) if found else (409, {"error_summary": "path/not_found/.", "error": {".tag": "path"}})

    def files_list_folder(self, arg):
        top = self.server.find(arg["path"])
        if not top:
            return 409, {"error_summary": "path/not_found/.", "error": {".tag": "path"}}
        inside = [e for k, e in self.server.entries.items() if k != "/" and (PurePosixPath(top["path_lower"]) in PurePosixPath(k).parents if arg.get("recursive") else str(PurePosixPath(k).parent) == top["path_lower"])]
        return self.pages(inside, 0)

    def files_list_folder_continue(self, arg):
        at, ids = json.loads(base64.b64decode(arg["cursor"]))
        return self.pages([self.server.find(i) for i in ids], at)

    def pages(self, entries, at):
        end = at + self.server.page
        cursor = base64.b64encode(json.dumps([end, [e["id"] for e in entries]]).encode()).decode()
        return 200, {"entries": [clean(e) for e in entries[at:end]], "cursor": cursor, "has_more": end < len(entries)}

    def download(self):
        fake, arg = self.server, json.loads(self.headers["Dropbox-API-Arg"])
        assert self.headers.get("Content-Type") in (None, "application/octet-stream")
        found = fake.find(arg["path"])
        if not found:
            return self.answer(409, {"error_summary": "path/not_found/..", "error": {".tag": "path"}})
        data, start = found["data"], 0
        wanted = self.headers.get("Range")
        fake.ranges.append(wanted)
        if wanted and not fake.ignore_ranges:
            start = int(wanted.removeprefix("bytes=").removesuffix("-"))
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


def clean(entry):
    return {k: v for k, v in entry.items() if k != "data"}
