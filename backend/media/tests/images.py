"""Small disk images that stand in for external drives. Only on a Mac, and only under /tmp/ts-archive, where nothing else is touched."""
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock, skipUnless

from media import archive, system
from media.system import mac

from .base import SorterTest

ROOT = Path("/private/tmp/ts-archive")
ON_A_MAC = skipUnless(sys.platform == "darwin" and system.MAC, "Needs hdiutil, which only a Mac has")
FORMATS = {"apfs": "APFS", "exfat": "ExFAT", "msdos": "MS-DOS FAT32"}


def hdiutil(*args):
    r = subprocess.run(["hdiutil", *map(str, args)], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"hdiutil {args[0]}: {r.stderr.strip()}")
    return r.stdout


class Image:
    """A drive that can be plugged in and pulled out."""
    def __init__(self, folder, name, kind="apfs", size="80m", at=None):
        self.file, self.name = folder / f"{name}-{kind}-{len(list(folder.iterdir()))}", name
        # Next to the others, like in /Volumes.
        self.at = folder / "volumes" / (at or name)
        made = hdiutil("create", "-size", size, "-fs", FORMATS[kind], "-volname", name, "-type", "SPARSE", self.file)
        self.file, self.device = Path(made.strip().removeprefix("created: ")), None

    def plug_in(self, *options, at=None):
        self.at = self.at.with_name(at) if at else self.at
        self.at.mkdir(parents=True, exist_ok=True)
        out = hdiutil("attach", "-nobrowse", "-mountpoint", self.at, *options, self.file)
        self.device = out.split()[0]
        return self

    def pull_out(self):
        """Without ejecting it first."""
        for left in reversed(range(20)) if self.device else ():
            try:
                hdiutil("detach", "-force", self.device)
                break
            except RuntimeError:
                # On a busy Mac, macOS itself can still be looking at it, and it would stay attached for good.
                if not left:
                    raise
                time.sleep(.5)
        self.device = None

    def damage(self, data):
        """The disk itself loses some bytes in the middle of what a file has, without this Mac writing anything there."""
        with open(self.file, "r+b") as raw:
            whole = raw.read()
            spots = [at for off in range(4096, len(data) - 64, 40_000) if (at := whole.find(data[off:off + 64])) > 0]
            assert spots, "The file isn't in the image"
            for at in spots:
                raw.seek(at)
                raw.write(b"\0" * 64)
            raw.flush()
            os.fsync(raw.fileno())

    def files(self):
        """{path: contents} of everything on it, but not what the system keeps there."""
        return {p.relative_to(self.at).as_posix(): p.read_bytes() for p in self.at.rglob("*") if p.is_file() and not p.relative_to(self.at).parts[0].startswith((".fsev", ".Spot", ".Trash"))}


@ON_A_MAC
class DriveTest(SorterTest):
    """One drive is made for all tests and emptied after each. `drive()` makes more."""
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ROOT.mkdir(exist_ok=True)
        cls.images = Path(tempfile.mkdtemp(prefix="test-", dir=ROOT))
        cls.addClassCleanup(shutil.rmtree, cls.images, ignore_errors=True)
        cls.disk = Image(cls.images, "Old photos").plug_in()
        # The only thing that makes the app take a disk image for a drive.
        for what, value in (("VOLUMES", cls.images / "volumes"), ("IMAGES", True)):
            p = mock.patch.object(mac, what, value)
            p.start()
            cls.addClassCleanup(p.stop)
        cls.addClassCleanup(lambda: cls.disk.pull_out())

    def setUp(self):
        super().setUp()
        self.addCleanup(self.empty)
        # Asking macOS takes long, so what it says is only asked again when a test plugs something in or out. The app always asks.
        real, known = system.externals, {}

        def externals(quick=False):
            key = tuple((p, p.stat().st_dev, p.stat().st_birthtime) for p in sorted(mac.VOLUMES.iterdir()) if os.path.ismount(p))
            if key not in known:
                known[key] = real()
            return known[key]
        self.asked_again = known.clear
        # These drives are smaller than what usually stays free.
        for owner, what, value in ((system, "externals", externals), (archive, "SPARE", 1 << 20)):
            p = mock.patch.object(owner, what, value)
            p.start()
            self.addCleanup(p.stop)

    def empty(self):
        for p in self.disk.at.iterdir() if self.disk.device else ():
            if not p.name.startswith((".fsev", ".Spot", ".Trash")):
                shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink()

    def drive(self, name="Another", kind="apfs", **more):
        image = Image(self.images, name, kind, **more)
        self.addCleanup(image.pull_out)
        return image.plug_in()

    def id_of(self, image=None):
        return next(d["id"] for d in system.externals() if d["path"] == str((image or self.disk).at))
