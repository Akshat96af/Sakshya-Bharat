"""How much of a long job is done, for the website's loading bar. In memory only: never written to the process log,
the store or any file, and it never changes what is read or computed.

    progress.plan([(name, units), ...], tail=0.3)   the files about to be read, each weighted by its measured cost
    progress.begin(i, name)                          item i starts; the item before it is credited
    progress.note("model start")                     what an item is waiting on (None clears it)
    progress.end()                                   credits the open item (end of the loop, or of the tail)
    with progress.sink(fn) as tracker: ...           installs a receiver for this thread; fn(state) on each change

begin(TAIL, ...) opens the slice after the files (working out the trail and the split). Without a sink every call
does nothing, so the command line, the tests and the start-up reading behave exactly as before. The rules
(context/research/2026-12-23_loading-progress-design.md section 2): an item gets its units only when it ends, so a
file that runs long holds the bar and never takes from the next; the percent never goes down; it stays at 99 or
below while the job runs (100 is set once, by whoever ends the job). An error in the receiver is caught and ignored.

Units are the median seconds measured on the team PC (2026-12-23_loading-progress-timing.md): a picture not in the
OCR cache 2.5, the OCR model start 9 more (on the first such picture when the worker is not running), anything else
0.05, the trail and the split 0.3.
"""

from __future__ import annotations

import math
from contextlib import contextmanager
from contextvars import ContextVar

PICTURE_NEW = 2.5          # a picture not in the OCR cache
MODEL_START = 9.0          # the OCR worker starting, added to the first uncached picture when it is not running
OTHER = 0.05               # a cached picture, a CSV/XLSX, a text PDF, a complaint, anything else
TRAIL = 0.3                # working out the trail and the split (pipeline.recompute)
TAIL = -1                  # begin(TAIL, ...): the slice after the files
CAP = 99                   # the most shown while the job runs

_current: ContextVar[Tracker | None] = ContextVar("sakshya_progress", default=None)


class Tracker:
    """One job's progress. Read its fields (percent, item, items, note); change it only through the functions."""

    def __init__(self, fn):
        self.fn = fn
        self.units: list[float] = []
        self.tail = 0.0
        self.credited: set[int] = set()
        self.open: int | None = None
        self.percent = 0
        self.item = 0                       # 1-based: the file being read now (0 before the first)
        self.items = 0
        self.note: str | None = None

    def state(self) -> dict:
        """percent: the work done. next: the percent once the open item ends (the page's bar may creep towards it
        while the item runs, never past it). expect: the open item's units, which are its measured median seconds."""
        nxt, expect = self.percent, 0.0
        if self.open is not None and self._valid(self.open):
            expect = self.tail if self.open == TAIL else self.units[self.open]
            nxt = max(self.percent, min(CAP, math.floor(100 * (self._done() + expect) / self._total() + 1e-9)))
        return {"percent": self.percent, "next": nxt, "expect": round(expect, 2), "item": self.item,
                "items": self.items, "note": self.note}

    def _total(self) -> float:
        return (sum(self.units) + self.tail) or 1.0

    def _done(self) -> float:
        return sum(self.tail if k == TAIL else self.units[k] for k in self.credited)

    def _emit(self) -> None:
        try:
            self.fn(self.state())
        except Exception:  # noqa: BLE001 - the receiver never stops the reading
            pass

    def _valid(self, i) -> bool:
        return i == TAIL and self.tail > 0 or isinstance(i, int) and 0 <= i < len(self.units)

    def _credit(self, i) -> None:
        if i is None or not self._valid(i):
            return
        self.credited.add(i)
        if sum(self.units) + self.tail > 0:
            self.percent = max(self.percent, min(CAP, math.floor(100 * self._done() / self._total() + 1e-9)))

    def plan(self, items, tail: float = 0.0) -> None:
        self.units = [max(0.0, float(u)) for _name, u in items]
        self.tail = max(0.0, float(tail))
        self.credited, self.open, self.item, self.items, self.note = set(), None, 0, len(self.units), None
        self._emit()

    def begin(self, i: int, _name: str = "") -> None:
        if not self._valid(i):
            return
        self._credit(self.open)
        self.open, self.note = i, None
        if i != TAIL:
            self.item = i + 1
        self._emit()

    def set_note(self, text: str | None) -> None:
        self.note = text
        self._emit()

    def end(self) -> None:
        self._credit(self.open)
        self.open, self.note = None, None
        self._emit()


def _call(method: str, *args) -> None:
    t = _current.get()
    if t is None:
        return
    try:
        getattr(t, method)(*args)
    except Exception:  # noqa: BLE001 - progress never stops the reading
        pass


def active() -> bool:
    """True when a receiver is installed for this thread (only then is a plan worth working out)."""
    return _current.get() is not None


def plan(items, tail: float = 0.0) -> None:
    _call("plan", items, tail)


def begin(i: int, name: str = "") -> None:
    _call("begin", i, name)


def note(text: str | None) -> None:
    _call("set_note", text)


def end() -> None:
    _call("end")


@contextmanager
def sink(fn):
    """Install a receiver for this thread (the website's job record, or a test's recorder)."""
    t = Tracker(fn)
    token = _current.set(t)
    try:
        yield t
    finally:
        _current.reset(token)


if __name__ == "__main__":                       # the module's own check: python -m sakshya_trail.progress
    seen: list[dict] = []
    with sink(seen.append) as tr:
        plan([("picture.jpg", PICTURE_NEW + MODEL_START), ("statement.csv", OTHER)], tail=TRAIL)
        begin(0, "picture.jpg")
        note("model start")
        begin(1, "statement.csv")
        end()
        begin(TAIL, "trail")
        end()
    pcts = [s["percent"] for s in seen]
    assert pcts == sorted(pcts) and pcts[-1] == CAP, pcts
    print("progress: percent", " -> ".join(map(str, dict.fromkeys(pcts))), "(100 is set when the job ends)")
