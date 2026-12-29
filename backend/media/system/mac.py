"""The Mac's side of `system`, using the programs that come with macOS."""
import ctypes
import fcntl
import os
import plistlib
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from xml.parsers.expat import ExpatError

PROMPTS = {
    "folder": 'folder with prompt "Choose a folder of photos"',
    "zip": 'file of type {"zip"} with prompt "Choose a Google Takeout zip"',
    "look": 'file of type {"cube"} with prompt "Choose a look, a file that ends in .cube"',
    "looks": 'folder with prompt "Choose a folder of looks"',
    "google": 'file of type {"json"} with prompt "Choose the file you downloaded from Google"',
    "archive": 'folder with prompt "Choose a folder on the drive"',
}
# Where disks show up, and whether a disk image counts as a drive. Only the tests change these, by replacing them here: no setting or address does.
VOLUMES, IMAGES = Path("/Volumes"), False
# The disks that were there when `externals` last looked, and what it found.
last = (None, [])


def clone(src, dst):
    return not subprocess.run(["cp", "-cp", str(src), str(dst)], capture_output=True).returncode


def rename_new(src, dst):
    c = ctypes.CDLL(None, use_errno=True)
    # The 4 is RENAME_EXCL.
    if c.renamex_np(os.fsencode(src), os.fsencode(dst), 4):
        raise OSError(ctypes.get_errno(), os.strerror(ctypes.get_errno()), str(dst))


def choose(what):
    """Open the Mac's own file picker. Returns an empty string if it's cancelled."""
    r = subprocess.run(["osascript", "-e", "activate", "-e", f"POSIX path of (choose {PROMPTS[what]})"], capture_output=True, text=True)
    return r.stdout.strip().rstrip("/")


def may_import(path):
    return True


def drives():
    return list(Path("/Volumes").iterdir())


# The one volume of the startup disk that people's files are on. Others in the Mac can be a card in its slot, which also says it's internal.
OWN = "/System/Volumes/Data"


@lru_cache(1)
def own_disk():
    """The number of that volume, or None if the Mac started from another disk or doesn't say."""
    r = subprocess.run(["diskutil", "info", "-plist", OWN], capture_output=True)
    try:
        about = plistlib.loads(r.stdout)
        if about["Internal"] is True and about["RemovableMediaOrExternalDevice"] is False and about["MountPoint"] == OWN and about["BusProtocol"] != "Disk Image":
            return os.stat(OWN).st_dev
    except (plistlib.InvalidFileException, KeyError, ValueError, OSError):
        pass
    return None


def on_own_disk(path):
    disk = own_disk()
    try:
        return disk is not None and os.lstat(path).st_dev == disk
    except OSError:
        return False


def address():
    for card in ("en0", "en1"):
        out = subprocess.run(["ipconfig", "getifaddr", card], capture_output=True, text=True).stdout.strip()
        if out:
            return f"http://{out}:3000"
    return "http://localhost:3000"


def open_page(url):
    subprocess.run(["open", url], check=True)


def owner_name():
    full = subprocess.run(["id", "-F"], capture_output=True, text=True).stdout.split()
    return full[0] if full else "Owner"


def ask(*command):
    """What one of the Mac's programs says, or None if it doesn't."""
    try:
        return plistlib.loads(subprocess.run(command, capture_output=True, timeout=30).stdout)
    except (OSError, ValueError, ExpatError, plistlib.InvalidFileException, subprocess.TimeoutExpired):
        return None


def externals(quick=False):
    """Every disk in /Volumes, as {"id", "name", "path", "format", "disks", "writable", "inside", "image", "backup"}.

    `id` is the volume's own and stays when it's renamed. `disks` are the devices it's on, `inside` means built into this Mac, and `backup` whether
    Time Machine uses it, or None when that isn't known. `drives.why_not` says what that means.
    """
    global last
    there = {p: (st.st_dev, st.st_birthtime) for p in sorted(VOLUMES.iterdir()) if not p.is_symlink() and os.path.ismount(p) and (st := p.stat())}
    # What macOS couldn't say yet, right after a drive was plugged in, is asked again.
    if not quick or last[0] != there or any(d["backup"] is None for d in last[1]):
        with ThreadPoolExecutor(8) as pool:
            backups = pool.submit(ask, "tmutil", "destinationinfo", "-X")
            last = there, [d for d in pool.map(lambda p: about(p, backups), there) if d]
    return last[1]


def about(path, backups):
    info = ask("diskutil", "info", "-plist", str(path)) or {}
    if info.get("MountPoint") != str(path):
        # A folder on a network, or it was taken out just now.
        return None
    stores, targets = [s.get("APFSPhysicalStore", "") for s in info.get("APFSPhysicalStores", [])], backups.result()
    backup = None if targets is None else any(t.get("MountPoint") == str(path) for t in targets.get("Destinations", []))
    if not backup and info.get("FilesystemType") == "apfs":
        # Also one that another Mac backs up to.
        roles = role_of(info)
        backup = None if roles is None else "Backup" in roles or backup
    return {"id": info.get("VolumeUUID", ""), "name": info.get("VolumeName") or path.name, "path": str(path), "format": info.get("FilesystemType", ""),
            "disks": sorted({re.match(r"(disk\d+)?", s)[0] for s in stores or [info.get("ParentWholeDisk", "")]}), "writable": bool(info.get("WritableVolume")),
            "inside": bool(info.get("Internal")) and not info.get("RemovableMedia"), "image": info.get("BusProtocol") == "Disk Image" and not IMAGES,
            "backup": True if (path / "Backups.backupdb").exists() else backup}


def role_of(info):
    """What an APFS volume is for, as a list, or None when macOS doesn't say. It can't for a moment while any disk comes or goes, so it's asked a few times."""
    for wait in (0, .3, 1):
        time.sleep(wait)
        found = ask("diskutil", "apfs", "list", "-plist", info.get("APFSContainerReference", "")) or {}
        for v in (v for c in found.get("Containers", []) for v in c["Volumes"] if v["DeviceIdentifier"] == info["DeviceIdentifier"]):
            return v["Roles"]
    return None


def reveal(path):
    # Only shown, never opened, whatever it is.
    subprocess.run(["open", "-R", str(path)], check=True)


def past_cache(f):
    fcntl.fcntl(f, fcntl.F_NOCACHE, 1)


def settle(f):
    try:
        fcntl.fcntl(f, fcntl.F_FULLFSYNC)
    except OSError:
        os.fsync(f.fileno())
