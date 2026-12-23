"""WP2: the signs of editing (sakshya_trail/authentic.py) in the app.

claims.read_screenshot looks for signs on every picture it reads (also when the OCR reading comes from the cache),
keeps them in the reading's extras ("edit_signs", with the time taken) and raises one PICTURE_EDIT_SIGNS warn check
per picture with signs, each reason listed and its box as a source. The check shows on its own file, never changes a
money figure, and a failure in it never stops the picture. The website draws the boxes on the reading panel and
offers "Compare (ELA)" (GET /api/case/<id>/ela/<evidence>, a PNG, behind the session gate; 404 for a file that is
not a picture).

The fast tests need no OCR engine: tests/fixtures/edit_signs_ocr.json holds PaddleOCR's lines for two pictures of
code/data/ocr/synth/tampered/dev, put in a temporary OCR cache. The case tests read a copy of 5_holds_and_links with
those two pictures added, with the real OCR worker (the shared cache keeps it to one read per picture).

Run: pytest -q tests/test_edit_signs.py
"""

import io
import json
import shutil
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest
from PIL import Image

from app import case as cs
from sakshya_trail import authentic, claims, intake, pipeline, read, sort
from sakshya_trail.contracts import OcrWord
from sakshya_trail.ocr_worker import OcrWorker
from sakshya_trail.store import Store
from web import auth, check_place
from web import server as web

CODE = Path(__file__).resolve().parents[1]
DEV = CODE / "data" / "ocr" / "synth" / "tampered" / "dev"
EDITED, CLEAN = "app_status__utr_other_font.png", "app_status__clean.png"
OCR = json.loads((Path(__file__).parent / "fixtures" / "edit_signs_ocr.json").read_text(encoding="utf-8"))["readings"]
FAKE = [sys.executable, str(Path(__file__).parent / "fixtures" / "fake_ocr_worker.py")]
CASE5 = CODE / "data" / "cases" / "5_holds_and_links"
CODE_SIGNS = "PICTURE_EDIT_SIGNS"


@pytest.fixture
def fake_ocr(tmp_path, monkeypatch):
    """PaddleOCR 'installed' as the fake worker, Tesseract absent, the cache in a temporary folder."""
    w = OcrWorker(cmd=FAKE, first_timeout=20, timeout=3)
    claims.set_worker(w)
    monkeypatch.setattr(claims, "CACHE_DIR", tmp_path / "ocr_cache")
    monkeypatch.setattr(claims, "paddle_ready", lambda: w.disabled)
    monkeypatch.setattr(claims, "tesseract_ready", lambda: "Tesseract is not installed")
    monkeypatch.setattr(claims, "engine_label", lambda engine: f"{engine} test-version")
    yield w
    claims.set_worker(None)


def seed(name: str) -> bytes:
    """The picture's bytes, with PaddleOCR's real lines for it put in the (temporary) OCR cache."""
    data = (DEV / name).read_bytes()
    r = OCR[name]
    words = r["words"]
    reading = {"engine": "paddleocr", "engine_model": "paddleocr test-version", "seconds": 1.0, "notes": [],
               "check": None, "result": {"text": "\n".join(w["text"] for w in words), "words": words}}
    claims._cache_put(claims.cache_key(r["sha256"], "paddleocr", "paddleocr test-version"), reading)
    return data


def case_with(tmp_path, files: dict[str, bytes], case_id="CX"):
    folder = tmp_path / "case"
    paths = []
    for name, data in files.items():
        p = folder / "screenshots" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        paths.append(p)
    db = Store(case_id, tmp_path / "runs")
    sort.classify(intake.add(case_id, paths, db), db)
    read.run(case_id, db)
    return db


def sign_checks(db):
    return [k for k in db.all("checks") if k.code == CODE_SIGNS]


# ---------------------------------------------------------------- one picture (no OCR engine needed)

def test_an_edited_picture_raises_one_warn_check_listing_each_reason_with_its_box(tmp_path, fake_ocr):
    data = seed(EDITED)
    want = authentic.signs(data, [OcrWord.model_validate(w) for w in OCR[EDITED]["words"]])
    assert want and all(s.bbox for s in want), "the fixture picture has boxed signs"
    db = case_with(tmp_path, {EDITED: data})
    (screen,) = db.all("screen_readings")
    (k,) = sign_checks(db)
    assert k.severity == "warn" and k.stage == "reading"
    assert "Signs of editing: reasons to look closer, not proof" in k.message and EDITED in k.message
    for s in want:
        assert s.reason in k.message
    assert {src.evidence_id for src in k.sources} == {screen.evidence_id}
    assert {tuple(src.bbox) for src in k.sources if src.bbox} == {s.bbox for s in want}
    assert k.obs_ids == screen.claim_ids and screen.claim_ids
    kept = json.loads(screen.extras["edit_signs"])
    assert [(x["layer"], x["rule"], x["reason"], x["strength"], tuple(x["bbox"])) for x in kept] == [
        (s.layer, s.rule, s.reason, s.strength, s.bbox) for s in want]
    assert float(screen.extras["edit_signs_seconds"]) >= 0
    (claim,) = [o for o in db.all("observations") if o.kind == "claim"]
    assert (claim.utr, claim.amount_paise) == ("689640320710", 5820000), "the reading itself is unchanged"


def test_a_clean_picture_raises_no_check(tmp_path, fake_ocr):
    db = case_with(tmp_path, {CLEAN: seed(CLEAN)})
    (screen,) = db.all("screen_readings")
    assert sign_checks(db) == []
    assert "edit_signs" not in screen.extras and float(screen.extras["edit_signs_seconds"]) >= 0


def test_signs_are_looked_for_on_a_fresh_reading_and_kept_alike_from_the_cache(tmp_path, fake_ocr, monkeypatch):
    calls = []

    def fake_signs(data, words, fields=None):
        calls.append(len(words))
        return [authentic.Sign("L2", "weekday_mismatch", "A test reason.", authentic.STRONG, (10, 40, 300, 70))]

    monkeypatch.setattr(authentic, "signs", fake_signs)
    db = case_with(tmp_path, {"V1_receipt.png": (DEV / CLEAN).read_bytes()})   # read by the (fake) worker
    (screen,) = db.all("screen_readings")
    assert not screen.from_cache and calls == [9]
    (k,) = sign_checks(db)
    assert k.severity == "warn", "a strong sign is still only a warning"
    assert "A test reason." in k.message and [tuple(s.bbox) for s in k.sources] == [(10, 40, 300, 70)]
    first = screen.extras["edit_signs"]
    read.run("CX", db)                                         # read again: OCR and signs both from the cache
    (screen,) = db.all("screen_readings")
    assert screen.from_cache and calls == [9], "the signs come from their cache"
    assert screen.extras["edit_signs"] == first and screen.extras.get("edit_signs_from_cache") == "yes"
    assert len(sign_checks(db)) == 1
    monkeypatch.setattr(claims, "SIGNS_VERSION", "authentic.py changed")
    read.run("CX", db)                                         # new rules: looked for again
    assert calls == [9, 9] and len(sign_checks(db)) == 1


def test_a_failure_in_the_signs_never_stops_the_picture(tmp_path, fake_ocr, monkeypatch):
    def broken(*a, **k):
        raise ValueError("boom")

    monkeypatch.setattr(authentic, "signs", broken)
    db = case_with(tmp_path, {"V1_receipt.png": (DEV / CLEAN).read_bytes()})
    (screen,) = db.all("screen_readings")
    assert screen.claim_ids and sign_checks(db) == []
    assert any("signs of editing" in n and "ValueError" in n for n in screen.notes)


# ---------------------------------------------------------------- a whole case (the real OCR worker)

def _case_copy(root: Path) -> Path:
    """5_holds_and_links with one edited and one clean picture of synth/tampered/dev added."""
    dst = root / "5_holds_and_links"
    shutil.copytree(CASE5, dst)
    for name in (EDITED, CLEAN):
        shutil.copy(DEV / name, dst / "screenshots" / name)
    return dst


def _money(res) -> dict:
    return {"transfers": sorted(t.model_dump_json() for t in res.transfers),
            "splits": {r: sorted(a.model_dump_json() for a in v) for r, v in res.splits.items()},
            "shares": {r: sorted(s.model_dump_json() for s in v) for r, v in res.shares.items()},
            "notices": {r: sorted(n.model_dump_json() for n in v) for r, v in res.notices.items()}}


def _run(folder: Path, runs: Path):
    store, _ = pipeline.run_folder(folder, runs)
    pipeline.confirm_proposed_seeds(store, "Inspector Test Officer")
    return store, pipeline.recompute(store)


@pytest.fixture(scope="module")
def case_copy(tmp_path_factory):
    folder = _case_copy(tmp_path_factory.mktemp("cases"))
    store, res = _run(folder, tmp_path_factory.mktemp("runs"))
    yield folder, store, res
    store.close()


def test_in_a_case_the_edited_picture_has_the_check_with_boxes_on_its_own_file(case_copy, monkeypatch):
    folder, store, _ = case_copy
    monkeypatch.setenv("SAKSHYA_CASES", str(folder.parent))
    ev = {Path(e.file).name: e for e in store.all("evidence")}
    flagged = {}
    for k in store.all("checks"):
        if k.code == CODE_SIGNS:
            (eid,) = {s.evidence_id for s in k.sources}
            flagged[eid] = k
    edited = flagged[ev[EDITED].evidence_id]
    assert edited.severity == "warn" and any(s.bbox for s in edited.sources)
    assert ev[CLEAN].evidence_id not in flagged
    meta = next(m for m in cs.scan_cases()[0] if m.case_id == "5_holds_and_links")
    v = cs.load(store, meta)
    assert edited.check_id in {k.check_id for k in check_place.for_file(v, ev[EDITED].evidence_id)}
    for name, e in ev.items():
        if e.evidence_id not in flagged:
            assert CODE_SIGNS not in {k.code for k in check_place.for_file(v, e.evidence_id)}, name


def test_money_is_the_same_with_and_without_the_signs(case_copy, tmp_path, monkeypatch):
    folder, _, with_signs = case_copy
    monkeypatch.setattr(claims, "edit_signs", lambda *a, **k: ([], 0.0, False, ""))
    store, without = _run(folder, tmp_path / "runs")
    try:
        assert CODE_SIGNS not in {k.code for k in store.all("checks")}
        assert _money(without) == _money(with_signs)
        assert with_signs.transfers and any(with_signs.splits.values())
    finally:
        store.close()


# ---------------------------------------------------------------- the website: boxes and Compare (ELA)

ID, PASSWORD, BY = "TEST-0002", "test-password-2", "Inspector Test Officer"


@pytest.fixture
def site(case_copy, tmp_path, monkeypatch):
    folder, _, _ = case_copy
    monkeypatch.setenv("SAKSHYA_CASES", str(folder.parent))
    monkeypatch.setenv("SAKSHYA_RUNS", str(tmp_path / "runs"))
    monkeypatch.setenv("SAKSHYA_OFFICERS", str(tmp_path / "officers.json"))
    auth.add(ID, BY, "Test station", PASSWORD)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://localhost:{srv.server_address[1]}"
    req = urllib.request.Request(base + "/api/signin", data=json.dumps({"id": ID, "password": PASSWORD}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=60) as r:
        cookie = r.headers.get("Set-Cookie", "").split(";")[0]
    yield base, cookie
    srv.shutdown()
    srv.server_close()


def call(url, cookie=None, headers=None):
    req = urllib.request.Request(url, headers={**({"Cookie": cookie} if cookie else {}), **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return r.status, r.headers.get("Content-Type", ""), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", ""), e.read()


def test_the_reading_panel_has_the_sign_boxes_and_compare_shows_an_ela_picture(site):
    base, cookie = site
    case = f"{base}/api/case/5_holds_and_links"
    code, _, body = call(f"{case}/step/readings", cookie)
    assert code == 200, body[:300]
    files = {Path(f["file"]).name: f for f in json.loads(body)["body"]["files"]}
    edited, report = files[EDITED]["id"], next(f["id"] for n, f in files.items() if n.endswith((".csv", ".xlsx")))
    code, _, body = call(f"{case}/reading/{edited}", cookie)
    panel = json.loads(body)
    assert code == 200 and panel["signs"] and all(len(s["bbox"]) == 4 and s["reason"] for s in panel["signs"])
    with Image.open(DEV / EDITED) as im:
        size = im.size
    assert tuple(panel["size"]) == size and panel["ela"] == f"/api/case/5_holds_and_links/ela/{edited}"
    clean = json.loads(call(f"{case}/reading/{files[CLEAN]['id']}", cookie)[2])
    assert clean["signs"] == [] and clean["ela"]
    code, ctype, png = call(base + panel["ela"], cookie)
    assert code == 200 and ctype == "image/png" and png.startswith(b"\x89PNG\r\n\x1a\n")
    with Image.open(io.BytesIO(png)) as im:
        assert im.size == size
    assert call(f"{case}/ela/{report}", cookie)[0] == 404, "a statement or report is not a picture"
    assert call(f"{case}/ela/E-NOPE", cookie)[0] == 404
    assert call(base + panel["ela"])[0] == 401, "no session, no picture"
    assert call(base + panel["ela"], cookie, {"Origin": "http://evil.example"})[0] == 403
