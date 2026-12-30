import errno
import time
import traceback

from django.core.management.base import BaseCommand
from django.db import connection, transaction
from django.db.models import Q

from media import adobe, analysis, archive, away, camera, copies, faces, files, finish, google, helper, importer, parts, search, sources, stop, tidy, trash, undo
from media.auth import UserError
from media.journey import make as journey
from media.models import Job, Media, Source, Trip


def progress_for(job):
    last = 0

    def progress(done, total, message=""):
        nonlocal last
        if time.monotonic() - last > 0.4 or done == total:
            last = time.monotonic()
            Job.objects.filter(id=job.id).update(done=done, total=total, message=message[:300])
    return progress


def run(job):
    progress = progress_for(job)
    if job.kind == "import":
        source = Source.objects.select_related("trip").get(id=job.params["source"])
        try:
            # Sorting can start on the first photos while the rest come in.
            with analysis.alongside(source.trip), stop.watching(lambda: asked(job)):
                result = importer.run(source, progress, job.params.get("only"), job.params.get("away", False))
        except importer.Lost:
            # What arrived before the connection was lost can be sorted already.
            prepare(job)
            raise
        prepare(job)
        return together(job.result, result)
    if job.kind == "analyze":
        result = analysis.analyze(job.trip, progress)
        parts.later(job.trip)
        faces.later(job.trip)
        search.later(job.trip)
        return result
    if job.kind == Job.PARTS:
        return parts.find(job.trip, progress, again=job.params.get("again", False), moved=job.params.get("moved", ()))
    if job.kind in Job.ARCHIVING:
        with stop.watching(lambda: asked(job)):
            if job.kind == "archive":
                return archive.archive(job.trip, progress, job.params["drive"], job.params["folder"], job.params["originals"])
            if job.kind == "remove-check":
                return may_go(job, progress)
            if job.kind == "remove":
                return away.remove(job.trip, progress, job.params["archive"], job.trip.jobs.get(id=job.params["check"], kind="remove-check").params["units"])
            return {"archive-check": archive.check, "bring-back": away.bring_back}[job.kind](job.trip, progress, job.params["archive"])
    if job.kind in Job.TIDYING:
        with stop.watching(lambda: asked(job)):
            return tidy.run(job, progress)
    if job.kind in (Job.LAND, Job.JOURNEY):
        try:
            with stop.watching(lambda: asked(job)):
                return journey.run(job, progress)
        except stop.Stopped:
            # What was half made is gone already.
            return {}
    if job.kind == "erase":
        return camera.erase(job.trip, job.params["files"], progress)
    if job.kind == "finish":
        return finish.finish(job.trip, progress, job.params.get("by"), job.params.get("hdr"))
    if job.kind == "upload" and job.params.get("check"):
        return google.confirm(job.trip, progress)
    return {"upload": google.upload, "check": camera.check}[job.kind](job.trip, progress)


def may_go(job, progress):
    """Check what can go to the Trash. The list stays with the task, and the browser only gets a token that names it."""
    out, units = away.check(job.trip, progress, job.params["archive"], job.params.get("linked", False))
    job.params = {**job.params, "units": units}
    job.save(update_fields=["params"])
    return {**out, "token": "" if out["stopped"] else away.sign(job.trip, job, 0)}


def asked(job):
    return Job.objects.filter(id=job.id, state=Job.STOPPING).exists()


def prepare(job):
    """Get what an import brought ready to sort. An import that's gone back to uses the same task again."""
    if not job.trip.jobs.filter(kind="analyze", state=Job.DONE, id__gt=job.id).update(state=Job.QUEUED):
        Job.objects.create(trip=job.trip, kind="analyze")


def together(before, now):
    """What a phone sent so far. Other imports run once, so for them there's nothing before."""
    lost = {k: before.get("lost", {}).get(k, 0) + now.get("lost", {}).get(k, 0) for k in {**before.get("lost", {}), **now.get("lost", {})}}
    return {**now, **{k: n for k in ("added", "duplicates", "restored", "rejected_before", "attached") if (n := before.get(k, 0) + now.get(k, 0)) or k in now}, "problems": now["problems"], **({"lost": lost} if lost else {})}


def start(job):
    """Take a task from the line, unless it was stopped since. An import remembers what its source had, to count what it adds even if the app closes."""
    if job.kind == "import":
        last = Media.objects.filter(source=job.params["source"]).order_by("-id").values_list("id", flat=True).first()
        job.params = {"before": last or 0, **job.params}
    return Job.objects.filter(id=job.id, state=Job.QUEUED).update(state=Job.RUNNING, params=job.params)


def end(job, **how):
    """Note how a task ended. One that was asked to stop ends as stopped. For an import that's so even if it was done or failed just before it noticed."""
    with transaction.atomic():
        job.refresh_from_db()
        if job.state == Job.STOPPING and job.kind in Job.STOPPABLE:
            Job.objects.filter(id=job.id).update(**{**how, "state": Job.STOPPED})
        elif job.state == Job.STOPPING and job.kind != "import":
            # One that was over before it noticed is simply done.
            Job.objects.filter(id=job.id).update(**(how if how.get("result") else {"state": Job.STOPPED, "message": ""}))
        elif job.state == Job.STOPPING:
            importer.stopped(job, how.get("result"))
            if "result" not in how and not job.trip.jobs.filter(kind="analyze", state=Job.QUEUED).exists():
                prepare(job)
        else:
            Job.objects.filter(id=job.id).update(**how)


def recover():
    """Tidy up after the app was closed in the middle of something."""
    copies.skip_used_numbers()
    with files.exclusive(wait=True):
        for job in Job.objects.filter(kind="import", state__in=[Job.RUNNING, Job.STOPPING]):
            importer.clear(job.trip)
            if job.state == Job.STOPPING:
                source = Source.objects.get(id=job.params["source"])
                sources.get(source.kind).clear(source)
                importer.stopped(job)
                prepare(job)
        for job in Job.objects.filter(kind=Job.JOURNEY, state__in=[Job.RUNNING, Job.STOPPING]):
            journey.clear(job.trip)
        for trip in Trip.objects.filter(actions__kind="trash").distinct():
            trash.recover(trip)
        tidy.later()
        for trip in Trip.objects.filter(away__isnull=False).distinct():
            away.recover(trip)
        for trip in Trip.objects.filter(Q(actions__details__done=False) | Q(actions__details__formatted=True), actions__kind="card").distinct():
            camera.recover_card(trip)
        for trip in Trip.objects.filter(actions__kind="finish", actions__undone_at=None).distinct():
            undo.settle(trip)
        for trip in Trip.objects.all():
            undo.find_lost(trip)
    Job.objects.filter(kind__in=(Job.LAND, Job.JOURNEY, *Job.STOPPABLE), state=Job.STOPPING).update(state=Job.STOPPED, message="")
    # Nothing is lost when finding people or things is interrupted, so it just goes on.
    Job.objects.filter(state=Job.RUNNING, kind__in=Job.QUIET).update(state=Job.QUEUED)
    Job.objects.filter(state=Job.RUNNING).update(state=Job.FAILED, error="Interrupted. Start it again to continue.")


def next_job():
    waiting = Job.objects.filter(state=Job.QUEUED).order_by("id")
    return waiting.exclude(kind__in=Job.QUIET).first() or waiting.first()


def look_quietly(job):
    """Finds people or things beside everything else: it only reads previews, and it goes back in line when another task shows up."""
    look = {Job.FACES: faces.find, Job.THINGS: search.learn}[job.kind]
    done = look(job.trip, progress_for(job), lambda: Job.objects.filter(state=Job.QUEUED).exclude(kind__in=Job.QUIET).exists())
    return (Job.DONE, done) if done else (Job.QUEUED, {})


class Command(BaseCommand):
    help = "Runs imports, analysis and exports one at a time."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Stop when the queue is empty")

    def handle(self, once=False, **options):
        helper.build()
        while True:
            try:
                recover()
                return self.work(once)
            except Exception:
                if once:
                    raise
                # Like when the disk is so full that it can't even be noted. Nobody would start the worker again, so once it works this goes on as after the app was closed.
                traceback.print_exc()
                connection.close()
                sources.get(Source.PHONE).tried.clear()
                time.sleep(5)

    def work(self, once):
        analysis.forget_places()
        # Only the first time after an update, for photos from before there were colors.
        colors, copy_at = True, 0
        while True:
            job = next_job() or sources.get(Source.PHONE).queue()
            if not job and colors:
                # A few at a time, so a new task never waits long.
                colors = analysis.add_colors()
                continue
            if not job and time.monotonic() >= copy_at:
                copy_at = time.monotonic() + (60 if copies.daily() else 3600)
                continue
            if not job:
                if once:
                    return
                adobe.rest()
                time.sleep(0.5)
                continue
            if not start(job):
                continue
            try:
                if job.kind in Job.QUIET:
                    state, result = look_quietly(job)
                else:
                    with files.exclusive(wait=True):
                        state, result = Job.DONE, run(job)
                        # Someone may format their card once this says it's done.
                        files.settled()
                end(job, state=state, result=result, message="")
            except UserError as e:
                end(job, state=Job.FAILED, error=str(e), **({"result": {"problems": e.problems}} if e.problems else {}))
            except Exception as e:
                traceback.print_exc()
                full = isinstance(e, OSError) and e.errno == errno.ENOSPC or "disk is full" in str(e)
                end(job, state=Job.FAILED, error="The disk is full. Free some space, then try again." if full else f"Unexpected problem: {e}")
