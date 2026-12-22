"""PaddleOCR in its own process, so a crash or a hang inside the engine never takes the app down.

    worker = OcrWorker()                one per app process, started on the first picture
    reading = worker.read(path)         {"engine", "engine_model", "seconds", "notes", "check", "result"}
                                        or raises WorkerFailed (the caller then tries Tesseract)

Protocol: one JSON line per request on the worker's stdin ({"id", "path", "sha256", "engines"}, or {"id", "probe":
"network"}) and one JSON line per answer on its stdout ({"id", "ok", "reading" or "error" or "blocked", "offline",
"network_attempts"}). The worker reads the file's bytes once, checks them against the sha256 the case recorded,
and reads those same bytes, so a file swapped after it was checked is refused, not read. It blocks the network
before it loads the engine (offline.py), and every answer lists what tried to reach it (it should be nothing).
Anything the engine prints goes to a log file, never into the protocol. A request that takes longer
than its time limit, or a worker that exits, kills the worker and everything it started; the next picture starts a
fresh one. After MAX_FAILURES failures in a row (a crash, a hang, or an engine that could not read) the engine is not
used again until the app restarts.

    python -m sakshya_trail.ocr_worker          (started by OcrWorker; not run by people)
"""

from __future__ import annotations

import hashlib
import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1]
FIRST_TIMEOUT_S = 120.0   # model load (about 8 s on the team laptop) and the first picture
TIMEOUT_S = 45.0          # each later picture (about 2 to 3 s on the team laptop)
MAX_FAILURES = 2


class WorkerFailed(RuntimeError):
    """The worker could not read this picture: it crashed, hung, or the engine failed."""


def _reading_json(rd) -> dict:
    return {"engine": rd.engine, "engine_model": rd.provenance.model if rd.provenance else None,
            "seconds": round(rd.seconds, 3), "notes": list(rd.notes), "check": rd.check,
            "result": rd.result.model_dump(mode="json")}


def serve() -> None:
    """The worker's loop. Answers go to a private copy of stdout; fd 1 is then pointed at stderr, so text the
    engine prints (Python or native) can never be mistaken for an answer."""
    proto = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    from sakshya_trail import offline

    attempts = offline.block()                                   # before the engine loads: it never goes online
    from sakshya_trail import ocr  # loads PaddleOCR lazily, on the first picture

    for line in sys.stdin:
        try:
            req = json.loads(line)
        except ValueError:
            continue
        try:
            if req.get("probe") == "network":
                reply = {"id": req.get("id"), "ok": True, "blocked": offline.probe()}
            else:
                data = Path(req["path"]).read_bytes()            # read once: the bytes checked are the bytes read
                if req.get("sha256") and hashlib.sha256(data).hexdigest() != req["sha256"]:
                    raise ValueError("the file changed after the case recorded it (sha256 differs); it was not read")
                engines = tuple(req.get("engines") or ("paddleocr",))
                reply = {"id": req.get("id"), "ok": True, "reading": _reading_json(ocr.read_image(data, engines))}
        except Exception as e:  # noqa: BLE001 - reported to the app, which falls back
            reply = {"id": req.get("id"), "ok": False, "error": f"{type(e).__name__}: {e}"}
        reply.update(offline=offline.is_blocked(), network_attempts=list(attempts))
        proto.write(json.dumps(reply) + "\n")
        proto.flush()


class OcrWorker:
    """Client side: starts the worker, sends one picture at a time, enforces the time limits."""

    def __init__(self, cmd: list[str] | None = None, log_path: Path | None = None,
                 first_timeout: float = FIRST_TIMEOUT_S, timeout: float = TIMEOUT_S):
        self.cmd = cmd or [sys.executable, "-m", "sakshya_trail.ocr_worker"]
        self.log_path = log_path
        self.first_timeout, self.timeout = first_timeout, timeout
        self.proc: subprocess.Popen | None = None
        self.answers: queue.Queue | None = None
        self.failures = 0
        self.disabled: str | None = None
        self.served = 0
        self.started_at: float | None = None
        self.offline: bool | None = None           # the last answer said the network was blocked in the worker
        self.network_attempts: list[str] = []      # what the engine tried to reach (refused); should stay empty
        self._seq = 0
        self._lock = threading.Lock()

    # ------------------------------------------------------------ process

    def _start(self) -> None:
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        env["PYTHONPATH"] = str(CODE_DIR) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        log = open(self.log_path, "ab") if self.log_path else subprocess.DEVNULL  # noqa: SIM115 - child keeps it
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.proc = subprocess.Popen(self.cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
                                     cwd=CODE_DIR, env=env, creationflags=flags)
        if log is not subprocess.DEVNULL:
            log.close()                                          # the child has its own handle
        self.answers = queue.Queue()
        threading.Thread(target=self._pump, args=(self.proc, self.answers), daemon=True,
                         name="ocr-worker-reader").start()
        self.served = 0
        self.started_at = time.monotonic()

    @staticmethod
    def _pump(proc: subprocess.Popen, answers: queue.Queue) -> None:
        for line in proc.stdout:
            answers.put(line)
        answers.put(None)                                        # the worker exited

    def stop(self) -> None:
        """Stop the worker and everything it started. On Windows a venv's python.exe is a launcher that runs the
        real interpreter as its child, so the whole tree is ended (taskkill /T), then the launcher itself."""
        if self.proc is not None and self.proc.poll() is None:
            if sys.platform == "win32":
                try:
                    subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.proc.pid)], capture_output=True,
                                   timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                except (OSError, subprocess.TimeoutExpired):
                    pass
            if self.proc.poll() is None:
                self.proc.kill()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass
        self.proc = None

    def pid(self) -> int | None:
        return self.proc.pid if self.proc is not None and self.proc.poll() is None else None

    def _fail(self, why: str):
        self.stop()
        self.failures += 1
        if self.failures >= MAX_FAILURES:
            self.disabled = f"{why}; not used again until the app restarts"
        raise WorkerFailed(why)

    # ------------------------------------------------------------ one picture

    def read(self, path: Path, engines: tuple[str, ...] = ("paddleocr",), sha256: str | None = None) -> dict:
        """The engine's reading of one picture. With sha256, the worker refuses a file whose bytes differ."""
        reply = self._ask({"path": str(path), "sha256": sha256, "engines": list(engines)})
        if not reply.get("ok"):
            self.failures += 1
            if self.failures >= MAX_FAILURES:
                self.disabled = f"{reply.get('error')}; not used again until the app restarts"
            raise WorkerFailed(str(reply.get("error")))
        reading = reply["reading"]
        if reading.get("engine") is None:                        # the engine could not read (or not load)
            self.failures += 1
            if self.failures >= MAX_FAILURES:
                why = "; ".join(reading.get("notes") or []) or "the engine could not read two pictures in a row"
                self.disabled = f"{why}; not used again until the app restarts"
        else:
            self.failures = 0
        return reading

    def probe_network(self) -> bool:
        """Ask the worker to try a connection: True when it was refused by the worker's network block."""
        return bool(self._ask({"probe": "network"}).get("blocked"))

    def _ask(self, request: dict) -> dict:
        with self._lock:
            if self.disabled:
                raise WorkerFailed(self.disabled)
            if self.proc is None or self.proc.poll() is not None:
                self._start()
            self._seq += 1
            rid = self._seq
            limit = self.first_timeout if self.served == 0 else self.timeout
            try:
                self.proc.stdin.write((json.dumps({"id": rid, **request}) + "\n").encode("utf-8"))
                self.proc.stdin.flush()
            except OSError as e:
                self._fail(f"the OCR worker could not be reached ({e})")
            deadline = time.monotonic() + limit
            while True:
                left = deadline - time.monotonic()
                if left <= 0:
                    self._fail(f"the OCR engine gave no answer within {limit:.0f} s")
                try:
                    line = self.answers.get(timeout=left)
                except queue.Empty:
                    continue
                if line is None:
                    self._fail(f"the OCR worker stopped (exit code {self.proc.poll()})")
                try:
                    reply = json.loads(line)
                except ValueError:
                    continue
                if reply.get("id") == rid:
                    break
            self.served += 1
            self.offline = reply.get("offline") is True
            self.network_attempts = list(reply.get("network_attempts") or [])
            return reply


if __name__ == "__main__":
    serve()
