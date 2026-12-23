"""Open a new case from a folder picked in the browser (web/incoming.py and its routes in web/server.py): the page
sends the picked folder's files one at a time to a holding folder under runs/, the site shows them by kind with the
acknowledgement numbers of the complaints, and adding the case copies them unchanged into the case folder with a
case_meta.json made from the officer's FIR details, logs who added it, and the case shows as Not started until it is
opened and read. A name already on the Cases page, a path outside the folder, wrong details or no sign-in are refused
with a reason, and no other case folder is touched. Reset sets an added case aside so it can be added again.
Every type in sakshya_trail.formats.ACCEPTED is taken and any other is refused with formats.refusal's reason: a folder
holding a ZIP and a video gives the ZIP (taken apart when the case is read, its folders giving the categories) and a
refusal naming the video. The page gets the list from the server (/api/formats), never a second list of its own.

Run: pytest -q tests/test_web_incoming.py
"""

import hashlib
import io
import json
import re
import shutil
import threading
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from sakshya_trail import formats
from web import auth, incoming
from web import server as web

REF = Path(__file__).resolve().parents[1] / "data" / "extra_reference" / "cases"
ID, PASSWORD, NAME = "TEST-0003", "test-password-3", "Inspector Incoming Test"
FORM = {"fir_no": "0901", "fir_year": "2026", "fir_date": "2026-12-18",
        "ncrp_ack_nos": "31511260000101, 31511260000102",
        "display_name": "UPI fraud, two victims", "offence_sections": "318(4) BNS, 66D IT Act",
        "police_station": "Cyber Crime Police Station (synthetic)", "district": "Dehradun", "state": "Uttarakhand",
        "io_rank": "Inspector", "io_name": "Synthetic IO"}


def _tree(folder: Path) -> dict:
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


@pytest.fixture
def site(tmp_path, monkeypatch):
    cases, picked = tmp_path / "cases", tmp_path / "officer_pc"
    shutil.copytree(REF / "C02", cases / "C02")                  # one case on the Cases page already
    shutil.copytree(REF / "C01", picked / "new_c01")             # a folder on the officer's PC, to be picked
    shutil.copytree(REF / "C02", picked / "C02")                 # the same name as a case that is there
    monkeypatch.setenv("SAKSHYA_CASES", str(cases))
    monkeypatch.setenv("SAKSHYA_RUNS", str(tmp_path / "runs"))
    monkeypatch.setenv("SAKSHYA_OFFICERS", str(tmp_path / "officers.json"))
    auth.add(ID, NAME, "Test station", PASSWORD)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://localhost:{srv.server_address[1]}"
    req = urllib.request.Request(base + "/api/signin", data=json.dumps({"id": ID, "password": PASSWORD}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=60) as r:
        cookie = r.headers["Set-Cookie"].split(";")[0]
    yield base, cookie, tmp_path
    srv.shutdown()
    srv.server_close()


def call(base, cookie, path, body=None, raw=None):
    data = raw if raw is not None else json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method="POST" if data is not None else "GET",
                                 headers={"Content-Type": "application/octet-stream" if raw is not None
                                          else "application/json", "Cookie": cookie, "Origin": base})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def pick(base, cookie, folder: Path):
    """What the page does when the officer picks a folder: start, then each case file at its place in the folder."""
    code, res = call(base, cookie, f"/api/incoming/start?folder={folder.name}", {})
    if code != 200:
        return code, res
    for p in sorted(folder.rglob("*")):
        rel = p.relative_to(folder).as_posix()
        if p.is_file() and rel != "case_meta.json":
            q = urllib.parse.urlencode({"folder": folder.name, "path": rel})
            assert call(base, cookie, f"/api/incoming/file?{q}", raw=p.read_bytes())[0] == 200, rel
    return call(base, cookie, f"/api/incoming/look?folder={folder.name}")


def test_a_picked_folder_is_shown_with_its_files_and_acknowledgement_numbers(site):
    base, cookie, tmp = site
    code, res = pick(base, cookie, tmp / "officer_pc" / "new_c01")
    assert code == 200, res
    assert res["files"] == 4 and res["kinds"] == {"statement": 2, "trail report": 2}
    assert res["defaults"]["police_station"] == "Cyber Crime Police Station (synthetic)"   # from the latest case
    assert (tmp / "runs" / "_picked" / "new_c01").is_dir()            # held under runs/, not in the case folder
    assert sorted(p.name for p in (tmp / "cases").iterdir()) == ["C02"]


def test_a_name_already_on_the_cases_page_is_refused_and_that_case_is_left_alone(site):
    base, cookie, tmp = site
    before = _tree(tmp / "cases" / "C02")
    code, res = pick(base, cookie, tmp / "officer_pc" / "C02")
    assert code == 400 and "already on the Cases page" in res["refused"]
    assert _tree(tmp / "cases" / "C02") == before


def test_adding_copies_the_files_unchanged_writes_the_meta_and_logs_the_officer(site):
    base, cookie, tmp = site
    src = tmp / "officer_pc" / "new_c01"
    before = _tree(src)
    assert pick(base, cookie, src)[0] == 200
    code, res = call(base, cookie, "/api/incoming/add", {"folder": "new_c01", **FORM})
    assert code == 200, res
    case = tmp / "cases" / "new_c01"
    meta = json.loads((case / "case_meta.json").read_text(encoding="utf-8"))
    assert meta["case_id"] == "new_c01" and meta["fir_no"] == "0901" and meta["ncrp_ack_nos"] == [
        "31511260000101", "31511260000102"]
    assert meta["display_name"] == "UPI fraud, two victims, FIR 0901/2026"
    copied = {k: v for k, v in _tree(case).items() if k not in ("case_meta.json", incoming.ADDED_MARK)}
    assert copied == {k: v for k, v in before.items() if k != "case_meta.json"}   # byte for byte
    assert _tree(src) == before                                         # the picked folder is untouched
    assert not (tmp / "runs" / "_picked" / "new_c01").exists()          # the holding folder is emptied
    line = json.loads((tmp / "runs" / "new_c01" / "process_log.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert line["actor"] == "officer" and line["action"] == "officer_added_case" and NAME in line["plain_en"]
    rows = {c["id"]: c for c in call(base, cookie, "/api/cases")[1]["cases"]}
    assert rows["new_c01"]["started"] is False                          # Not started until it is opened
    code, step = call(base, cookie, "/api/case/new_c01/step/files")    # opening it reads it like any case
    assert code == 200 and len(step["body"]["rows"]) == 4


def test_a_case_with_no_short_name_is_named_after_its_folder(site):
    base, cookie, tmp = site
    assert pick(base, cookie, tmp / "officer_pc" / "new_c01")[0] == 200
    assert call(base, cookie, "/api/incoming/add", {"folder": "new_c01", **FORM, "display_name": ""})[0] == 200
    meta = json.loads((tmp / "cases" / "new_c01" / "case_meta.json").read_text(encoding="utf-8"))
    assert meta["display_name"] == "new c01, FIR 0901/2026"


@pytest.mark.parametrize("change, why", [
    ({"folder": "not_picked"}, "Pick the case folder again"),
    ({"folder": "../cases/C02"}, "folder's name"),
    ({"fir_year": "26"}, "fir year"),
    ({"fir_date": "18-12-2026"}, "fir date"),
    ({"ncrp_ack_nos": "12345"}, "ncrp ack nos"),
    ({"police_station": ""}, "police station"),
])
def test_wrong_details_are_refused_with_a_reason_and_nothing_is_added(site, change, why):
    base, cookie, tmp = site
    assert pick(base, cookie, tmp / "officer_pc" / "new_c01")[0] == 200
    code, res = call(base, cookie, "/api/incoming/add", {"folder": "new_c01", **FORM, **change})
    assert code == 400 and why.lower() in res["refused"].lower(), res
    assert sorted(p.name for p in (tmp / "cases").iterdir()) == ["C02"]


@pytest.mark.parametrize("path, why", [
    ("../escape.csv", "not a plain file name"),
    ("statements/../../x.csv", "not a plain file name"),
    (".hidden/x.csv", "not a plain file name"),
    ("C:/x.csv", "not a plain file name"),
    ("case_meta.json", "written from the FIR details"),
    ("tool.exe", "tool.exe: not added (a program is never case evidence)"),
    ("statements/call.mp4", formats.REFUSED[".mp4"]),
    ("archive.rar", formats.REFUSED[".rar"]),
    ("odd.xyz", ".xyz is not a file type a case uses"),
])
def test_a_file_outside_the_folder_or_of_another_type_is_refused(site, path, why):
    base, cookie, tmp = site
    assert call(base, cookie, "/api/incoming/start?folder=new_c01", {})[0] == 200
    q = urllib.parse.urlencode({"folder": "new_c01", "path": path})
    code, res = call(base, cookie, f"/api/incoming/file?{q}", raw=b"a,b\n")
    assert code == 400 and why in res["refused"], res
    assert not (tmp / "runs" / "escape.csv").exists() and not (tmp / "runs" / "_picked" / "x.csv").exists()


def test_nothing_is_held_or_added_before_sign_in(site):
    base, _, tmp = site
    assert call(base, "", "/api/incoming/start?folder=new_c01", {})[0] == 401
    code, res = call(base, "", "/api/incoming/add", {"folder": "new_c01", **FORM})
    assert code == 401 and res["signin"]
    assert not (tmp / "runs" / "_picked" / "new_c01").exists() and not (tmp / "cases" / "new_c01").exists()


def test_reset_sets_an_added_case_aside_so_it_can_be_added_again(site):
    base, cookie, tmp = site
    src = tmp / "officer_pc" / "new_c01"
    before = _tree(tmp / "cases" / "C02")
    assert pick(base, cookie, src)[0] == 200
    assert call(base, cookie, "/api/incoming/add", {"folder": "new_c01", **FORM})[0] == 200
    where = web.reset_cases()
    assert not (tmp / "cases" / "new_c01").exists() and _tree(tmp / "cases" / "C02") == before
    assert (where / "added_cases" / "new_c01" / "case_meta.json").is_file()     # set aside, never deleted
    assert pick(base, cookie, src)[0] == 200
    assert call(base, cookie, "/api/incoming/add", {"folder": "new_c01", **FORM})[0] == 200


def test_a_folder_with_a_zip_and_a_video_takes_the_zip_and_names_the_video_with_its_reason(site):
    base, cookie, tmp = site
    c01 = REF / "C01"
    files = [p for p in sorted(c01.rglob("*")) if p.is_file() and p.name != "case_meta.json"]
    box = io.BytesIO()
    with zipfile.ZipFile(box, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in files:
            zf.writestr(p.relative_to(c01).as_posix(), p.read_bytes())
    assert call(base, cookie, "/api/incoming/start?folder=zip_case", {})[0] == 200
    send = lambda rel, data: call(base, cookie, "/api/incoming/file?" + urllib.parse.urlencode(  # noqa: E731
        {"folder": "zip_case", "path": rel}), raw=data)
    code, res = send("all_files.zip", box.getvalue())
    assert code == 200 and res["sha256"] == hashlib.sha256(box.getvalue()).hexdigest()
    code, res = send("call recording.mp4", b"not really a video")
    assert code == 400 and res["refused"] == f"call recording.mp4: not added ({formats.REFUSED['.mp4']})"
    code, res = call(base, cookie, "/api/incoming/add", {"folder": "zip_case", **FORM})
    assert code == 200, res
    assert sorted(p.name for p in (tmp / "cases" / "zip_case").iterdir()) == [
        incoming.ADDED_MARK, "all_files.zip", "case_meta.json"]                 # the ZIP as it came, no video
    code, step = call(base, cookie, "/api/case/zip_case/step/files")          # opening it takes the ZIP apart
    assert code == 200, step
    rows = {r["file"]: r for r in step["body"]["rows"]}
    assert set(rows) == {"all_files.zip", *(f"all_files.zip/{p.relative_to(c01).as_posix()}" for p in files)}
    assert rows["all_files.zip"]["kind"] == "Other" and rows["all_files.zip"]["status"]["w"] == "Kept"
    assert rows["all_files.zip/statements/M1_axis.csv"]["kind"] == "Statement"
    assert rows["all_files.zip/statements/M1_axis.csv"]["status"]["w"] == "Read"


def test_the_page_gets_the_file_types_from_the_server_and_keeps_no_list_of_its_own(site):
    base, cookie, _ = site
    code, res = call(base, cookie, "/api/formats")
    assert code == 200 and res["accepted"] == sorted(formats.ACCEPTED)
    assert res["refused"] == formats.REFUSED and ".heic" in res["accepted"] and ".zip" in res["accepted"]
    assert res["other"].replace(".{0}", ".xyz") == formats.refusal("a.xyz")
    assert res["untyped"] == formats.refusal("noext")
    js = (Path(web.__file__).parent / "static" / "app.js").read_text(encoding="utf-8")
    assert not re.search(r"\.(csv|pdf|png|jpe?g|xlsx)\b[,|]", js), "app.js lists file types itself"
    assert 'get("/api/formats")' in js and "accept=\"${esc(acceptAttr())}\"" in js
    assert call(base, "", "/api/formats")[0] == 401                            # after sign-in, like every page
