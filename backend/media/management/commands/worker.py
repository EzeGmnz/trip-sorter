import time
import traceback

from django.core.management.base import BaseCommand

from media import analysis, faces, files, finish, google, helper, importer, parts, sources, space
from media.auth import UserError
from media.models import Job, Source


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
            with analysis.alongside(source.trip):
                result = importer.run(source, progress, job.params.get("only"))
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
        return result
    if job.kind == Job.PARTS:
        return parts.find(job.trip, progress, again=job.params.get("again", False))
    if job.kind == "erase":
        return space.erase(job.trip, job.params["ids"], progress)
    if job.kind == "finish":
        return finish.finish(job.trip, progress, job.params.get("by"))
    return {"upload": google.upload, "check": space.check}[job.kind](job.trip, progress)


def prepare(job):
    """Get what an import brought ready to sort. An import that's gone back to uses the same task again."""
    if not job.trip.jobs.filter(kind="analyze", state=Job.DONE, id__gt=job.id).update(state=Job.QUEUED):
        Job.objects.create(trip=job.trip, kind="analyze")


def together(before, now):
    """What a phone sent so far. Other imports run once, so for them there's nothing before."""
    lost = {k: before.get("lost", {}).get(k, 0) + now.get("lost", {}).get(k, 0) for k in {**before.get("lost", {}), **now.get("lost", {})}}
    return {**now, **{k: before.get(k, 0) + now[k] for k in ("added", "duplicates")}, "problems": now["problems"], **({"lost": lost} if lost else {})}


def next_job():
    waiting = Job.objects.filter(state=Job.QUEUED).order_by("id")
    return waiting.exclude(kind=Job.FACES).first() or waiting.first()


def find_people(job):
    """Runs beside everything else: it only reads previews, and it goes back in line when another task shows up."""
    done = faces.find(job.trip, progress_for(job), lambda: Job.objects.filter(state=Job.QUEUED).exclude(kind=Job.FACES).exists())
    return (Job.DONE, done) if done else (Job.QUEUED, {})


class Command(BaseCommand):
    help = "Runs imports, analysis and exports one at a time."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Stop when the queue is empty")

    def handle(self, once=False, **options):
        helper.build()
        # Nothing is lost when finding people is interrupted, so it just goes on.
        Job.objects.filter(state=Job.RUNNING, kind=Job.FACES).update(state=Job.QUEUED)
        Job.objects.filter(state=Job.RUNNING).update(state=Job.FAILED, error="Interrupted. Start it again to continue.")
        # Only the first time after an update, for photos from before there were colors.
        colors = True
        while True:
            job = next_job() or sources.get(Source.PHONE).queue()
            if not job and colors:
                # A few at a time, so a new task never waits long.
                colors = analysis.add_colors()
                continue
            if not job:
                if once:
                    return
                time.sleep(0.5)
                continue
            Job.objects.filter(id=job.id).update(state=Job.RUNNING)
            try:
                if job.kind == Job.FACES:
                    state, result = find_people(job)
                else:
                    with files.exclusive(wait=True):
                        state, result = Job.DONE, run(job)
                Job.objects.filter(id=job.id).update(state=state, result=result, message="")
            except UserError as e:
                Job.objects.filter(id=job.id).update(state=Job.FAILED, error=str(e))
            except Exception as e:
                traceback.print_exc()
                Job.objects.filter(id=job.id).update(state=Job.FAILED, error=f"Unexpected problem: {e}")
