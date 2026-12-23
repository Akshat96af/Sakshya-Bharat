"""web/server.py: the website's JSON API over the engine. Nothing answers before the officer signs in; every step
answers for every case; decisions are recorded under the signed-in officer's name and go through the engine; the Report
re-hashes every copy and flags a change; the server answers only this PC's own pages and never serves a file outside
the site; a fresh start leaves every case Not started with an empty log.

Run: pytest -q tests/test_web.py
"""

import json
import shutil
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from app import case as cs
from web import auth
from web import server as web

CASES = Path(__file__).resolve().parents[1] / "data" / "extra_reference" / "cases"
BY = "Inspector Test Officer"
ID, PASSWORD = "TEST-0001", "test-password-1"
SESSION = {}                                       # the cookie of the signed-in test officer


def sign_in(base, officer_id=ID, password=PASSWORD):
    req = urllib.request.Request(base + "/api/signin", data=json.dumps({"id": officer_id, "password": password})
                                 .encode(), headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.headers.get("Set-Cookie", "").split(";")[0]
    except urllib.error.HTTPError as e:
        return e.code, ""


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setenv("SAKSHYA_CASES", str(CASES))
    monkeypatch.setenv("SAKSHYA_RUNS", str(tmp_path / "runs"))
    monkeypatch.setenv("SAKSHYA_OFFICERS", str(tmp_path / "officers.json"))
    auth.add(ID, BY, "Test station", PASSWORD)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://localhost:{srv.server_address[1]}"
    code, cookie = sign_in(base)
    assert code == 200 and cookie
    SESSION["cookie"] = cookie
    yield base, tmp_path / "runs"
    SESSION.clear()
    srv.shutdown()
    srv.server_close()


def call(url, body=None, headers=None, signed_in=True):
    extra = {"Cookie": SESSION["cookie"]} if signed_in and SESSION.get("cookie") else {}
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", **extra, **(headers or {})},
                                 method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def get(base, path):
    code, data = call(base + path)
    assert code == 200, data[:300]
    return json.loads(data)


def test_every_step_answers_with_the_steps_and_their_words(site):
    base, _ = site
    cases = get(base, "/api/cases")["cases"]
    assert any(c["id"] == "C01" for c in cases)
    for step in web.STEP_ORDER:
        res = get(base, f"/api/case/C01/step/{step}")
        assert [s["key"] for s in res["head"]["steps"]] == list(web.STEP_ORDER)
        assert res["body"] is not None
    readings = get(base, "/api/case/C01/step/readings")["body"]
    for f in readings["files"]:
        panel = get(base, f"/api/case/C01/reading/{f['id']}")
        assert panel["type"] in ("statement", "report", "screenshot", "complaint", "other")


def test_nothing_answers_before_sign_in_and_a_wrong_password_is_refused(site):
    base, _ = site
    for path in ("/api/cases", "/api/case/C01/step/files", "/api/me"):
        code, data = call(base + path, signed_in=False)
        assert code == 401 and json.loads(data)["signin"]
    code, _ = call(base + "/api/case/C01/act", {"action": "confirm_all_payments"}, signed_in=False)
    assert code == 401
    assert sign_in(base, ID, "not-the-password")[0] == 401
    assert sign_in(base, "NO-SUCH-ID", PASSWORD)[0] == 401
    assert get(base, "/api/me")["officer"]["name"] == BY
    code, page = call(base + "/", signed_in=False)            # the page itself loads, to show the sign-in
    assert code == 200 and b"signin-form" in page


def test_a_decision_is_recorded_under_the_signed_in_officer_and_goes_through_the_engine(site):
    base, _ = site
    pays = get(base, "/api/case/C01/step/approve")["body"]
    code, data = call(base + "/api/case/C01/act", {"action": "confirm_all_payments", "by": "Someone Else"})
    assert code == 200, data
    after = get(base, "/api/case/C01/step/approve")["body"]
    assert after["unsettled"] == 0 and pays["unsettled"] > 0
    hold = after["holds"][0]
    code, _ = call(base + "/api/case/C01/act", {"action": "reject_hold", "by": BY, "hc_id": hold["id"]})
    assert code == 400                                     # a reason is needed to turn a hold down
    code, _ = call(base + "/api/case/C01/act", {"action": "approve_hold", "by": BY, "hc_id": hold["id"]})
    assert code == 200
    report = get(base, "/api/case/C01/step/papers")["body"]
    assert report["papers"] and BY in report["court"] + report["integrity"]
    log = get(base, "/api/case/C01/log")
    assert log["chain_ok"] and any("approved a hold" in r["text"] for r in log["rows"])
    assert not any("Someone Else" in r["text"] for r in log["rows"])    # the page cannot choose the name


def test_the_report_rehashes_every_copy_and_flags_a_changed_one(site):
    base, runs = site
    first = get(base, "/api/case/C01/step/papers")["body"]
    assert first["hashes"]["changed"] == 0 and first["chain_ok"]
    copy = next((runs / "C01" / "evidence").glob("*.csv"))
    copy.write_bytes(copy.read_bytes() + b"changed\n")
    res = get(base, "/api/case/C01/step/papers")
    assert res["body"]["hashes"]["changed"] == 1 and "Hash changed" in res["body"]["integrity"]
    assert res["head"]["provisional"] and res["head"]["checks"]["serious"] >= 1
    src = {"evidence_id": copy.name.split("_")[0], "file": "x", "sha256": "0" * 64}
    shown = get(base, "/api/case/C01/source?s=" + urllib.request.quote(json.dumps(src)))
    assert "changed" in shown and "view" not in shown       # changed bytes are never shown as the source


def test_uploads_name_the_officer_and_wait_to_be_read(site):
    base, _ = site
    req = urllib.request.Request(base + "/api/case/C01/upload?name=note.csv", data=b"a,b\n1,2\n", method="POST",
                                 headers={"Cookie": SESSION["cookie"]})
    with urllib.request.urlopen(req, timeout=60) as r:
        assert json.loads(r.read())["saved"]
    files = get(base, "/api/case/C01/step/files")["body"]
    assert [p["file"] for p in files["pending"]] == ["note.csv"]


def test_only_this_pcs_own_pages_are_answered(site):
    base, _ = site
    port = base.rsplit(":", 1)[1]
    code, _ = call(f"http://127.0.0.1:{port}/api/cases", headers={"Host": f"evil.example:{port}"})
    assert code == 421
    code, _ = call(base + "/api/case/C01/act", {"action": "read_new", "by": BY},
                   headers={"Origin": "http://evil.example"})
    assert code == 403
    code, _ = call(base + "/%2e%2e/%2e%2e/requirements.txt")
    assert code == 404
    code, page = call(base + "/")
    assert code == 200 and b"Sakshya-Trail" in page


def test_the_same_case_list_as_the_app():
    assert [m.case_id for m in cs.list_cases()]


def test_the_site_lists_only_the_shown_cases(monkeypatch):
    monkeypatch.delenv("SAKSHYA_CASES", raising=False)
    cases, _ = cs.scan_cases()
    assert sorted(m.case_id for m in cases) == ["1_simple", "2_mistakes_in_xl", "3_distorted_image", "4_messy_files",
                                                "5_holds_and_links"]


def test_the_cases_page_lists_each_case_not_started_until_it_is_opened(site):
    base, _ = site
    c01 = {c["id"]: c for c in get(base, "/api/cases")["cases"]}["C01"]
    assert c01["status"]["w"] == "Not started" and c01["fir"] and c01["files"] > 0 and c01["victims"] >= 1
    get(base, "/api/case/C01/step/files")                         # opened in the browser: read, and logged now
    after = {c["id"]: c for c in get(base, "/api/cases")["cases"]}["C01"]
    assert after["status"]["w"] != "Not started" and after["started"] and len(after["marks"]) == 6
    assert after["step_key"] in web.STEP_ORDER
    assert after["lost_paise"] > 0 and after["next"]["flag"] in ("serious", "review", "turn", "done")
    assert after["last"]["by"] == "the tool" and after["decisions"] == []     # opening is the tool's, not a decision


def test_a_fresh_start_warms_the_cache_and_sets_earlier_work_aside(tmp_path, monkeypatch):
    cases = tmp_path / "cases"
    shutil.copytree(CASES / "C01", cases / "C01")
    runs = tmp_path / "runs"
    monkeypatch.setenv("SAKSHYA_CASES", str(cases))
    monkeypatch.setenv("SAKSHYA_RUNS", str(runs))
    cs.open_store("C01").close()                                  # earlier work: the case was read and logged
    assert (runs / "C01" / "process_log.jsonl").is_file()
    said = []
    web.fresh_start(lambda *a, **k: said.append(a[0]))
    assert not (runs / "C01").exists() and not list(runs.glob("C01.sqlite*"))
    assert len(list((runs / "_earlier").glob("*/C01/process_log.jsonl"))) == 1    # set aside, not deleted
    assert web.case_status(cs.list_cases()[0])["w"] == "Not started"
    assert not (runs / "C01" / "process_log.jsonl").is_file()     # the start-up run wrote no log of its own
