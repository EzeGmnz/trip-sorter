"""Stops an import when its owner asks, within moments, and only where nothing can be left half done.

The import runs in the worker's main thread, and another thread keeps asking whether to stop. Long work on this disk calls `check`
between chunks. Waiting for something else, like a slow download or a camera, happens inside `Cut`: there a signal ends the wait at once.
Everywhere else nothing is ever interrupted, so a file that got its real name is always recorded too.

Good to know:
- Put `check` or `Cut` in anything slow that an import does, and never where a file has its real name but isn't recorded yet. `after()` is for something
  short that comes after a file has its real name, like the JPEG of a RAW, or for a change somewhere else whose answer has to be known.
- `Stopped` isn't an `Exception`, so handling errors never swallows it. The task goes from `stopping` to `stopped`, also when the app is closed in between:
  `recover` in `worker.py` finishes it.
- Stopping removes a half made copy and a half finished download, so importing again starts that one file over. After only an interruption, downloads go
  on.
"""
import logging
import signal
import threading
from contextlib import contextmanager

from django.db import connection

logger = logging.getLogger(__name__)
EVERY = .5
asked = threading.Event()
cuttable = finishing = False


class Stopped(BaseException):
    """Like closing the window, this isn't an error, so nothing that handles errors may catch it."""


def check():
    if asked.is_set() and not finishing:
        raise Stopped


@contextmanager
def after():
    """For something short that has to be finished once it's begun. Stopping waits until it's over."""
    global finishing
    before, finishing = finishing, True
    try:
        yield
    finally:
        finishing = before


class Cut:
    """What's inside only waits for something or reads it, so it may end at any point."""
    def __enter__(self):
        global cuttable
        check()
        if threading.current_thread() is threading.main_thread():
            cuttable = True

    def __exit__(self, *args):
        global cuttable
        if threading.current_thread() is threading.main_thread():
            cuttable = False


def cut(*args):
    global cuttable
    if cuttable and asked.is_set() and not finishing:
        # Once is enough. Cleaning up after it must not be interrupted.
        cuttable = False
        raise Stopped


def arriving(things):
    """Go through things that take a while to arrive, without waiting for the next one when asked to stop."""
    try:
        while True:
            with Cut():
                thing = next(things, None)
            if thing is None:
                return
            yield thing
    finally:
        things.close()


@contextmanager
def watching(wanted):
    """Stop what's inside when `wanted` says so."""
    over, worker = threading.Event(), threading.get_ident()

    def watch():
        while not over.wait(EVERY):
            try:
                if asked.is_set() or wanted():
                    asked.set()
                    # Sent until it ends, because one that comes right before a wait begins doesn't end that wait.
                    signal.pthread_kill(worker, signal.SIGUSR1)
            except Exception:
                logger.exception("Couldn't see whether to stop. It's asked again in a moment.")
        connection.close()

    asked.clear()
    # Stays, because without it a late signal would end the worker.
    signal.signal(signal.SIGUSR1, cut)
    thread = threading.Thread(target=watch)
    thread.start()
    try:
        yield
    finally:
        over.set()
        thread.join()
        asked.clear()
