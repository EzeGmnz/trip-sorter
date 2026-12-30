"""Copies of the app's own database, so one that breaks doesn't cost every choice. The worker makes one a day, and `start.command` one before an update changes it.

`check_database` says how to put one back. Trouble with a copy is only noted: it never stops anything else.

Good to know:
- No photo ever gets a number that another had, also not after an older copy was put back (`skip_used_numbers`): browsers keep pictures by it forever.
"""
import errno
import logging
import os
import re
import shutil
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor

from . import files, system
from .models import Media, Source

logger = logging.getLogger(__name__)
DAILY, BEFORE = "sorter", "before-update"
# {what they're called: how many stay}. Nothing with another name is ever removed.
KEEP = {DAILY: (re.compile(r"sorter-\d{4}-\d\d-\d\d\.sqlite3"), 7), BEFORE: (re.compile(r"before-update-\d{4}-\d\d-\d\d-\d{6}\.sqlite3"), 3)}
MAKING = ".making.sqlite3"
# What stays free, so a copy never takes the room that someone's choice needs.
SPARE = 1 << 30


def database():
    return Path(connection.settings_dict["NAME"])


def folder():
    return settings.DATA_DIR / "copies"


def made(kind):
    """The oldest first."""
    found = folder().iterdir() if folder().is_dir() else ()
    return sorted(p for p in found if KEEP[kind][0].fullmatch(p.name) and p.is_file() and not p.is_symlink())


def last_change(db):
    """When something was last saved. That's in a file next to the database at first."""
    return max(p.stat().st_mtime_ns for p in (db, db.with_name(f"{db.name}-wal")) if p.exists())


def damage(path):
    """What's wrong with a copy, or an empty string. Looking changes nothing."""
    try:
        with closing(sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro&immutable=1", uri=True)) as db:
            # An empty file is a database without any mistakes.
            db.execute("SELECT 1 FROM django_migrations LIMIT 1").fetchone()
            found = db.execute("PRAGMA quick_check(1)").fetchone()[0]
            return "" if found == "ok" else found
    except sqlite3.Error as e:
        return str(e)


def clear():
    for end in ("", "-journal", "-wal", "-shm"):
        (folder() / f"{MAKING}{end}").unlink(missing_ok=True)


def make(kind, when):
    """A copy gets its name once it's whole and on the disk. Older ones only go after that."""
    db, part = database(), folder() / MAKING
    folder().mkdir(mode=0o700, exist_ok=True)
    folder().chmod(0o700)
    clear()
    seen = last_change(db)
    if shutil.disk_usage(folder()).free < sum(p.stat().st_size for p in db.parent.glob(f"{db.name}*")) + SPARE:
        raise OSError(errno.ENOSPC, "There isn't enough space for a copy of the database")
    try:
        part.touch(mode=0o600)
        with closing(sqlite3.connect(db, timeout=30)) as source, closing(sqlite3.connect(part)) as copy:
            source.backup(copy)
            # So all of it is in one file.
            copy.execute("PRAGMA journal_mode=DELETE")
        if why := damage(part):
            raise OSError(errno.EIO, f"The copy of the database isn't good: {why}")
        # It says what was in it, not when it was made.
        os.utime(part, ns=(seen, seen))
        with open(part, "rb") as f:
            system.settle(f)
        files.give_name(part, folder() / f"{kind}-{when}.sqlite3")
        files.sync_folder(folder(), last=True)
    finally:
        clear()
    for p in made(kind)[:-KEEP[kind][1]]:
        p.unlink()


def daily():
    """Today's, unless it's there or nothing changed since the last one. False if it didn't work out, and then there's no hurry to try again."""
    try:
        db, today = database(), datetime.now().strftime("%Y-%m-%d")
        if db.is_file() and not (folder() / f"{DAILY}-{today}.sqlite3").exists() and not any(p.stat().st_mtime_ns == last_change(db) for p in made(DAILY)[-1:]):
            make(DAILY, today)
        return True
    except Exception:
        logger.exception("There's no copy of the database for today")
        return False


def before_update():
    """One as it is before `migrate` changes it."""
    try:
        plan = MigrationExecutor(connection)
        if plan.loader.applied_migrations and plan.migration_plan(plan.loader.graph.leaf_nodes()):
            make(BEFORE, datetime.now().strftime("%Y-%m-%d-%H%M%S"))
    except Exception:
        logger.exception("There's no copy of the database from before this update")


def newest_good():
    """The copy with the latest choices that can be trusted, or None."""
    if not os.access(folder(), os.R_OK | os.X_OK):
        return None
    return next((p for p in sorted([*made(DAILY), *made(BEFORE)], key=lambda p: p.stat().st_mtime_ns, reverse=True) if not damage(p)), None)


def skip_used_numbers():
    """After an older copy was put back, new photos would get the numbers of ones that came after it. Previews are kept by number, here and in every browser, so
    someone would choose for one photo while looking at another. What a phone sent waits by the number of its source."""
    for model, folder in ((Media, settings.CACHE_DIR), (Source, settings.DATA_DIR / "received")):
        most = max((int(p.name) for p in folder.iterdir() if re.fullmatch("[0-9]+", p.name)), default=0) if folder.is_dir() else 0
        table = model._meta.db_table
        with transaction.atomic(), connection.cursor() as c:
            c.execute("SELECT seq FROM sqlite_sequence WHERE name = %s", [table])
            last = c.fetchone()
            if last is None:
                c.execute("INSERT INTO sqlite_sequence (name, seq) VALUES (%s, %s)", [table, most])
            elif last[0] < most:
                c.execute("UPDATE sqlite_sequence SET seq = %s WHERE name = %s", [most, table])
