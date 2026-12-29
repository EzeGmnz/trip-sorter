import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

from django.core.management.base import BaseCommand
from pillow_heif import from_pillow

from media.tests.base import exif_for, picture, write_jpeg, write_nef


class Command(BaseCommand):
    help = "Writes generated photos to an empty folder, to try importing without anyone's own."

    def add_arguments(self, parser):
        parser.add_argument("folder", type=Path)

    def handle(self, folder, **options):
        if folder.exists() and any(p for p in folder.iterdir() if not p.name.startswith(".")):
            self.stderr.write("That folder isn't empty, so nothing was written")
            return
        start = datetime(2026, 5, 1, 10)
        for i in range(6):
            write_jpeg(folder / f"P{i:04}.JPG", i, when=start + timedelta(hours=i), gps=i % 2 == 0, orientation=6 if i == 5 else 1)
        for i in range(4):
            write_nef(folder / f"DSC_{i:04}.NEF", 10 + i, (3600, 2400), when=start + timedelta(days=1, hours=i), orientation=1)
        # Three shots of the same thing, seconds apart.
        for i in range(3):
            im = picture(20, blur=i)
            im.save(folder / f"BURST{i}.JPG", quality=92, exif=exif_for(start + timedelta(days=2, seconds=2 * i)))
        from_pillow(picture(30)).save(folder / "IMG_0001.HEIC", exif=exif_for(start + timedelta(days=2, hours=1)).tobytes())
        (folder / "broken.jpg").write_bytes(b"not a photo")
        if shutil.which("ffmpeg"):
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=30:d=4", "-f", "lavfi", "-i", "sine=duration=4", "-pix_fmt", "yuv420p",
                            "-metadata", "creation_time=2026-05-03T12:00:00Z", "-metadata", "location=+10.5-020.25/", str(folder / "MOV_0001.MOV")], check=True)
        self.stdout.write(f"Wrote {sum(1 for _ in folder.iterdir())} files to {folder}")
