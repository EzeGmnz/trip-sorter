"""Does slow work on a few threads, a little before it's asked for, while the one that asks does everything that needs an order.

Finishing a trip draws its pictures this way. Nothing here touches the database, and what comes out doesn't depend on which thread is quickest.
"""
import threading
from concurrent.futures import ThreadPoolExecutor

# Leaves room on the Mac for whoever is sorting meanwhile, as `analysis.WORKERS` does.
THREADS = 4
# How many can be ready and waiting, so a long video in between doesn't fill the disk.
READY = 4
# How many pixels are worked on at once. One picture larger than this goes alone.
MOST = 110_000_000


class Ahead:
    """`jobs` gives (key, pixels, what `work` gets) in the order they'll be asked for. It's read by whoever asks, never by a thread."""

    def __init__(self, work, jobs):
        self.work, self.jobs, self.started = work, iter(jobs), {}
        self.pool, self.free, self.busy = ThreadPoolExecutor(THREADS, "ahead"), threading.Condition(), 0

    def close(self):
        """Wait for what's being worked on, and leave the rest."""
        self.pool.shutdown(cancel_futures=True)

    def go_on(self):
        while len(self.started) < THREADS + READY and (job := next(self.jobs, None)):
            key, pixels, args = job
            self.started[key] = self.pool.submit(self.run, pixels, args)

    def run(self, pixels, args):
        with self.free:
            self.free.wait_for(lambda: not self.busy or self.busy + pixels <= MOST)
            self.busy += pixels
        try:
            return self.work(*args)
        finally:
            with self.free:
                self.busy -= pixels
                self.free.notify_all()

    def take(self, key):
        """The future for this one, or nothing if it wasn't in `jobs`. From then on the next ones can start."""
        self.go_on()
        found = self.started.pop(key, None)
        self.go_on()
        return found
