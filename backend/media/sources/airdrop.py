"""Photos that came by AirDrop. A Mac app can send with AirDrop but not receive, so this looks in the folder where macOS puts them.

The owner says which folder that is, usually Downloads, and what to add from it. The files there are only ever read: the trip gets
its own checked copies, because people empty that folder. Only files that macOS marked as coming from AirDrop are offered.

Good to know:
- macOS marks what AirDrop brought with `sharingd` in `com.apple.quarantine`.
"""
import ctypes
import math
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path

from .. import files, formats, importer, pairs, titles
from ..auth import UserError
from ..google import load, store
from ..models import Media, Source
from .base import Kind

# Files that arrived this close together, in seconds, are one delivery.
APART = 600
AGENT = "sharingd"


class AirDrop(Kind):
    id, name, choose, nearby, phone = Source.AIRDROP, "AirDrop", "arrived", True, True

    @property
    def folder(self):
        return (load("airdrop.json") or {}).get("folder", "")

    def use(self, folder):
        folder = Path(folder) if folder else Path.home() / "Downloads"
        if not folder.is_dir():
            raise UserError("That folder isn't available")
        store("airdrop.json", {"folder": str(folder)})

    def check(self, location):
        if not location or location != self.folder:
            raise UserError("Choose the folder where AirDrop saves files first")
        if not Path(location).is_dir():
            raise UserError("That folder isn't available")

    def arrived(self, folder):
        """Every photo and video from AirDrop, as (when it arrived, file, files that belong to it)."""
        when = {}
        try:
            there = sorted(Path(folder).iterdir())
        except PermissionError:
            raise UserError("macOS doesn't let Trip Sorter look in that folder. Allow it in System Settings, under Privacy & Security, Files & Folders.")
        for p in there:
            at = None if p.name.startswith(".") else received(p)
            if at:
                when.update({f: at for f in (importer.visible_files(p) if p.is_dir() else [p])})
        # People send each other documents too, and those have nothing to do with a trip.
        return [(when[p], p, companions) for p, companions in pairs.together(when) if formats.accept(p.name, formats.head(p))[0] and not titles.is_title(p)]

    def new(self, trip):
        """Deliveries with something that isn't in a trip yet, the latest first."""
        if not self.folder or not Path(self.folder).is_dir():
            return []
        found = [(at, p, p.stat().st_size) for at, p, _ in self.arrived(self.folder)]
        added = set(Media.objects.filter(source__kind=self.id).values_list("origin", "size"))
        sums = {}
        for size, sha in trip.media.filter(size__in={size for *_, size in found}).values_list("size", "sha256"):
            sums.setdefault(size, set()).add(sha)
        new = sorted((at, p) for at, p, size in found if (str(p), size) not in added and not (size in sums and files.hash_file(p) in sums[size]))
        deliveries = []
        for at, _ in new:
            if deliveries and at - deliveries[-1]["to"] <= APART:
                deliveries[-1]["to"] = at
                deliveries[-1]["count"] += 1
            else:
                deliveries.append({"from": at, "to": at, "count": 1})
        return [{**d, "at": datetime.fromtimestamp(d["to"]).isoformat()} for d in reversed(deliveries)]

    def items(self, source):
        start, end = source.only or (0, math.inf)
        out = []
        for at, p, companions in self.arrived(source.location):
            if start <= at <= end:
                st = p.stat()
                out.append(importer.Item(p.name, str(p), lambda p=p: open(p, "rb"), st.st_mtime, companions, path=p, size=st.st_size))
        return nullcontext(out)


def received(path):
    """When a file arrived by AirDrop, or nothing if it came some other way. macOS notes it as "flags;time in hex;program;id"."""
    try:
        parts = note(path, "com.apple.quarantine").decode().split(";")
        return int(parts[1], 16) if len(parts) > 2 and parts[2] == AGENT else None
    except (UnicodeDecodeError, ValueError):
        return None


def note(path, name):
    """One of the notes macOS keeps with a file, as it is. Empty when there's none, and anywhere else."""
    try:
        read = ctypes.CDLL(None, use_errno=True).getxattr
        found = ctypes.create_string_buffer(1 << 14)
        size = read(str(path).encode(), name.encode(), found, len(found), 0, 0)
        return found.raw[:size] if size > 0 else b""
    except AttributeError:
        return b""
