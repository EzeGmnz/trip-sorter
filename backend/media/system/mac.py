"""The Mac's side of `system`, using the programs that come with macOS."""
import ctypes
import os
import subprocess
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
