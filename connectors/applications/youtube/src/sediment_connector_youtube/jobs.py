"""Save jobs: downloads run one at a time in the background while the UI polls."""

import functools
import itertools
import queue
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final, Literal

from sediment_connector import JSONValue

KEPT_FINISHED: Final = 50
"""Finished jobs remembered for the UI."""

type JobState = Literal["queued", "running", "done", "failed"]
type SaveFunction = Callable[[str, Callable[[float], None]], None]
"""Saves a video id, reporting progress between 0 and 1."""


@dataclass
class Job:
    """One save request."""

    id: int
    video: str
    state: JobState = "queued"
    progress: float = 0.0
    error: str | None = None
    card: dict[str, JSONValue] | None = None
    """What the UI shows of the video while it downloads (title, thumbnail...)."""

    def to_json(self) -> dict[str, JSONValue]:
        """JSON shape returned by the API."""
        return {
            "id": self.id,
            "video": self.video,
            "state": self.state,
            "progress": round(self.progress, 3),
            "error": self.error,
            "card": self.card,
        }


class SaveQueue:
    """Runs save jobs sequentially on one worker thread (a Pi has little bandwidth to share)."""

    def __init__(self, save: SaveFunction) -> None:
        self._save = save
        self._jobs: dict[int, Job] = {}
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        self._pending: queue.Queue[Job] = queue.Queue()
        threading.Thread(target=self._work, name="save-jobs", daemon=True).start()

    def submit(self, video: str, card: dict[str, JSONValue] | None = None) -> Job:
        """Queue `video`, unless it is already queued or running."""
        with self._lock:
            for job in self._jobs.values():
                if job.video == video and job.state in ("queued", "running"):
                    return job
            job = Job(id=next(self._ids), video=video, card=card)
            self._jobs[job.id] = job
        self._pending.put(job)
        return job

    def snapshot(self) -> list[dict[str, JSONValue]]:
        """All known jobs, newest first."""
        with self._lock:
            return [job.to_json() for job in sorted(self._jobs.values(), key=lambda j: -j.id)]

    def wait_idle(self, timeout: float | None = None) -> None:
        """Block until every submitted job has finished (for tests)."""
        done = threading.Event()

        def check() -> None:
            self._pending.join()
            done.set()

        threading.Thread(target=check, daemon=True).start()
        done.wait(timeout)

    def _work(self) -> None:
        while True:
            job = self._pending.get()
            self._set(job, state="running")
            try:
                self._save(job.video, functools.partial(self._report, job))
            except Exception as error:
                self._set(job, state="failed", error=_message(error))
            else:
                self._set(job, state="done", progress=1.0)
            finally:
                self._forget_old()
                self._pending.task_done()

    def _report(self, job: Job, fraction: float) -> None:
        self._set(job, progress=fraction)

    def _set(
        self,
        job: Job,
        *,
        state: JobState | None = None,
        progress: float | None = None,
        error: str | None = None,
    ) -> None:
        with self._lock:
            if state is not None:
                job.state = state
            if progress is not None:
                job.progress = max(0.0, min(1.0, progress))
            if error is not None:
                job.error = error

    def _forget_old(self) -> None:
        with self._lock:
            finished = [j for j in self._jobs.values() if j.state in ("done", "failed")]
            for job in sorted(finished, key=lambda j: j.id)[:-KEPT_FINISHED]:
                del self._jobs[job.id]


def _message(error: Exception) -> str:
    text = str(error).removeprefix("ERROR: ").strip()
    return text.split(" Use --cookies", 1)[0].strip() or type(error).__name__
