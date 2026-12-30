"""The Mac's side of `system`, using the programs that come with macOS.

Good to know:
- macOS answers from memory even when a file is opened with F_NOCACHE. `past_cache` drops that first and says whether it could. If not,
  `files.hash_on_disk` fails and the file stays. It was tried on APFS, exFAT and FAT.
- fsync on a Mac only hands data to the disk, so a power cut can still lose it. The server waits for the disk itself with every save (`wsgi.py`), and the
  worker once before it says a task is done (`files.settled`).
- A rename isn't even handed over: APFS keeps it in memory for seconds, and fsync on the file or its folder does nothing about that. What SQLite saves after
  it can be on the disk first. `settle` (4 ms) and `in_order` (0.3 ms) both make it go before. Tried on disk images, with a copy of the image as the power cut.
- `VOLUMES` and `IMAGES` let tests use disk images. Only a test can set them: no setting, address or environment variable does.
"""
import ctypes
import fcntl
import os
import plistlib
import re
import secrets
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from xml.parsers.expat import ExpatError

from ..auth import UserError

PROMPTS = {
    "folder": 'folder with prompt "Choose a folder of photos"',
    "zip": 'file of type {"zip"} with prompt "Choose a Google Takeout zip"',
    "look": 'file of type {"cube", "xmp"} with prompt "Choose a look, a file that ends in .cube or .xmp"',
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


def local_name():
    """What this Mac is called on its own Wi-Fi. Unlike its address there, it stays the same."""
    name = subprocess.run(["scutil", "--get", "LocalHostName"], capture_output=True, text=True).stdout.strip().lower()
    return f"{name}.local" if re.fullmatch(r"[a-z0-9-]{1,63}", name) else ""


def certify(name, days):
    """A certificate for a page at this name, and the one a phone has to trust for it. Returns that one, and the page's together with its key.

    The one a phone trusts may only vouch for this name. Its own key signs once, in memory, and is never written anywhere, so nobody can make another.
    """
    def openssl(*args, given=""):
        r = subprocess.run(["/usr/bin/openssl", *args], input=given, capture_output=True, text=True, timeout=30)
        if r.returncode:
            raise OSError(f"openssl: {r.stderr[-300:]}")
        return r.stdout

    root_key, key = (openssl("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-pkeyopt", "ec_param_enc:named_curve") for _ in range(2))
    with tempfile.TemporaryDirectory() as d:
        rules, root_file, asked = (Path(d) / n for n in ("rules", "root.pem", "asked.pem"))
        rules.write_text(f"""[req]
distinguished_name=subject
[subject]
[root]
basicConstraints=critical,CA:TRUE,pathlen:0
keyUsage=critical,keyCertSign
extendedKeyUsage=serverAuth
subjectKeyIdentifier=hash
nameConstraints=critical,permitted;DNS:{name},excluded;IP:0.0.0.0/0.0.0.0,excluded;IP:0:0:0:0:0:0:0:0/0:0:0:0:0:0:0:0
[page]
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature
extendedKeyUsage=serverAuth
subjectAltName=DNS:{name}
authorityKeyIdentifier=keyid
""")
        # Its name says which Mac, because a phone lists it by that. A certificate's name has room for 64 letters.
        root = openssl("req", "-x509", "-new", "-key", "/dev/stdin", "-sha256", "-days", str(days), "-subj", f"/CN=Trip Sorter {name[:50]}", "-config", str(rules), "-extensions", "root", given=root_key)
        root_file.write_text(root)
        asked.write_text(openssl("req", "-new", "-key", "/dev/stdin", "-subj", "/CN=Trip Sorter", "-config", str(rules), given=key))
        page = openssl("x509", "-req", "-in", str(asked), "-CA", str(root_file), "-CAkey", "/dev/stdin", "-set_serial", str(secrets.randbits(120)), "-days", str(days), "-sha256",
                       "-extfile", str(rules), "-extensions", "page", given=root_key)
    return root, page + key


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


# In the order they're tried. The first Lightroom is the one that reads folders by itself, and Classic asks to import.
EDITORS = {"lightroom": ("com.adobe.lightroomCC", "com.adobe.LightroomClassicCC7"), "photoshop": ("com.adobe.Photoshop",)}


def edit(app, path):
    for name in EDITORS[app]:
        if not subprocess.run(["open", "-b", name, str(path)], capture_output=True).returncode:
            return
    raise UserError(f"{app.capitalize()} isn't on this Mac.")


def past_cache(f):
    # From now on macOS doesn't remember what's read here. What it remembered before, it would still answer with.
    fcntl.fcntl(f, fcntl.F_NOCACHE, 1)
    size = os.fstat(f.fileno()).st_size
    return not size or any(forget(f.fileno(), size, wait) for wait in (0, .05, .3))


def forget(fd, size, wait):
    """Let go of what's in memory of a file, once what wasn't written yet is on its disk. Whether nothing of it is in memory after that."""
    time.sleep(wait)
    c, pages = ctypes.CDLL(None, use_errno=True), ctypes.create_string_buffer(size // 4096 + 2)
    c.mmap.restype, c.mmap.argtypes = ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_longlong]
    c.msync.argtypes, c.mincore.argtypes, c.munmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int], [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_char_p], [ctypes.c_void_p, ctypes.c_size_t]
    # The ones are PROT_READ and MAP_SHARED, and the 1 in a page's byte means it's in memory. The msync is MS_SYNC with MS_INVALIDATE.
    at = c.mmap(None, size, 1, 1, fd, 0)
    if at in (None, ctypes.c_void_p(-1).value):
        return False
    try:
        return c.msync(at, size, 0x10 | 0x2) == 0 and c.mincore(at, size, pages) == 0 and not any(b & 1 for b in pages.raw)
    finally:
        c.munmap(at, size)


def settle(f):
    try:
        fcntl.fcntl(f, fcntl.F_FULLFSYNC)
    except OSError:
        os.fsync(f)


def in_order(f):
    try:
        # F_BARRIERFSYNC, which Python has no name for.
        fcntl.fcntl(f, 85)
    except OSError:
        settle(f)


# Photoshop and its beta both go by this name.
PHOTOSHOP = "com.adobe.Photoshop"
WAIT = 180
PROBLEMS = {"-1743": "This Mac doesn't let the app use Photoshop. Open System Settings, Privacy & Security, Automation, and turn on Photoshop for Terminal.",
            "-1728": "Lightroom presets need Photoshop, and it isn't on this Mac.", "-10814": "Lightroom presets need Photoshop, and it isn't on this Mac.",
            "-1712": "Photoshop doesn't answer. Look at it on the Mac: it may be asking something. Then try again.",
            "-600": "Photoshop was closed. Try again.", "-609": "Photoshop was closed. Try again.", "-128": "Photoshop is asking something on the Mac. Answer it, then try again."}


def photoshop(script):
    said = tell_photoshop(f"with timeout of {WAIT} seconds", f'tell application id "{PHOTOSHOP}" to do javascript (item 1 of argv)', "end timeout", given=script)
    return said.strip()


def tell_photoshop(*lines, given=""):
    try:
        r = subprocess.run(["osascript", *(a for l in ("on run argv", *lines, "end run") for a in ("-e", l)), given], capture_output=True, text=True, timeout=WAIT + 60)
    except subprocess.TimeoutExpired:
        raise UserError(PROBLEMS["-1712"]) from None
    if r.returncode:
        # It ends in the number of what went wrong, in brackets. The words before it are in the Mac's language.
        code = re.search(r"\((-?\d+)\)\s*$", r.stderr)
        raise UserError(PROBLEMS.get(code and code[1]) or f"Photoshop couldn't do it. It says: {r.stderr.strip()[-300:]}")
    return r.stdout


def photoshop_runs():
    out = subprocess.run(["ps", "-axo", "pid=,comm="], capture_output=True, text=True).stdout
    return next((int(l.split()[0]) for l in out.splitlines() if re.search(r"/MacOS/Adobe Photoshop[^/]*$", l)), None)


def close_photoshop():
    tell_photoshop(f'tell application id "{PHOTOSHOP}"', "if not frontmost and (count of documents) is 0 then quit", "end tell")
