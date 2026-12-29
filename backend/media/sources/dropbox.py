"""Dropbox. Files come exactly as they were put there, with their dates and places.

https://docs.dropboxapi.com/dropbox-api/docs/oauth and https://docs.dropboxapi.com/dropbox-api/api-reference
"""
import hashlib
import json
import re
from datetime import datetime
from pathlib import PurePosixPath

from .. import files, stop
from ..auth import UserError
from ..importer import SKIP_DIRS
from ..models import Source
from .cloud import Cloud, CloudError, File

# Dropbox adds up files in blocks of exactly this size.
BLOCK = 4 << 20
LIBRARIES = (".photoslibrary", ".lrlibrary", ".lrdata")


class Dropbox(Cloud):
    id, name = Source.DROPBOX, "Dropbox"
    authorize = "https://www.dropbox.com/oauth2/authorize"
    token = "https://api.dropboxapi.com/oauth2/token"
    api = "https://api.dropboxapi.com/2/"
    content = "https://content.dropboxapi.com/2/files/download"
    scopes = ["account_info.read", "files.metadata.read", "files.content.read"]
    extras = {"token_access_type": "offline"}

    def call(self, path, body=None):
        return json.loads(self.ask(self.api + path, json.dumps(body).encode(), lambda: {"Content-Type": "application/json"}) or b"null")

    def problem(self, status, answer):
        said = (answer.get("user_message") or {}).get("text", "")
        why = str(answer.get("error_summary", ""))
        if "not_found" in why or "not_folder" in why:
            return "That isn't in Dropbox anymore"
        return said or f"Dropbox said: {why.strip('/. ') or status}"

    def who(self):
        return self.call("users/get_current_account")["email"]

    def revoke(self):
        self.call("auth/token/revoke")

    def entries(self, at, recursive=False):
        page = self.call("files/list_folder", {"path": at, "recursive": recursive, "include_non_downloadable_files": False, "limit": 2000})
        yield from page["entries"]
        while page["has_more"]:
            page = self.call("files/list_folder/continue", {"cursor": page["cursor"]})
            yield from page["entries"]

    def browse(self, at):
        self.place(at)
        here = [e for e in self.entries(at) if not e["name"].startswith(".") and not e["name"].endswith(LIBRARIES)]
        folders = [{"id": e["id"], "name": e["name"]} for e in here if e[".tag"] == "folder"]
        photos = sum(e[".tag"] == "file" and bool(files.kind_of(e["name"])) for e in here)
        return {"folders": sorted(folders, key=lambda f: f["name"].lower()), "photos": photos}

    def place(self, at):
        # A folder is remembered by its ID, so it's still found after it's renamed or moved.
        if at and not re.fullmatch(r"id:[\w-]+", at):
            raise UserError("Unknown folder")

    def check(self, location):
        super().check(location)
        self.place(location)

    def files(self, location):
        top = self.call("files/get_metadata", {"path": location})
        if top[".tag"] != "folder":
            raise CloudError("That isn't a folder")
        entries = {e["path_lower"]: e for e in self.entries(location, recursive=True) if e[".tag"] != "deleted"}
        for path, e in entries.items():
            path = PurePosixPath(path)
            # The way there from the folder. `path_display` may have the wrong capitals, but every name is right.
            folders = [entries.get(str(p), {}).get("name", p.name) for p in path.parents if p.is_relative_to(top["path_lower"]) and str(p) != top["path_lower"]]
            if e[".tag"] == "file" and not e["name"].startswith(".") and not any(skipped(f) for f in folders):
                when = datetime.fromisoformat(e["client_modified"]).timestamp()
                yield File(e["id"], path.with_name(e["name"]), e["size"], when, e["rev"], e.get("content_hash", ""))

    def address(self, file):
        # Asking for the version keeps a file that's changed meanwhile from arriving half old and half new.
        return self.content, {"Dropbox-API-Arg": json.dumps({"path": f"rev:{file.rev}"})}

    def digest(self, path):
        whole = hashlib.sha256()
        with open(path, "rb") as f:
            while b := f.read(BLOCK):
                whole.update(hashlib.sha256(b).digest())
                stop.check()
        return whole.hexdigest()


def skipped(folder):
    """Hidden, made by this app or a photo library, the same as for a folder on this computer."""
    return folder.startswith(".") or folder in SKIP_DIRS or folder.endswith(LIBRARIES)
