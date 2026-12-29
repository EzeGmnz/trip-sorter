from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, connection

HELP = """Trip Sorter didn't start, because its list of photos and choices is damaged: {why}.
Your photos aren't touched by this. They're in Photos, Videos and wherever you imported them from.
Put an older {file} back, for example with Time Machine, and first remove the two files next to it that end in -wal and -shm.
Keep the damaged one too, in another folder."""


class Command(BaseCommand):
    help = "Says whether the database can be trusted. One that's damaged can open and still miss photos, and then the app wouldn't know which files they use."
    # Django's own open the database too, and fail in words that help nobody.
    requires_system_checks = []

    def handle(self, **options):
        try:
            with connection.cursor() as c:
                found = c.execute("PRAGMA quick_check(1)").fetchone()[0]
        except DatabaseError as e:
            found = str(e)
        if found != "ok":
            raise CommandError(HELP.format(why=found.splitlines()[-1], file=connection.settings_dict["NAME"]))
