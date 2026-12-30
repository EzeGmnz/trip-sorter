"""Runs the small Swift helper, compiling it when its source changes. Anywhere but on a Mac, `system.linux` answers instead.

Good to know:
- A new command in `helper.swift` needs an answer in `system/linux.py`, even if it's that a server can't do it. Without one it fails with a clear message.
- It can live a moment longer than the app, with a file in its hands. What settles an interruption has to wait for it (`holding`, `let_go`).
- Paths go to the helper as JSON, one on each line, because a name can have a line break in it. Never join paths with one, or with a tab.
"""
import fcntl
import hashlib
import json
import os
import subprocess
import threading
import time
from contextlib import contextmanager

from django.conf import settings

from . import system
from .auth import UserError

SOURCE = settings.BASE_DIR / "helper" / "helper.swift"
BINARY = settings.DATA_DIR / "helper"
# What a helper started by this thread holds on to.
KEEPS = threading.local()


def build():
    if not system.MAC:
        return system.ready()
    # By what's in the source, because dates say nothing after the data folder or the app was copied from somewhere else.
    wanted, note = hashlib.sha256(SOURCE.read_bytes()).hexdigest(), BINARY.with_name(f"{BINARY.name}.sha256")
    if not BINARY.exists() or not note.exists() or note.read_text() != wanted:
        # Built aside and swapped in, because the server and the worker may both need it.
        temp = BINARY.with_name(f"helper-{os.getpid()}-{threading.get_ident()}")
        r = subprocess.run(["swiftc", "-O", "-swift-version", "5", str(SOURCE), "-o", str(temp)], capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(f"The Mac helper didn't compile: {r.stderr[-2000:]}")
        os.replace(temp, BINARY)
        note.write_text(wanted)


@contextmanager
def holding(path):
    """Whatever is started in here holds a lock on this file until it ends, also when the app closes before it. `let_go` waits for that."""
    with open(path, "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        KEEPS.fds = (f.fileno(),)
        try:
            yield
        finally:
            KEEPS.fds = ()


def let_go(path, seconds=20):
    """Wait until nothing holds a file anymore. Whether that's so."""
    until = time.monotonic() + seconds
    with open(path, "w") as f:
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return True
            except BlockingIOError:
                if time.monotonic() > until:
                    return False
                time.sleep(.02)


@contextmanager
def started(*args):
    build()
    p = subprocess.Popen([str(BINARY), *map(str, args)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, pass_fds=getattr(KEEPS, "fds", ()))
    try:
        yield p
    finally:
        if p.poll() is None:
            p.kill()
        p.wait()


def said(p):
    for line in p.stdout:
        out = json.loads(line)
        if "error" in out and "key" not in out:
            raise UserError(out["error"])
        yield out
    if p.wait():
        raise UserError("The Mac helper stopped unexpectedly")


def given(lines):
    """What a command is given: each thing as a JSON string on its own line, because a file's name can have a line break in it."""
    return "".join(f"{json.dumps(str(l))}\n" for l in lines)


def stream(*args, lines=()):
    """Yield one dict per JSON line. Raises UserError if the helper reports a problem."""
    if not system.MAC:
        yield from system.stream(*args, lines=lines)
        return
    with started(*args) as p:
        p.stdin.write(given(lines))
        p.stdin.close()
        yield from said(p)


def talk(*args, lines=()):
    """Like stream, for a command that waits for answers. Yields (dict, function that answers). An empty line ends what it's given first."""
    if not system.MAC:
        yield from ((out, lambda text: None) for out in system.stream(*args, lines=lines))
        return
    with started(*args) as p:
        def answer(text):
            p.stdin.write(f"{text}\n")
            p.stdin.flush()
        answer(given(lines))
        for out in said(p):
            yield out, answer


def run(*args, lines=()):
    return list(stream(*args, lines=lines))
