"""Remove a case (app/case.remove_case, POST /api/remove_case): the case leaves the Cases page; its folder and all its
work move to the removed cases folder with a note of who, when and why; nothing is deleted; moving the folder back
brings the case back (uv, 23 Dec). Every case may be removed, the demo ones too."""

from __future__ import annotations

import json
import shutil
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from app import case as cs
from sakshya_trail import crosscase
from web import auth
from web import server as web

DATA = Path(__file__).resolve().parents[1] / "data"
BY = "Inspector Test Officer"


def make_case(cases: Path, case_id: str) -> Path:
    folder = cases / case_id
    (folder / "statements").mkdir(parents=True)
    shutil.copy(DATA / "onspot" / "onspot_small.pdf", folder / "statements" / "onspot_small.pdf")
    meta = json.loads((DATA / "cases" / "1_simple" / "case_meta.json").read_text(encoding="utf-8"))
    meta.update(case_id=case_id, ncrp_ack_nos=["00001234567890"])
    (folder / "case_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return folder


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    monkeypatch.setenv("SAKSHYA_CASES", str(tmp_path / "cases"))
    monkeypatch.setenv("SAKSHYA_RUNS", str(tmp_path / "runs"))
    monkeypatch.setenv("SAKSHYA_REMOVED", str(tmp_path / "removed"))
    make_case(tmp_path / "cases", "keep_me")
    make_case(tmp_path / "cases", "remove_me")
    for case_id in ("keep_me", "remove_me"):          # opened once: read, with its store, log and index lines
        with cs.open_store(case_id) as st:
            crosscase.index_case(st, cs.runs_dir())
    return tmp_path


def ids(scan) -> list[str]:
    return sorted(m.case_id for m in scan[0])


def index_cases(runs: Path) -> set[str]:
    import sqlite3
    con = sqlite3.connect(crosscase.index_path(runs))
    try:
        return {r[0] for r in con.execute("SELECT case_id FROM cases")} | {
            r[0] for r in con.execute("SELECT case_id FROM ids")}
    finally:
        con.close()


def test_a_removed_case_leaves_the_page_and_nothing_is_deleted(dirs):
    runs = dirs / "runs"
    assert ids(cs.scan_cases()) == ["keep_me", "remove_me"]
    assert "remove_me" in index_cases(runs)
    before = (dirs / "cases" / "remove_me" / "statements" / "onspot_small.pdf").read_bytes()
    where = cs.remove_case("remove_me", BY, "added twice")
    assert ids(cs.scan_cases()) == ["keep_me"]                       # off the Cases page
    assert where.parent == dirs / "removed" and where.name.startswith("remove_me_")
    assert (where / "case" / "statements" / "onspot_small.pdf").read_bytes() == before   # the file, byte for byte
    assert (where / "case" / "case_meta.json").is_file()
    assert (where / "runs" / "remove_me.sqlite").is_file() and (where / "runs" / "remove_me").is_dir()
    assert not (runs / "remove_me").exists() and not list(runs.glob("remove_me.sqlite*"))
    note = json.loads((where / "removed.json").read_text(encoding="utf-8"))
    assert note["removed_by"] == BY and note["reason"] == "added twice" and note["case_id"] == "remove_me"
    log = (where / "runs" / "remove_me" / "process_log.jsonl").read_text(encoding="utf-8").splitlines()
    assert json.loads(log[-1])["action"] == "remove_case" and BY in json.loads(log[-1])["plain_en"]
    assert "remove_me" not in index_cases(runs) and "keep_me" in index_cases(runs)   # no link to a removed case
    assert (dirs / "cases" / "keep_me").is_dir() and (runs / "keep_me.sqlite").is_file()   # the other is untouched

    shutil.move(str(where / "case"), str(dirs / "cases" / "remove_me"))    # moving it back brings it back
    assert ids(cs.scan_cases()) == ["keep_me", "remove_me"]


def test_only_a_case_on_the_page_can_be_removed(dirs):
    for bad in ("", "no_such_case", "..", "../cases/keep_me", "keep_me/statements", ".hidden"):
        with pytest.raises(ValueError, match="no case"):
            cs.remove_case(bad, BY)
    assert ids(cs.scan_cases()) == ["keep_me", "remove_me"]
    assert not (dirs / "removed").exists() or not any((dirs / "removed").iterdir())


def test_a_case_never_opened_is_removed_too(tmp_path, monkeypatch):
    monkeypatch.setenv("SAKSHYA_CASES", str(tmp_path / "cases"))
    monkeypatch.setenv("SAKSHYA_RUNS", str(tmp_path / "runs"))
    monkeypatch.setenv("SAKSHYA_REMOVED", str(tmp_path / "removed"))
    make_case(tmp_path / "cases", "fresh")
    where = cs.remove_case("fresh", BY)
    assert ids(cs.scan_cases()) == [] and (where / "case" / "case_meta.json").is_file()


def test_the_website_removes_a_case_for_a_signed_in_officer(dirs, monkeypatch):
    monkeypatch.setenv("SAKSHYA_OFFICERS", str(dirs / "officers.json"))
    auth.add("TEST-0001", BY, "Test station", "test-password-1")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://localhost:{srv.server_address[1]}"

    def post(path, body, cookie=""):
        req = urllib.request.Request(base + path, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", **({"Cookie": cookie} if cookie
                                                                                     else {})})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, json.loads(r.read()), r.headers.get("Set-Cookie", "")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read()), ""

    try:
        code, _, _ = post("/api/remove_case", {"case_id": "remove_me"})
        assert code == 401 and ids(cs.scan_cases()) == ["keep_me", "remove_me"]       # never without signing in
        code, _, cookie = post("/api/signin", {"id": "TEST-0001", "password": "test-password-1"})
        cookie = cookie.split(";")[0]
        code, res, _ = post("/api/remove_case", {"case_id": "remove_me", "reason": "a test"}, cookie)
        assert code == 200 and res["removed"] == "remove_me" and "nothing was deleted" in res["message"]
        assert ids(cs.scan_cases()) == ["keep_me"]
        code, res, _ = post("/api/remove_case", {"case_id": "remove_me"}, cookie)
        assert code != 200 and "Not removed" in json.dumps(res)
    finally:
        srv.shutdown()
        srv.server_close()
