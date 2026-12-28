"""Runs the small Swift helper, compiling it when its source changes."""
import json
import subprocess

from django.conf import settings

from .auth import UserError

SOURCE = settings.BASE_DIR / "helper" / "helper.swift"
BINARY = settings.DATA_DIR / "helper"


def build():
    if not BINARY.exists() or BINARY.stat().st_mtime < SOURCE.stat().st_mtime:
        subprocess.run(["swiftc", "-O", "-swift-version", "5", str(SOURCE), "-o", str(BINARY)], check=True, capture_output=True)


def stream(*args, lines=()):
    """Yield one dict per JSON line. Raises UserError if the helper reports a problem."""
    build()
    p = subprocess.Popen([str(BINARY), *map(str, args)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    try:
        p.stdin.write("".join(f"{l}\n" for l in lines))
        p.stdin.close()
        for line in p.stdout:
            out = json.loads(line)
            if "error" in out and "key" not in out:
                raise UserError(out["error"])
            yield out
        if p.wait():
            raise UserError("The Mac helper stopped unexpectedly")
    finally:
        if p.poll() is None:
            p.kill()
        p.wait()


def run(*args, lines=()):
    return list(stream(*args, lines=lines))
