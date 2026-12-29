"""Stands in for the Mac helper in test_whole_life.py, as a program of its own like the real one. It gets the same questions and gives the same answers, but its Trash
is a folder of the test and its USB camera another one. It imports nothing of the app, so it starts in a moment."""
import json
import os
import random
import shutil
import stat
import sys
import time

ABOUT = json.loads(os.environ["STAGE"])
CAMERA = ABOUT["camera"]


def emit(out):
    print(json.dumps(out), flush=True)


def lines():
    return [json.loads(line) for line in sys.stdin if line.strip()]


def pause():
    """Files take a moment, so there's time for something to go wrong in between."""
    time.sleep(random.choice((0, 0, .002, .02)))


def trash(looks):
    looks = json.loads(looks)

    def now(path):
        try:
            st = os.lstat(path)
        except OSError:
            return None
        return [st.st_ino, st.st_size, st.st_mtime_ns] if stat.S_ISREG(st.st_mode) else None
    for path in lines():
        pause()
        if path not in looks or now(path) != looks[path]:
            emit({"key": path, "error": "It changed just now, so it wasn't touched"})
            continue
        to = os.path.join(ABOUT["trash"], f"{time.time_ns()}-{os.path.basename(path)}")
        try:
            os.rename(path, to)
        except OSError as e:
            emit({"key": path, "error": e.strerror})
            continue
        pause()
        emit({"trashed": path, "to": to})


def shots():
    """(its name on the camera, where it is, its size, when it was taken)"""
    out = []
    for folder, _, names in os.walk(CAMERA):
        for name in sorted(names):
            path = os.path.join(folder, name)
            st = os.stat(path)
            out.append((os.path.relpath(path, CAMERA), path, st.st_size, st.st_mtime))
    return sorted(out)


def hand_over(n, key, path, folder):
    to = os.path.join(folder, f"{n}-{os.path.basename(path)}")
    pause()
    shutil.copyfile(path, to)
    return to


def fetch(folder, wanted, passed_over=lambda shot: None):
    found = []
    for shot in shots():
        found.append(shot) if wanted(shot) else passed_over(shot)
    emit({"total": len(found)})
    for n, (key, path, size, at) in enumerate(found):
        emit({"key": key, "name": os.path.basename(path), "size": size, "path": hand_over(n, key, path, folder), "created": at})
    emit({"finished": True})


def camera_fetch(folder):
    before = {}
    for line in lines():
        *name, times = line.split("\t")
        before.setdefault("\t".join(name), []).extend(float(t) for t in times.split(",") if t)

    def known(shot):
        return any(abs(t - shot[3]) <= 2 for t in before.get(f"{shot[2]}\t{shot[0]}", []))
    fetch(folder, lambda shot: not known(shot), lambda shot: emit({"skipped": shot[0], "size": shot[2]}))


def camera_free(folder):
    wanted = set()
    while (line := sys.stdin.readline().strip()):
        wanted.add(json.loads(line))
    for n, (key, path, size, _) in enumerate(shots()):
        if f"{size}\t{key}" not in wanted:
            continue
        emit({"key": key, "size": size, "path": hand_over(n, key, path, folder)})
        answer = sys.stdin.readline()
        if not answer:
            return
        if answer.strip() == "delete":
            os.unlink(path)
            emit({"key": key, "size": size, "deleted": True})
    emit({"finished": True})


def video(path, folder):
    """One gray picture, and the ID that the test wrote after `LIVE` in the clip."""
    with open(path, "rb") as f:
        data = f.read()
    at = data.rfind(b"LIVE:")
    for name in ("frame0.jpg", "play.mp4"):
        shutil.copyfile(ABOUT["frame"], os.path.join(folder, name))
    emit({"duration": 1.0, "width": 320, "height": 240, "frames": [os.path.join(folder, "frame0.jpg")], "proxy": True, "live_id": data[at + 5:at + 41].decode() if at >= 0 else ""})


def main(command, *args):
    if command == "trash":
        trash(*args)
    elif command == "packages":
        for path in lines():
            emit({"key": path, "inside": False})
    elif command == "vision":
        for line in lines():
            emit({"path": line.split("\t")[1], "faces": {}, "scene": {}})
    elif command == "video":
        video(*args[:2])
    elif command == "camera-fetch":
        camera_fetch(args[1])
    elif command == "camera-check":
        only = set(lines())
        fetch(args[1], lambda shot: f"{shot[2]}\t{shot[0]}" in only)
    elif command == "camera-free":
        camera_free(args[1])
    else:
        emit({"error": f"The stand-in can't do {command}"})


main(*sys.argv[1:])
