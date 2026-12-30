"""Runs the app's real server or worker for test_whole_life.py, as a process that can be killed at any line of the app's code.

Only what's outside the app is replaced: the Mac helper, Google, its Drive, the file picker, and which disks count as drives. It hears what to do on its
standard input, one word and a number on each line, and ends when that closes, so none stays behind.
"""
import faulthandler
import fcntl
import json
import os
import pickle
import signal
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

ABOUT = json.loads(os.environ["STAGE"])
APP = str(Path(__file__).resolve().parent.parent)
TOOL = 4
# What runs all the time while the worker waits, so it would only use up the count.
WAITING = {"work", "next_job", "queue", "ready", "last", "asked", "paused", "cut", "watch", "add_colors", "<genexpr>"}
go, passed, limit = threading.Event(), 0, 0


def line(code, number):
    """Called at each line that runs. Those outside the app's own files are never asked about again."""
    global passed
    if not code.co_filename.startswith(APP) or "/tests/" in code.co_filename or code.co_name in WAITING:
        return sys.monitoring.DISABLE
    passed += 1
    if passed == limit:
        os.kill(os.getpid(), signal.SIGKILL)


def listen():
    global passed, limit
    for said in sys.stdin:
        word, _, number = said.strip().partition(" ")
        if word == "go":
            go.set()
        elif word == "count":
            # Closes at this line from now, or only counts.
            passed, limit = 0, int(number)
        elif word == "passed":
            print(f"passed {passed}", flush=True)
    os._exit(0)


def google(request, timeout=0):
    """Google keeps what it has when the app closes, so it's in a file. A request can arrive although its answer never does."""
    from media.tests.test_google import FakeGoogle
    at = Path(ABOUT["google"])
    with open(at.with_suffix(".lock"), "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        fake = pickle.loads(at.read_bytes()) if at.exists() else FakeGoogle()
        try:
            return fake(request, timeout)
        finally:
            temp = at.with_suffix(".part")
            temp.write_bytes(pickle.dumps(fake))
            os.replace(temp, at)


def stand_in():
    from media import archive, copies, files, google as real, helper, importer, system
    from media.management.commands import worker
    from media.sources import cloud, drive, phone
    from media.system import mac
    known, ask = {}, system.externals

    def externals(quick=False):
        # Asking macOS takes long, so only once for each set of drives.
        key = tuple((p, st.st_dev, st.st_birthtime) for p in sorted(mac.VOLUMES.iterdir()) if os.path.ismount(p) and (st := p.stat()))
        if key not in known:
            known[key] = ask()
        return known[key]
    mac.VOLUMES, mac.IMAGES, system.externals = Path(ABOUT["volumes"]), True, externals
    mac.own_disk = lambda: os.stat(ABOUT["mac"]).st_dev
    helper.BINARY, helper.build = Path(ABOUT["helper"]), lambda: None
    system.choose = lambda what: ABOUT["look"]
    # The disks of the test are smaller than what the app keeps free.
    importer.check_space, archive.SPARE, copies.SPARE = lambda needed: None, 1 << 20, 1 << 20
    # Small photos should take a few steps to copy as well.
    files.CHUNK, phone.QUIET = 1 << 15, .1
    real.send, real.time = google, SimpleNamespace(time=time.time, sleep=lambda s: None)
    recover = worker.recover

    def recovered():
        recover()
        # Outside of the Mac's disk, which can be full.
        Path(ABOUT["mac"]).with_name(f"recovered-{os.getpid()}").touch()
    worker.recover = recovered
    # Drive answers from the test itself, so it goes on when the app is killed.
    for name, at in json.loads(ABOUT["cloud"]).items():
        setattr(drive.Drive, name, at)
    cloud.time = SimpleNamespace(time=time.time, sleep=lambda s: time.sleep(min(s, .02)))
    worker.time = SimpleNamespace(monotonic=time.monotonic, sleep=lambda s: time.sleep(min(s, .03)))


def main(role):
    if role != "setup":
        threading.Thread(target=listen, daemon=True).start()
    # Each starts the way it does in the app, because the two don't save in the same way.
    if role == "server":
        from config.wsgi import application
    else:
        import django
        django.setup()
    from django.core.management import call_command
    stand_in()
    # Says where it is when a task never ends.
    faulthandler.register(signal.SIGUSR1)
    if role == "setup":
        from media import auth
        from media.models import Person
        call_command("migrate", verbosity=0)
        people = [Person.objects.get_or_create(name=name, defaults={"role": r})[0] for name, r in (("Owner", Person.OWNER), ("Friend", Person.VOTER))]
        print(json.dumps([auth.redeem(auth.new_code(p), "test")[1] for p in people]), flush=True)
        os._exit(0)
    import config.urls  # noqa: F401
    m = sys.monitoring
    m.use_tool_id(TOOL, "stage")
    m.register_callback(TOOL, m.events.LINE, line)
    m.set_events(TOOL, m.events.LINE)
    print("ready", flush=True)
    go.wait()
    if role == "server":
        from waitress import create_server
        server = create_server(application, host="127.0.0.1", port=0, threads=12)
        print(f"port {server.effective_port}", flush=True)
        server.run()
    else:
        call_command("worker")


if __name__ == "__main__":
    main(sys.argv[1])
