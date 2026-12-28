import time
import traceback

from django.core.management.base import BaseCommand

from media import analysis, files, finish, google, helper, importer, space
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
        result = importer.run(source, progress)
        Job.objects.create(trip=job.trip, kind="analyze")
        return result
    if job.kind == "erase":
        return space.erase(job.trip, job.params["ids"], progress)
    return {"analyze": analysis.analyze, "finish": finish.finish, "upload": google.upload, "check": space.check}[job.kind](job.trip, progress)


class Command(BaseCommand):
    help = "Runs imports, analysis and exports one at a time."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Stop when the queue is empty")

    def handle(self, once=False, **options):
        helper.build()
        Job.objects.filter(state=Job.RUNNING).update(state=Job.FAILED, error="Interrupted. Start it again to continue.")
        while True:
            job = Job.objects.filter(state=Job.QUEUED).order_by("id").first()
            if not job:
                if once:
                    return
                time.sleep(0.5)
                continue
            Job.objects.filter(id=job.id).update(state=Job.RUNNING)
            try:
                with files.exclusive(wait=True):
                    result = run(job)
                Job.objects.filter(id=job.id).update(state=Job.DONE, result=result, message="")
            except UserError as e:
                Job.objects.filter(id=job.id).update(state=Job.FAILED, error=str(e))
            except Exception as e:
                traceback.print_exc()
                Job.objects.filter(id=job.id).update(state=Job.FAILED, error=f"Unexpected problem: {e}")
