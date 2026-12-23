"""The loading bar's routes (web/jobs.py, web/server.py): GET /api/case/<id>/progress?job=<token> and GET /api/progress
answer from memory, never take the server's LOCK, and follow the job the page started with its X-Job token.

The long jobs here are stand-ins that wait on a threading.Event, so no OCR runs. The base address is
http://127.0.0.1:<port>: urllib to "localhost" tries ::1 first and costs about 2 s a call on the team PC.

Run: pytest -q tests/test_web_progress.py
"""

import json
import socket
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from app import case as cs
from sakshya_trail import pipeline, progress
from web import auth, jobs
from web import server as web

CASES = Path(__file__).resolve().parents[1] / "data" / "extra_reference" / "cases"
BY = "Inspector Test Officer"
ID, PASSWORD = "TEST-0001", "test-password-1"


class Site:
    def __init__(self, base: str, cookie: str, runs: Path):
        self.base, self.cookie, self.runs = base, cookie, runs

    def call(self, path, body=None, headers=None, signed_in=True, timeout=60):
        extra = {"Cookie": self.cookie} if signed_in else {}
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json", **extra, **(headers or {})},
                                     method="POST" if body is not None else "GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            data = e.read()
            try:
                return e.code, json.loads(data)
            except ValueError:
                return e.code, data

    def progress(self, case="C01", token=None):
        code, body = self.call(f"/api/case/{case}/progress" + (f"?job={token}" if token else ""), timeout=5)
        assert code == 200, body
        return body

    def wait_for(self, case, token, state="running", within=20.0):
        end = time.monotonic() + within
        while time.monotonic() < end:
            p = self.progress(case, token)
            if p["state"] == state:
                return p
            time.sleep(0.05)
        raise AssertionError(f"{case} job {token} never became {state}: {p}")


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setenv("SAKSHYA_CASES", str(CASES))
    monkeypatch.setenv("SAKSHYA_RUNS", str(tmp_path / "runs"))
    monkeypatch.setenv("SAKSHYA_OFFICERS", str(tmp_path / "officers.json"))
    auth.add(ID, BY, "Test station", PASSWORD)
    jobs.JOBS.clear()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    req = urllib.request.Request(base + "/api/signin", data=json.dumps({"id": ID, "password": PASSWORD}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=60) as r:
        cookie = r.headers.get("Set-Cookie", "").split(";")[0]
    assert cookie
    yield Site(base, cookie, tmp_path / "runs")
    srv.shutdown()
    srv.server_close()
    jobs.JOBS.clear()


def in_thread(fn, *args, **kw):
    out = {}

    def run():
        out["result"] = fn(*args, **kw)

    th = threading.Thread(target=run, daemon=True)
    th.start()
    return th, out


@pytest.fixture
def slow_open(monkeypatch):
    """A first open that plans 4 files, reads 2, then waits until the test lets it go on (then reads the case)."""
    go = threading.Event()
    real = pipeline.run_folder

    def run_folder(case_dir, runs_dir=None):
        progress.plan([("a.jpg", 2.5), ("b.jpg", 2.5), ("c.csv", 2.5), ("d.csv", 2.5)])
        progress.begin(0, "a.jpg")
        progress.begin(1, "b.jpg")
        progress.begin(2, "c.csv")
        progress.note("model start")
        assert go.wait(30), "the test never let the reading go on"
        return real(case_dir, runs_dir=runs_dir)

    monkeypatch.setattr(pipeline, "run_folder", run_folder)
    yield go
    go.set()


# ---------------------------------------------------------------- guards

def test_signed_out_is_401_and_a_wrong_host_is_421(site):
    for path in ("/api/case/C01/progress", "/api/progress"):
        code, body = site.call(path, signed_in=False)
        assert code == 401 and body["signin"]
        code, _ = site.call(path, headers={"Host": "evil.example"})
        assert code == 421


def test_the_progress_routes_answer_while_another_request_holds_the_lock(site):
    held, release = threading.Event(), threading.Event()

    def hold():
        with web.LOCK:
            held.set()
            release.wait(30)

    th = threading.Thread(target=hold, daemon=True)
    th.start()
    assert held.wait(5)
    try:
        started = time.monotonic()
        assert site.progress("C01", "tok-1")["state"] == "queued"
        code, body = site.call("/api/progress", timeout=5)
        assert code == 200 and body == {"jobs": []}
        assert time.monotonic() - started < 3
    finally:
        release.set()
        th.join(5)


def test_a_token_never_seen_and_a_bad_token_answer_queued(site):
    p = site.progress("C01", "never-seen")
    assert p == {"case": "C01", "kind": None, "state": "queued", "percent": 0, "next": 0, "expect": 0.0, "item": 0,
                 "items": 0, "note": None, "updated": None, "error": None}
    assert site.progress("C01", "not%20a%20token!")["state"] == "queued"
    assert jobs.clean_token("x" * 41) is None and jobs.clean_token("ab-12") == "ab-12"


# ---------------------------------------------------------------- first open

def test_a_first_open_shows_running_then_done_and_a_stale_job_is_never_given_to_another(site, slow_open):
    th, out = in_thread(site.call, "/api/case/C01/step/files", headers={"X-Job": "open-1"})
    p = site.wait_for("C01", "open-1")
    assert p["kind"] == "first_open" and p["items"] == 4 and p["item"] == 3 and p["note"] == "model start"
    assert p["percent"] == 50 and p["updated"] and p["error"] is None
    assert site.progress("C01")["state"] == "running"                   # a reloaded page sees the running job
    code, body = site.call("/api/progress", timeout=5)
    assert code == 200 and [(j["case"], j["state"]) for j in body["jobs"]] == [("C01", "running")]
    assert site.progress("C01", "someone-else")["state"] == "queued"
    slow_open.set()
    th.join(60)
    assert out["result"][0] == 200
    done = site.progress("C01", "open-1")
    assert (done["state"], done["percent"], done["note"]) == ("done", 100, None)
    assert site.progress("C01", "a-new-token")["state"] == "queued"     # a finished job: only to its own token
    assert site.progress("C01")["state"] == "queued"
    assert site.call("/api/progress", timeout=5)[1] == {"jobs": []}


def test_a_page_view_that_reads_nothing_leaves_no_job(site):
    assert site.call("/api/case/C01/step/files", headers={"X-Job": "first"})[0] == 200
    assert site.progress("C01", "first")["state"] == "done"
    assert site.call("/api/case/C01/step/trail", headers={"X-Job": "view-2"})[0] == 200
    assert site.progress("C01", "view-2")["state"] == "queued"           # no reading: no job
    assert site.progress("C01", "first")["state"] == "done"              # the first open's record stays


def test_the_percent_never_goes_down_between_polls(site, slow_open):
    th, _ = in_thread(site.call, "/api/case/C01/step/files", headers={"X-Job": "mono"})
    site.wait_for("C01", "mono")
    seen = [site.progress("C01", "mono")["percent"] for _ in range(5)]
    slow_open.set()
    th.join(60)
    seen.append(site.progress("C01", "mono")["percent"])
    assert seen == sorted(seen) and seen[-1] == 100 and max(seen[:-1]) <= progress.CAP


# ---------------------------------------------------------------- actions

def test_a_second_action_during_a_running_read_new_is_applied_not_refused(site, monkeypatch):
    assert site.call("/api/case/C01/step/files")[0] == 200            # the case is read once, plainly
    files = site.call("/api/case/C01/step/readings")[1]["body"]["files"]
    target = next(f["id"] for f in files)
    go = threading.Event()

    def read_new(store):
        progress.plan([("new.jpg", 2.5), ("other.csv", 0.05)])
        progress.begin(0, "new.jpg")
        assert go.wait(30)
        progress.begin(1, "other.csv")
        progress.end()
        return 1, 0

    monkeypatch.setattr(cs, "read_new", read_new)
    first, out1 = in_thread(site.call, "/api/case/C01/act", {"action": "read_new"}, headers={"X-Job": "rn-1"})
    p = site.wait_for("C01", "rn-1")
    assert p["kind"] == "read_new" and p["items"] == 2 and p["percent"] == 0
    second, out2 = in_thread(site.call, "/api/case/C01/act",
                             {"action": "set_kind", "evidence_id": target, "kind": "statement"},
                             headers={"X-Job": "sk-2"})
    time.sleep(0.3)
    assert site.progress("C01", "sk-2")["state"] == "queued"            # waits its turn on the lock
    go.set()
    first.join(60)
    second.join(120)
    assert out1["result"][0] == 200 and out2["result"][0] == 200, (out1, out2)
    assert site.progress("C01", "rn-1")["state"] in ("done", "queued")   # replaced by the next job of the case
    p2 = site.progress("C01", "sk-2")
    assert (p2["kind"], p2["state"], p2["percent"]) == ("reread", "done", 100)
    log = site.call("/api/case/C01/log")[1]
    assert any("set" in r["text"] and "as statement" in r["text"] for r in log["rows"])


def test_a_refused_action_ends_its_job_refused(site):
    assert site.call("/api/case/C01/step/files")[0] == 200
    files = site.call("/api/case/C01/step/readings")[1]["body"]["files"]
    code, body = site.call("/api/case/C01/act", {"action": "set_kind", "evidence_id": files[0]["id"],
                                                 "kind": "not-a-kind"}, headers={"X-Job": "bad-kind"})
    assert code == 400 and body["refused"]
    p = site.progress("C01", "bad-kind")
    assert p["state"] == "refused" and p["error"] == {"refused": body["refused"]} and p["percent"] < 100


def test_an_error_is_diagnosed_once_and_the_same_error_id_is_in_the_job(site, monkeypatch):
    def broken(case_dir, runs_dir=None):
        progress.plan([("a.csv", 1.0)])
        progress.begin(0, "a.csv")
        raise RuntimeError("the reading broke")

    monkeypatch.setattr(pipeline, "run_folder", broken)
    reports = site.runs / "errors"
    before = len(list(reports.glob("*.txt"))) if reports.is_dir() else 0
    code, body = site.call("/api/case/C01/step/files", headers={"X-Job": "err-1"})
    assert code == 500
    p = site.progress("C01", "err-1")
    assert p["state"] == "failed" and p["percent"] < 100
    assert p["error"]["error_id"] == body["error"]["error_id"]
    assert len(list(reports.glob("*.txt"))) == before + 1                 # one report file, not two


def test_reset_counts_the_cases(site, monkeypatch):
    seen = []
    real = web.index_every_case

    def index_every_case(say=None, step=None):
        def spy(i, n):
            seen.append((i, n))
            if step:
                step(i, n)
                p = jobs.snapshot(jobs.SITE, "reset-1")
                seen.append((p["state"], p["item"], p["items"], p["percent"]))
        return real(say=say, step=spy)

    monkeypatch.setattr(web, "index_every_case", index_every_case)
    code, body = site.call("/api/reset", {}, headers={"X-Job": "reset-1"}, timeout=300)
    assert code == 200 and body["reset"]
    n = len(cs.scan_cases()[0])
    assert [s for s in seen if len(s) == 2] == [(i, n) for i in range(1, n + 1)]
    states = [s for s in seen if len(s) == 4]
    assert states[0] == ("running", 1, n, 0) and states[-1][3] == 100 * (n - 1) // n
    assert site.progress(jobs.SITE, "reset-1")["state"] == "done"


def test_start_up_prints_a_count_and_no_percent(monkeypatch):
    printed = []
    monkeypatch.setattr(cs, "scan_cases", lambda: ([type("M", (), {"case_id": f"c{i}"})() for i in range(3)], []))
    monkeypatch.setattr(pipeline, "run_folder", lambda *a, **k: (type("S", (), {"close": lambda self: None})(), None))
    monkeypatch.setattr(web.crosscase, "rebuild", lambda *a, **k: None)
    assert web.index_every_case(lambda text, **_: printed.append(text)) == 3
    assert [t.strip() for t in printed] == [f"Getting the cases ready: {i} of 3" for i in (1, 2, 3)]


# ---------------------------------------------------------------- closed sockets

def test_a_closed_socket_is_dropped_quietly():
    class Gone:
        def write(self, _):
            raise ConnectionAbortedError("the page went away")

        def flush(self):
            pass

    h = web.Handler.__new__(web.Handler)
    h.request_version, h.command, h.path, h.requestline = "HTTP/1.1", "GET", "/api/x", "GET /api/x HTTP/1.1"
    h.wfile, h.close_connection = Gone(), False
    h._json({"ok": True})                                                 # no exception, so no error report
    assert h.close_connection is True


def test_a_reload_during_a_reply_saves_no_error_report(site, slow_open):
    port = int(site.base.rsplit(":", 1)[1])
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(f"GET /api/case/C01/step/files HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nCookie: {site.cookie}\r\n"
                  f"X-Job: gone-1\r\n\r\n".encode())
        site.wait_for("C01", "gone-1")
    slow_open.set()                                                       # the page is gone: the reply finds no one
    site.wait_for("C01", "gone-1", "done", within=60)
    time.sleep(0.3)
    reports = site.runs / "errors"
    assert not (reports.is_dir() and list(reports.glob("*.txt")))


# ---------------------------------------------------------------- later (WP7: one lock per case)

@pytest.mark.xfail(strict=True, reason="WP7: one lock per case is not built; case B waits for case A's reading")
def test_another_case_answers_while_one_is_read(site, slow_open):
    th, _ = in_thread(site.call, "/api/case/C01/step/files", headers={"X-Job": "a-1"})
    site.wait_for("C01", "a-1")
    try:
        code, _ = site.call("/api/case/SOP_ILL1/step/files", timeout=2)
        assert code == 200
    finally:
        slow_open.set()
        th.join(60)
