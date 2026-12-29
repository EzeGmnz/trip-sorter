"""Uses a running Trip Sorter the way a browser does: signs in, imports what's in the inbox, sorts it and makes the folders.

    python3 deploy/check.py http://localhost:3305 CODE

Needs an owner's code and the photos from `made_up`. Adds a trip each time. Only uses the standard library.
"""
import json
import sys
import time
import urllib.error
import urllib.request

BASE, CODE = sys.argv[1].rstrip("/"), sys.argv[2]
cookie = ""


def ask(path, body=None, headers=None, signed_in=True):
    """Returns the status, headers and bytes. Problems are answers too."""
    r = urllib.request.Request(BASE + path, json.dumps(body).encode() if body is not None else None, {"Content-Type": "application/json", **(headers or {})})
    if signed_in:
        r.add_header("Cookie", cookie)
    try:
        with urllib.request.urlopen(r, timeout=60) as a:
            return a.status, a.headers, a.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


def api(path, body=None):
    status, _, data = ask(f"/api/{path}", body)
    if status != 200:
        raise SystemExit(f"FAILED {path}: {status} {data[:300]}")
    return json.loads(data)


def check(what, fine):
    print("ok    " if fine else "FAILED", what)
    if not fine:
        raise SystemExit(1)


def wait(trip, kind):
    """Wait for the newest task of this kind."""
    for _ in range(600):
        job = next((j for j in api(f"trips/{trip}")["jobs"] if j["kind"] == kind), None)
        if job and job["state"] in ("done", "failed"):
            check(f"{kind} finished {job['error']}", job["state"] == "done")
            return job["result"]
        time.sleep(.5)
    raise SystemExit(f"FAILED {kind} took too long")


check("a stranger sees nothing", [ask(p, signed_in=False)[0] for p in ("/api/trips", "/files/1/thumb")] == [401, 401])
status, headers, _ = ask("/api/pair", {"code": CODE}, signed_in=False)
check("the code signs in", status == 200)
cookie = headers["Set-Cookie"].split(";")[0]
check("the pages load", ask("/")[0] == 200)

trip = api("trips", {"name": f"Check {int(time.time())}"})["id"]
check("no cards or cameras on a server", api("connected")["devices"] == [])
check("only the inbox can be imported", ask(f"/api/trips/{trip}/import", {"kind": "folder", "location": "/data"})[0] == 400)
inbox = api("choose", {})["path"]
api(f"trips/{trip}/import", {"kind": "folder", "location": inbox})
added = wait(trip, "import")
result = wait(trip, "analyze")
check(f"files came in and only the broken one can't be opened: {added['added']} added, {result}", added["added"] == result["analyzed"] + 1 and result["unreadable"] == 1)

items = api(f"trips/{trip}/media")["media"]
photos = [m for m in items if not m["error"]]
kinds = {m["file"].rsplit(".", 1)[1].upper() for m in photos}
check(f"every kind of file is there: {', '.join(sorted(kinds))}", kinds >= {"JPG", "NEF", "HEIC", "MOV"})
check("similar shots are together", len({m["group"] for m in photos if m["file"].startswith("BURST")} - {None}) == 1)
check("different ones aren't", all(m["group"] is None for m in photos if not m["file"].startswith("BURST")))
for name in ("thumb", "view", "phone", "full", "download"):
    bad = [m["file"] for m in photos if m["kind"] == "photo" and ask(f"/files/{m['id']}/{name}")[2][:2] != b"\xff\xd8"]
    check(f"{name} pictures open {bad or ''}", not bad)
video = next(m for m in photos if m["kind"] == "video")
status, headers, data = ask(f"/files/{video['id']}/play", headers={"Range": "bytes=0-1023"})
check(f"the video plays in pieces, as Safari asks ({video['taken']}, {video['w']}x{video['h']})", status == 206 and len(data) == 1024 and data[4:8] == b"ftyp")

photos.sort(key=lambda m: m["file"])
votes = {m["id"]: ["album", "share", "reject"][i % 3] for i, m in enumerate(photos)}
api("votes", {"votes": [{"id": i, "choice": c} for i, c in votes.items()]})
api(f"trips/{trip}/finish", {})
made = wait(trip, "finish")
wanted = [sum(c == k for c in votes.values()) for k in ("reject", "share")]
check(f"the folders match the choices: {made['album']} in Album, {made['rejected']} in Rejects", [made["rejected"], made["share"]] == wanted and not made["problems"])
status, _, data = ask(f"/api/trips/{trip}/trash", {"confirm": True})
check(f"nothing can be deleted: {json.loads(data).get('error')}", status == 400)
check("undo puts everything back", api(f"trips/{trip}/undo", {}) == {"kept_edited": []})
check("and it's all still there", all(m["state"] == "active" for m in api(f"trips/{trip}/media")["media"]))
print("All fine")
