"""The Mac's side of `system`, using the programs that come with macOS."""
import ctypes
import os
import plistlib
import subprocess
from functools import lru_cache
from pathlib import Path

PROMPTS = {
    "folder": 'folder with prompt "Choose a folder of photos"',
    "zip": 'file of type {"zip"} with prompt "Choose a Google Takeout zip"',
    "look": 'file of type {"cube"} with prompt "Choose a look, a file that ends in .cube"',
    "looks": 'folder with prompt "Choose a folder of looks"',
    "google": 'file of type {"json"} with prompt "Choose the file you downloaded from Google"',
}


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
