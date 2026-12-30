"""Makes the files of a journey: the page, which holds everything it needs, and the videos.

They go in `Journey`, next to `Album`. Each is written under a hidden name and is in the log with its sum before it gets its own, like the
files of a finish. So making one again replaces it only while nobody edited it, and removing it does too. They're for looking at:
they count neither as copies of the photos nor for freeing a camera, and nothing uploads them.
"""
import base64
import hashlib
import html
import io
import json
import re
import tempfile
from datetime import datetime
from pathlib import Path

from PIL import Image

from .. import analysis, files, helper, looks, stop, system, tell, video
from ..auth import UserError
from ..inuse import InUse
from ..models import Job, Media
from . import land, paint, story

PAGE, TALL, WIDE = "page", "tall", "wide"
KINDS = {PAGE: ".html", TALL: ", upright.mp4", WIDE: ", wide.mp4"}
# In points, and how many pixels each has. Text and lines are drawn for the points.
SHAPES = {TALL: (360, 640, 3), WIDE: (640, 360, 3)}
# Says in the file that the app made it.
MARK = "Trip Sorter journey"
MAKING, EARLIER = ".making", ".earlier "
HERE = Path(__file__).parent
# The longest side of the photos and how much detail they keep. In a video they can be a little better, because nobody has to send them.
LARGE, SMALL, BETTER = (1280, 76), (520, 66), (1600, 88)
# How large the video in the page may be, in bytes, so the page can be sent however long the trip was.
FILM = 14_000_000
# Goes up when the same journey is made into something else.
METHOD = 1
# A page that shows itself and nothing else: it can't load or send anything.
SHUT = "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; media-src blob:; base-uri 'none'; form-action 'none'"
OPEN = "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self'; media-src 'self'; base-uri 'none'; form-action 'none'"
CREDIT = """<p>Map data from <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap</a>, openstreetmap.org/copyright, available under the Open Database License. Made into tiles by Protomaps, with data from Natural Earth and the Daylight map.</p>
<p>Heights from <a href="https://github.com/tilezen/joerd/blob/master/docs/attribution.md" target="_blank" rel="noreferrer">Mapzen Terrain Tiles</a>, which come from:</p>
<ul><li>ArcticDEM terrain data DEM(s) were created from DigitalGlobe, Inc., imagery and funded under National Science Foundation awards 1043681, 1559691, and 1542736</li>
<li>Australia terrain data © Commonwealth of Australia (Geoscience Australia) 2017</li>
<li>Austria terrain data © offene Daten Österreichs – Digitales Geländemodell (DGM) Österreich</li>
<li>Canada terrain data contains information licensed under the Open Government Licence – Canada</li>
<li>Europe terrain data produced using Copernicus data and information funded by the European Union - EU-DEM layers</li>
<li>Global ETOPO1 terrain data U.S. National Oceanic and Atmospheric Administration</li>
<li>Mexico terrain data source: INEGI, Continental relief, 2016</li>
<li>New Zealand terrain data Copyright 2011 Crown copyright (c) Land Information New Zealand and the New Zealand Government (All rights reserved)</li>
<li>Norway terrain data © Kartverket</li>
<li>United Kingdom terrain data © Environment Agency copyright and/or database right 2015. All rights reserved</li>
<li>United States 3DEP (formerly NED) and global GMTED2010 and SRTM terrain data courtesy of the U.S. Geological Survey</li></ul>"""


def folder(trip):
    return files.photo_dir(trip) / "Journey"


# The map

def missing(told):
    """The squares of the map that aren't here yet."""
    return {t for t in story.tiles_for(told) if not paint.path(*t).exists()}


def get_land(told, progress):
    tiles = missing(told)
    if tiles:
        land.tidy()
        # Most of the wait is for the servers, so that's most of the bar.
        land.collect(tiles, lambda done, total: progress(done, total + len(tiles), "Getting the map"))
        paint.squares(tiles, lambda done, total: progress(done + 2 * total, 3 * total, "Drawing the map"))


# The page

def inside(data):
    """Data in a page. Nothing in it can end the script it's in."""
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def size_of(m):
    if m.frame is not None:
        # The frame that stands for it can have another shape than the photo.
        with Image.open(analysis.folder(m.id) / "view.jpg") as im:
            return im.size
    return (m.height, m.width) if files.sideways(m.orientation) else (m.width, m.height)


def compose(told, squares, photos, film=None, policy=SHUT):
    """The whole page. `squares` are the pictures of the map by their names, and `photos` addresses of the photos in their order."""
    said = {k: told[k] for k in ("title", "dates", "scenes", "seconds", "count", "warm", "whole")}
    said["places"] = [{k: p[k] for k in ("name", "when", "count", "how", "x", "y", "z", "line", "ticks", "pages") if k in p} for p in told["places"]]
    said["photos"] = [dict(zip("wh", size_of(p["media"])), day=p["day"]) for p in told["photos"]]
    names = {files.same(p["name"]) for p in told["places"]}
    said["towns"] = [[story.beside(x, told["places"][0]["x"]) if told["places"] else x, y, name, round(first + .6, 2), country]
                     for x, y, name, first, country, _ in paint.named(story.tiles_for(told)) if files.same(name) not in names]
    esc, about = html.escape, ", ".join(filter(None, (told["dates"], told["count"])))
    first = {}
    for x, y, n, i, some in told["warm"]:
        first.setdefault(i, []).extend(some)
    plain = "\n".join(f'<h2>{esc(p["name"])}</h2><p>{esc(p["when"])}</p><div class="shots">' + "".join(
        f'<img id="p{k}" src="{esc(photos[k])}" alt="" loading="lazy">' for k in dict.fromkeys([k for g in p["pages"] for k in g] + first.get(i, [])) if k < len(photos)) + "</div>"
        for i, p in enumerate(told["places"]))
    parts = {"title": esc(told["title"]), "about": esc(about), "policy": policy, "mark": MARK, "style": (HERE / "stage.css").read_text(), "script": (HERE / "stage.js").read_text(),
             "credit": CREDIT, "plain": plain, "story": inside(said), "land": inside(squares), "film": inside(film)}
    # All at once, so nothing that's put in is looked through again.
    return re.sub(r"\{\{(\w+)\}\}", lambda m: parts[m[1]], (HERE / "stage.html").read_text())


def copy_of(m, longest, quality):
    """A small JPEG of a photo, or of a video's cover, with its look. It's drawn again from the preview, so nothing written in the file comes along."""
    with Image.open(analysis.folder(m.id) / "view.jpg") as im:
        im = files.shrunk(im.convert("RGB"), longest)
    if m.kind == Media.PHOTO:
        im = looks.on_photo(im, m, full=False)
    out = io.BytesIO()
    im.save(out, "JPEG", quality=quality, optimize=True)
    return out.getvalue()


def data_url(data, kind="image/jpeg"):
    return f"data:{kind};base64,{base64.b64encode(data).decode()}"


def pictures(told, progress, large, small=None):
    """The photos in the order of the page, as addresses that hold them. Without a small size, only the large ones get anything."""
    out = []
    try:
        for n, p in enumerate(told["photos"]):
            stop.check()
            progress(n, len(told["photos"]))
            how = large if p["large"] else small
            out.append(data_url(copy_of(p["media"], *how)) if how else "")
    finally:
        looks.every_color.cache_clear()
    return out


def squares(told):
    return {f"{z}/{x}/{y}": base64.b64encode(p.read_bytes()).decode() for z, x, y in sorted(story.tiles_for(told)) if (p := paint.path(z, x, y)).exists()}


def recipe(told, what):
    """Names everything a file is made from. When it's another one than in the log, the file is behind."""
    photos = [[m.sha256, m.orientation, m.version, looks.key(m)] for m in (p["media"] for p in told["photos"])]
    code = [hashlib.sha256((HERE / name).read_bytes()).hexdigest() for name in ("stage.html", "stage.css", "stage.js")]
    said = {k: v for k, v in told.items() if k not in ("photos", "counts")}
    return hashlib.sha256(json.dumps([METHOD, paint.METHOD, what, said, photos, code], default=str).encode()).hexdigest()


# The files

def log(trip):
    """Every file of the journey the app ever made, the latest first."""
    return [c for a in trip.actions.filter(kind="journey").order_by("-id") for c in reversed(a.details["created"])]


def ours(trip, path, at=None):
    """Whether a file is exactly as the app made it, now or earlier. `at` is the name it had, when it's set aside."""
    sums = {c["sha256"] for c in log(trip) if files.same(c["path"]) == files.same(at or path)}
    return bool(sums) and files.hash_file(path) in sums


def clear(trip):
    """Tidy up after an interruption. What was half made never got its real name, and the file it would have replaced gets its own back."""
    base = folder(trip)
    for p in base.glob(f"{MAKING}*"):
        p.unlink(missing_ok=True)
    for p in base.glob(f"{EARLIER}*"):
        path = base / p.name.removeprefix(EARLIER)
        if path.exists() and ours(trip, p, at=path):
            p.unlink()
        else:
            put_back(trip, p, path)


def put_back(trip, hidden, path):
    """Somebody still had the file open and saved it, so it's theirs now."""
    now = files.give_free_name(hidden, path.parent, path.name, InUse().taken)
    if files.same(now) != files.same(path):
        tell.say(trip, [{"file": path.name, "problem": f"It was edited while a new one was made, so your version is {now.name} now"}])


def set_aside(trip, path):
    """Take the app's own file out of the way under a hidden name. One that somebody edited stays, also if that was only just now. Says whether it's gone."""
    if not files.own(path) or InUse().others(path) or not ours(trip, path):
        return False
    hidden = path.with_name(EARLIER + path.name)
    files.give_name(path, hidden)
    if ours(trip, hidden, at=path):
        return True
    put_back(trip, hidden, path)
    return False


def put(trip, what, write, of):
    """Make one file under a hidden name, note it in the log, and give it its own name."""
    base = folder(trip)
    base.mkdir(parents=True, exist_ok=True)
    clear(trip)
    temp = base / f"{MAKING}{Path(KINDS[what]).suffix or KINDS[what][-5:]}"
    try:
        about = write(temp) or {}
        with stop.after():
            name = files.safe_name(trip.name) + KINDS[what]
            path = next((Path(c["path"]) for c in log(trip) if c["what"] == what and Path(c["path"]).parent == base), base / name)
            made = {"what": what, "path": "", "sha256": files.hash_file(temp), "size": temp.stat().st_size, "of": of, "at": datetime.now().isoformat(), **about}
            action = trip.actions.create(kind="journey", details={"created": []})

            def note(path):
                """In the log before it has the name, so a file that can be seen is never unknown."""
                action.details["created"] = [{**made, "path": str(path)}]
                action.save(update_fields=["details"])
            # One that was edited stays, and the new one goes next to it.
            if path.exists() and set_aside(trip, path):
                name = path.name
            path = files.give_free_name(temp, base, name, InUse().taken, before=note)
            files.sync_folder(base)
    finally:
        temp.unlink(missing_ok=True)
        clear(trip)
        try:
            base.rmdir()
        except OSError:
            # Something's in it, as it should be.
            pass
    return action.details["created"][0]


def film_of(told, what, out, progress):
    """One frame after another, each drawn by the page itself in WebKit, which every Mac has."""
    if not system.MAC:
        raise UserError("The video can only be made on a Mac for now. The page works here.")
    w, h, dots = SHAPES[what]
    with tempfile.TemporaryDirectory() as temp:
        page = Path(temp) / "journey.html"
        page.write_text(compose(told, squares(told), pictures(told, lambda n, total: progress(n, total * 20), BETTER)))
        coming = stop.arriving(helper.stream("journey-video", page, out, w, h, dots, story.FPS, told["seconds"], MARK))
        try:
            for said in coming:
                if "frame" in said:
                    progress(said["frame"] + said["total"] // 19, said["total"] * 20 // 19)
        finally:
            coming.close()
    return {"seconds": told["seconds"]}


def make(trip, what, progress):
    """Make the page or one of the videos. The page has the upright video in it too, where that can be made."""
    if what not in KINDS:
        raise UserError("Unknown kind of file")
    told = story.tell(trip)
    if not told["places"]:
        raise UserError("There's no place to show yet. Say where at least one part of the trip was.")
    if not story.wishes(trip)["land"]:
        raise UserError("Get the map first")
    get_land(told, lambda done, total, says="": progress(done, total * (2 if what == PAGE else 1), says))
    of = recipe(told, what)

    def page(out):
        film = None
        if system.MAC:
            with tempfile.TemporaryDirectory() as temp:
                tall, small = Path(temp) / "tall.mp4", Path(temp) / "small.mp4"
                # The same video that's already in the folder is used again.
                known = next((Path(c["path"]) for c in log(trip) if c["what"] == TALL and c["of"] == recipe(told, TALL)), None)
                if known and known.exists() and ours(trip, known):
                    tall = known
                else:
                    film_of(told, TALL, tall, lambda done, total: progress(done, total * 10 // 8, "Drawing the video for the page"))
                with stop.Cut():
                    video.smaller(tall, small, FILM)
                film = {"data": base64.b64encode(small.read_bytes()).decode(), "about": "Upright, for Stories"}
        photos = pictures(told, lambda n, total: progress(n + total * 8, total * 10, "Putting in the photos"), LARGE, SMALL)
        out.write_text(compose(told, squares(told), photos, film))
    made = put(trip, what, page if what == PAGE else lambda out: film_of(told, what, out, lambda done, total: progress(done, total, "Drawing the video")), of)
    progress(1, 1, "")
    return {"what": what, "file": made["path"]}


def made(trip, told):
    """The files that are there, the latest of each kind, and whether they still say what the trip says."""
    out, seen = [], set()
    entries = log(trip)
    for c in entries:
        if c["what"] in seen:
            continue
        seen.add(c["what"])
        path = Path(c["path"])
        if path.exists():
            size = path.stat().st_size
            out.append({"what": c["what"], "name": path.name, "size": size, "seconds": c.get("seconds"), "at": c["at"], "key": c["sha256"][:12],
                        # Only compared by its size here, because a long video takes a while to read. Whatever removes it reads all of it.
                        "edited": size != c["size"], "changed": bool(told["places"]) and c["of"] != recipe(told, c["what"])})
    return sorted(out, key=lambda m: list(KINDS).index(m["what"]))


def file_of(trip, what):
    return next((p for c in log(trip) if c["what"] == what for p in [Path(c["path"])] if p.exists()), None)


def remove(trip, what):
    """Delete a file the app made, unless somebody edited it."""
    path = file_of(trip, what)
    if not path:
        return
    clear(trip)
    if not set_aside(trip, path):
        raise UserError(f"{path.name} was edited after it was made, or a trip uses it, so it stays. You can delete it in Finder.")
    path.with_name(EARLIER + path.name).unlink()
    try:
        folder(trip).rmdir()
    except OSError:
        pass


def run(job, progress):
    """What the worker does for a journey."""
    if job.kind == Job.LAND:
        told = story.tell(job.trip)
        get_land(told, progress)
        return {}
    return make(job.trip, job.params["what"], progress)
