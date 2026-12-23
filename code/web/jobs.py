"""The website's long jobs and how much of each is done, for the loading bar. In memory only: nothing here is
written to the process log, a store or any file, and a job's record never changes what the engine reads or computes.

    with jobs.track(case_id, "first_open", token): ...   the engine's progress (sakshya_trail/progress.py) goes here
    jobs.snapshot(case_id, token)                          the answer of GET /api/case/<id>/progress?job=<token>
    jobs.running()                                         every running job (GET /api/progress, a reloaded page)
    jobs.attach_error(case_id, token, err, state)          the error the request's handler built, once

Jobs have their own lock, never the server's LOCK, so the progress routes answer while a case is being read. Lock
order: LOCK may be held when this lock is taken, never the other way round. One job per case (the server reads one
case at a time); "_site" holds the Developer panel's Reset. Finished jobs are dropped after KEEP_S seconds.

Answer (context/research/2026-12-23_loading-progress-design.md section 3.1):
    {"case", "kind": first_open|read_new|reread|reset, "state": queued|running|done|failed|refused, "percent",
     "item", "items", "note", "updated", "error"}
A token this server has not seen, or a finished job asked for without its token, answers "queued" with percent 0.
"""

from __future__ import annotations

import math
import re
import threading
import time
from contextlib import contextmanager

from sakshya_trail import progress
from sakshya_trail.common import now_ist

SITE = "_site"                     # the Developer panel's Reset: not a case
KEEP_S = 600.0                     # a finished job is answered for this long, then dropped
TOKEN = re.compile(r"[A-Za-z0-9-]{1,40}")
ENDED = ("done", "failed", "refused")

_lock = threading.Lock()
JOBS: dict[str, Job] = {}


def clean_token(value) -> str | None:
    """The page's X-Job token: at most 40 characters of letters, digits and '-', anything else ignored (None)."""
    return value if isinstance(value, str) and TOKEN.fullmatch(value) else None


def _now() -> str:
    return now_ist().isoformat()


class Job:
    def __init__(self, case_id: str, kind: str, token: str | None):
        self.case, self.kind, self.token = case_id, kind, token
        self.state, self.percent, self.item, self.items, self.note = "running", 0, 0, 0, None
        self.next, self.expect = 0, 0.0           # where the open item takes the bar, and its median seconds
        self.updated, self.error, self.ended = _now(), None, None

    def answer(self) -> dict:
        return {"case": self.case, "kind": self.kind, "state": self.state, "percent": self.percent,
                "next": max(self.next, self.percent), "expect": self.expect, "item": self.item, "items": self.items,
                "note": self.note, "updated": self.updated, "error": self.error}

    def _take(self, st: dict) -> None:                       # from the engine's progress sink
        with _lock:
            if self.state != "running":
                return
            self.percent = max(self.percent, min(progress.CAP, int(st.get("percent") or 0)))
            self.item, self.items, self.note = int(st.get("item") or 0), int(st.get("items") or 0), st.get("note")
            self.next = max(self.percent, min(progress.CAP, int(st.get("next") or 0)))
            self.expect = max(0.0, float(st.get("expect") or 0.0))
            self.updated = _now()

    def count(self, i: int, n: int) -> None:
        """Item i of n is starting (Reset: "Reading case i of n"); the ones before it are done."""
        with _lock:
            if self.state != "running" or n <= 0:
                return
            self.item, self.items, self.note = i, n, None
            self.percent = max(self.percent, min(progress.CAP, math.floor(100 * (i - 1) / n)))
            self.next, self.expect = max(self.percent, min(progress.CAP, math.floor(100 * i / n))), 1.0  # ~1 s a case
            self.updated = _now()


def queued(case_id: str) -> dict:
    return {"case": case_id, "kind": None, "state": "queued", "percent": 0, "next": 0, "expect": 0.0, "item": 0,
            "items": 0, "note": None, "updated": None, "error": None}


def _drop_old() -> None:                                      # called with _lock held
    old = time.monotonic() - KEEP_S
    for k in [k for k, j in JOBS.items() if j.ended is not None and j.ended < old]:
        del JOBS[k]


def _register(job: Job) -> None:
    with _lock:
        _drop_old()
        JOBS[job.case] = job


def _finish(job: Job, state: str) -> None:
    with _lock:
        if job.state == "running":
            job.state, job.note, job.ended, job.updated = state, None, time.monotonic(), _now()
            if state == "done":
                job.percent = 100                             # the only place 100 is set


@contextmanager
def track(case_id: str, kind: str, token: str | None, *, engine: bool = True, lazy: bool = False):
    """A long job of this request. engine: the engine's progress (read.run's plan) moves the bar; without it the
    caller moves it with job.count(i, n). lazy: the job is shown only once the engine plans a reading (a page
    view that turns out to be a first open), so a page view that reads nothing leaves no job behind."""
    job = Job(case_id, kind, clean_token(token))
    if not lazy:
        _register(job)
    seen = [not lazy]

    def take(st: dict) -> None:
        if not seen[0]:
            seen[0] = True
            _register(job)
        job._take(st)

    try:
        if engine:
            with progress.sink(take):
                yield job
        else:
            yield job
    except BaseException:
        _finish(job, "failed")
        raise
    _finish(job, "done")


def attach_error(case_id: str, token: str | None, err: dict, state: str = "failed") -> None:
    """The error the handler built once (its error_id is the one in the reply), or a refusal (state "refused")."""
    with _lock:
        job = JOBS.get(case_id)
        if job is None or job.token != clean_token(token) or job.state not in ("running", "failed") or job.error:
            return
        job.state, job.error, job.note, job.updated = state, err, None, _now()
        if job.ended is None:
            job.ended = time.monotonic()


def snapshot(case_id: str, token: str | None = None) -> dict:
    """With a token: that job, or "queued" if it has not started here. Without one (a reloaded page): only a
    running job, never a finished one."""
    token = clean_token(token)
    with _lock:
        _drop_old()
        job = JOBS.get(case_id)
        if job is not None and (job.token == token if token else job.state == "running"):
            return job.answer()
    return queued(case_id)


def running() -> list[dict]:
    with _lock:
        _drop_old()
        return [j.answer() for j in JOBS.values() if j.state == "running"]


def clear_cases() -> None:
    """Reset: every case's job record goes (the cases are back to Not started); the Reset's own stays."""
    with _lock:
        for k in [k for k in JOBS if k != SITE]:
            del JOBS[k]
