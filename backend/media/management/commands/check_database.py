from datetime import datetime

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, connection

from media import copies

HELP = """Trip Sorter didn't start, because its list of photos and choices is damaged: {why}.
Your photos aren't touched by this. They're in Photos, Videos and wherever you imported them from.
"""
COPY = """The app has a good copy with everything until {when}. To put it back, in Finder:
1. Make a new folder on your desktop, and move this there. Keep it:
   {file}
   Move these two as well if they're there:
   {file}-wal
   {file}-shm
2. Copy this file. Don't move it, so you still have it if something goes wrong:
   {copy}
3. Paste it in this folder:
   {folder}
4. Give what you pasted this name: {name}
5. Start Trip Sorter again.
What you chose after that time has to be chosen again. What you imported after it is still in the folder of its trip: import its folder Originals again, or Video/Media
for videos. If you moved a photo to the Trash after it, put it back or say no to it again. What the app made in Album and Share after it counts as yours now, so it stays."""
NONE = """The app has no good copy of it. Put an older {file} back, for example with Time Machine, and first remove the two files next to it that end in -wal and -shm.
Keep the damaged one too, in another folder."""


class Command(BaseCommand):
    help = "Says whether the database can be trusted. One that's damaged can open and still miss photos, and then the app wouldn't know which files they use."
    # Django's own open the database too, and fail in words that help nobody.
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument("--copy", action="store_true", help="Also copy it if it's good and an update is about to change it")

    def handle(self, copy=False, **options):
        try:
            with connection.cursor() as c:
                found = c.execute("PRAGMA quick_check(1)").fetchone()[0]
        except DatabaseError as e:
            found = str(e)
        if found != "ok":
            db, good = copies.database(), copies.newest_good()
            raise CommandError(HELP.format(why=found.splitlines()[-1]) + (NONE.format(file=db) if not good else COPY.format(
                when=f"{datetime.fromtimestamp(good.stat().st_mtime):%-d %B %Y at %H:%M}", file=db, copy=good, folder=db.parent, name=db.name)))
        if copy:
            copies.before_update()
