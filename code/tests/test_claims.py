"""Screenshots as claims: picture limits, the OCR worker process, the cache, fallbacks, decisions, comparison.

No OCR engine is needed: a fake worker (tests/fixtures/fake_ocr_worker.py) speaks the worker protocol.
"""

import io
import sys
import time
from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image

from sakshya_trail import claims, intake, read, sort
from sakshya_trail.contracts import IST, Decision, DecisionAction, DecisionTargetType
from sakshya_trail.ocr_worker import OcrWorker, WorkerFailed
from sakshya_trail.store import Store

FAKE = [sys.executable, str(Path(__file__).parent / "fixtures" / "fake_ocr_worker.py")]
T = datetime(2026, 12, 19, 12, 0, tzinfo=IST)


def png(w=400, h=800, mode="RGB") -> bytes:
    buf = io.BytesIO()
    Image.new(mode, (w, h), "white").save(buf, "PNG")
    return buf.getvalue()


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


def case_with(tmp_path, files: dict[str, bytes]):
    """A store with these files added, sorted and read."""
    folder = tmp_path / "case"
    paths = []
    for name, data in files.items():
        p = folder / "screenshots" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        paths.append(p)
    db = Store("CX", tmp_path / "runs")
    sort.classify(intake.add("CX", paths, db), db)
    read.run("CX", db)
    return db


# ---------------------------------------------------------------- the picture itself

def test_a_normal_screenshot_has_no_problem():
    assert claims.picture_problem(png()) == (None, [])


def test_bytes_that_are_not_a_picture_are_a_problem_not_a_crash():
    problem, _ = claims.picture_problem(b"PK\x03\x04 this is a zip, not a png" * 100)
    assert "cannot be opened as a picture" in problem["message"]


def test_a_truncated_picture_is_a_problem():
    problem, _ = claims.picture_problem(png()[:200])
    assert problem is not None


def test_a_huge_picture_is_refused_before_it_is_decoded():
    problem, _ = claims.picture_problem(png(9000, 9000, mode="1"))          # 81 megapixels
    assert "too large" in problem["message"]


def test_a_thumbnail_is_too_small_to_read():
    problem, _ = claims.picture_problem(png(30, 30))
    assert "too small" in problem["message"]


def test_an_animated_picture_is_read_from_its_first_frame():
    buf = io.BytesIO()
    frames = [Image.new("RGB", (200, 400), c) for c in ("white", "black")]
    frames[0].save(buf, "GIF", save_all=True, append_images=frames[1:])
    problem, notes = claims.picture_problem(buf.getvalue())
    assert problem is None and notes == ["the picture has more than one frame; the first is read"]


def test_a_file_too_big_on_disk_is_refused_without_opening_it():
    problem, _ = claims.picture_problem(b"\x00" * (claims.MAX_BYTES + 1))
    assert "too large" in problem["message"]


# ---------------------------------------------------------------- the worker process

def test_the_worker_answers_and_ignores_engine_noise_on_stdout(tmp_path):
    w = OcrWorker(cmd=FAKE, first_timeout=20, timeout=5)
    try:
        r = w.read(tmp_path / "receipt.png")
        assert r["engine"] == "paddleocr" and "435100000001" in r["result"]["text"]
    finally:
        w.stop()


def test_a_crashing_worker_is_a_failure_and_the_next_picture_gets_a_fresh_worker(tmp_path):
    w = OcrWorker(cmd=FAKE, first_timeout=20, timeout=5)
    try:
        with pytest.raises(WorkerFailed, match="stopped"):
            w.read(tmp_path / "crash.png")
        assert w.read(tmp_path / "fine.png")["engine"] == "paddleocr"
        assert w.disabled is None
    finally:
        w.stop()


def test_a_hanging_worker_is_stopped_at_the_time_limit(tmp_path):
    w = OcrWorker(cmd=FAKE, first_timeout=3, timeout=3)
    started = time.monotonic()
    try:
        with pytest.raises(WorkerFailed, match="no answer within 3 s"):
            w.read(tmp_path / "hang.png")
        assert time.monotonic() - started < 15 and w.pid() is None
    finally:
        w.stop()


def test_two_failures_in_a_row_turn_paddleocr_off_until_restart(tmp_path):
    w = OcrWorker(cmd=FAKE, first_timeout=20, timeout=5)
    try:
        for _ in range(2):
            with pytest.raises(WorkerFailed):
                w.read(tmp_path / "crash.png")
        assert w.disabled and "not used again" in w.disabled
        with pytest.raises(WorkerFailed, match="not used again"):
            w.read(tmp_path / "fine.png")
    finally:
        w.stop()


# ---------------------------------------------------------------- a screenshot in a case

def test_a_screenshot_becomes_a_claim_with_its_reading(tmp_path, fake_ocr):
    db = case_with(tmp_path, {"V1_receipt.png": png()})
    (screen,) = db.all("screen_readings")
    (claim,) = [o for o in db.all("observations") if o.kind == "claim"]
    assert screen.engine == "paddleocr" and not screen.from_cache and screen.layout == "payment_app"
    assert screen.claim_ids == [claim.obs_id] and len(screen.lines) == 9
    assert (claim.utr, claim.amount_paise, claim.counterparty_upi) == ("435100000001", 2000000, "holder1@okaxis")
    assert claim.ai_read and claim.provenance.method == "ocr_rules" and claim.field_sources["utr"].bbox


def test_the_same_picture_is_read_from_the_cache_the_second_time(tmp_path, fake_ocr):
    case_with(tmp_path / "a", {"V1_receipt.png": png()})
    fake_ocr.stop()
    fake_ocr.cmd = [sys.executable, "-c", "import sys; sys.exit(9)"]      # the engine is gone now
    db = case_with(tmp_path / "b", {"V1_receipt.png": png()})
    (screen,) = db.all("screen_readings")
    (claim,) = [o for o in db.all("observations") if o.kind == "claim"]
    assert screen.from_cache and screen.seconds == 0.0
    assert claim.provenance.method == "cache" and claim.provenance.cache_key
    assert claim.utr == "435100000001"


def test_when_no_engine_can_read_the_officer_is_asked_to_type_the_payment(tmp_path, fake_ocr):
    db = case_with(tmp_path, {"noengine.png": png()})
    (screen,) = db.all("screen_readings")
    checks = [k for k in db.all("checks") if k.code == "FILE_UNREADABLE"]
    assert screen.engine is None and screen.claim_ids == []
    assert len(checks) == 1 and "Type the payment" in checks[0].what_to_do


def test_a_picture_with_only_a_date_and_time_is_no_payment_claim(tmp_path, fake_ocr):
    db = case_with(tmp_path, {"V1_timeonly_chat.png": png()})
    (screen,) = db.all("screen_readings")
    assert screen.engine == "paddleocr" and screen.claim_ids == []
    assert [o for o in db.all("observations") if o.kind == "claim"] == []


def test_a_broken_picture_is_a_check_and_no_ocr_runs(tmp_path, fake_ocr):
    db = case_with(tmp_path, {"broken.png": b"\x89PNG\r\n\x1a\n" + b"\x00" * 50})
    (screen,) = db.all("screen_readings")
    assert screen.engine is None and fake_ocr.served == 0
    assert [k.code for k in db.all("checks")] == ["FILE_UNREADABLE"]


# ---------------------------------------------------------------- the officer's decisions

def decide(db, target_type, target_id, action, value=None):
    n = len(db.decisions()) + 1
    db.add_decision(Decision(decision_id=f"D{n:03d}", case_id=db.case_id, revision=db.revision(),
                             target_type=target_type, target_id=target_id, action=action, old_value_json=None,
                             new_value_json=value, note="", decided_at=T, decided_by="SI Synthetic"))


def test_a_corrected_claim_keeps_the_officers_values(tmp_path, fake_ocr):
    db = case_with(tmp_path, {"V1_receipt.png": png()})
    (claim,) = claims.current(db)
    decide(db, DecisionTargetType.observation, claim.obs_id, DecisionAction.correct, {"amount_paise": 1950000})
    (now,) = claims.current(db)
    assert now.amount_paise == 1950000 and now.confirmed_by_officer and now.utr == "435100000001"


def test_a_rejected_claim_and_a_removed_file_drop_out(tmp_path, fake_ocr):
    db = case_with(tmp_path, {"V1_receipt.png": png()})
    (claim,) = claims.current(db)
    decide(db, DecisionTargetType.observation, claim.obs_id, DecisionAction.reject)
    assert claims.current(db) == []
    db2 = case_with(tmp_path / "x", {"V1_receipt.png": png()})
    decide(db2, DecisionTargetType.evidence_kind, claim.source.evidence_id, DecisionAction.reject)
    assert claims.current(db2) == []


def test_a_payment_typed_from_an_unreadable_picture_becomes_a_claim(tmp_path, fake_ocr):
    db = case_with(tmp_path, {"noengine.png": png()})
    eid = db.all("evidence")[0].evidence_id
    decide(db, DecisionTargetType.observation, f"{eid}:form", DecisionAction.correct,
           {"utr": "435100000005", "amount_paise": 1500000, "ts": "2026-11-14T11:30:00+05:30",
            "payer": "999100000102", "payee": "holder2@okicici"})
    (typed,) = claims.current(db)
    assert (typed.utr, typed.amount_paise, typed.claim_payer_acct) == ("435100000005", 1500000, "999100000102")
    assert typed.provenance.method == "officer" and not typed.ai_read and typed.confirmed_by_officer


# ---------------------------------------------------------------- claims against payments

def transfer(tid, utr, paise):
    from sakshya_trail.contracts import Source, Transfer
    t = datetime(2026, 11, 14, 10, 0, tzinfo=IST)
    return Transfer(transfer_id=tid, case_id="CX", utr=utr, from_entity="N1", to_entity="N2", amount_paise=paise,
                    ts=t, txn_type="UPI", status="ok", order_key=(t, 1), obs_ids=[],
                    sources=[Source(evidence_id="E9", file="s.csv", sha256="a" * 64, row=3)],
                    trail_report_match="matched", seen_in="both")


def test_a_claim_with_the_same_utr_and_amount_supports_the_payment(tmp_path, fake_ocr):
    db = case_with(tmp_path, {"V1_receipt.png": png()})
    ts = [transfer("T1", "435100000001", 2000000)]
    assert claims.run(db, ts) == [] and claims.supports(db, ts) == {"T1": ["E01:ocr"]}


def test_another_amount_for_the_same_utr_is_a_mismatch_with_both_values(tmp_path, fake_ocr):
    db = case_with(tmp_path, {"V1_receipt.png": png()})
    (k,) = claims.run(db, [transfer("T1", "435100000001", 1800000)])
    assert k.code == "CLAIM_MISMATCH" and "Rs 20,000" in k.message and "Rs 18,000" in k.message


def test_a_utr_the_trail_does_not_have_is_not_found(tmp_path, fake_ocr):
    db = case_with(tmp_path, {"V1_receipt.png": png()})
    (k,) = claims.run(db, [transfer("T1", "999999999999", 2000000)])
    assert k.code == "CLAIM_NOT_FOUND" and k.severity == "warn" and claims.supports(db, []) == {}


# ---------------------------------------------------------------- review fixes (GPT review of section A)

def _alive(pid: int) -> bool:
    """Is this process still running? (Windows: OpenProcess + exit code; never signals the process.)"""
    if sys.platform != "win32":
        import os
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        return True
    import ctypes
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(0x1000, False, pid)              # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    code = ctypes.c_ulong()
    k32.GetExitCodeProcess(h, ctypes.byref(code))
    k32.CloseHandle(h)
    return code.value == 259                             # STILL_ACTIVE


def test_a_hung_worker_is_stopped_with_the_interpreter_under_the_launcher(tmp_path, monkeypatch):
    pid_file = tmp_path / "pid.txt"
    monkeypatch.setenv("FAKE_OCR_PID_FILE", str(pid_file))
    w = OcrWorker(cmd=FAKE, first_timeout=3, timeout=3)
    try:
        with pytest.raises(WorkerFailed):
            w.read(tmp_path / "hang.png")
    finally:
        w.stop()
    pid = int(pid_file.read_text())
    deadline = time.monotonic() + 10
    while _alive(pid) and time.monotonic() < deadline:
        time.sleep(0.2)
    assert not _alive(pid)


def test_the_worker_reads_the_bytes_that_were_hashed_and_refuses_a_changed_file(tmp_path):
    import hashlib
    import json
    import subprocess

    pic = tmp_path / "receipt.png"
    pic.write_bytes(png())
    good = hashlib.sha256(pic.read_bytes()).hexdigest()
    reqs = "".join(json.dumps({"id": i, "path": str(pic), "sha256": sha, "engines": ["no-such-engine"]}) + "\n"
                   for i, sha in ((1, good), (2, "0" * 64)))
    code = Path(__file__).resolve().parents[1]
    done = subprocess.run([sys.executable, "-m", "sakshya_trail.ocr_worker"], input=reqs, capture_output=True,
                          text=True, timeout=120, cwd=code, env={**__import__("os").environ, "PYTHONPATH": str(code)})
    a, b = (json.loads(x) for x in done.stdout.strip().splitlines()[-2:])
    assert a["id"] == 1 and a["ok"] and a["reading"]["engine"] is None
    assert b["id"] == 2 and not b["ok"] and "changed" in b["error"]


def test_a_picture_format_that_is_not_allowed_is_never_decoded(monkeypatch):
    from PIL import EpsImagePlugin

    buf = io.BytesIO()
    Image.new("RGB", (200, 400), "white").save(buf, "EPS")
    decoded = []
    monkeypatch.setattr(EpsImagePlugin.EpsImageFile, "load", lambda self: decoded.append(1))
    problem, _ = claims.picture_problem(buf.getvalue())
    assert problem is not None and decoded == []


def test_a_many_page_tiff_is_not_walked_page_by_page(monkeypatch):
    from PIL import TiffImagePlugin

    buf = io.BytesIO()
    pages = [Image.new("RGB", (200, 400), c) for c in ("white", "black", "white")]
    pages[0].save(buf, "TIFF", save_all=True, append_images=pages[1:])
    counted = []
    monkeypatch.setattr(TiffImagePlugin.TiffImageFile, "n_frames",
                        property(lambda self: counted.append(1) or 3))
    problem, notes = claims.picture_problem(buf.getvalue())
    assert problem is None and counted == [] and notes == ["the picture has more than one frame; the first is read"]


def test_an_engine_that_cannot_read_twice_in_a_row_is_turned_off(tmp_path):
    w = OcrWorker(cmd=FAKE, first_timeout=20, timeout=5)
    try:
        for _ in range(2):
            assert w.read(tmp_path / "noengine.png")["engine"] is None
        assert w.disabled and "not used again" in w.disabled
    finally:
        w.stop()


def test_a_decision_made_on_another_reading_is_not_applied_and_says_so(tmp_path, fake_ocr):
    db = case_with(tmp_path, {"V1_receipt.png": png()})
    n = len(db.decisions()) + 1
    db.add_decision(Decision(decision_id=f"D{n:03d}", case_id="CX", revision=db.revision(),
                             target_type=DecisionTargetType.observation, target_id="E01:ocr",
                             action=DecisionAction.reject,
                             old_value_json={"utr": "435100000999", "amount_paise": 750000},
                             new_value_json=None, note="", decided_at=T, decided_by="SI Synthetic"))
    (claim,) = claims.current(db)
    assert claim.utr == "435100000001"                                    # still there: the rejection was for another
    checks = claims.run(db, [])
    stale = [k for k in checks if k.code == "SOURCES_DISAGREE"]
    assert len(stale) == 1 and "435100000999" in stale[0].message and "435100000001" in stale[0].message


def test_a_decision_made_on_this_reading_is_applied(tmp_path, fake_ocr):
    db = case_with(tmp_path, {"V1_receipt.png": png()})
    n = len(db.decisions()) + 1
    db.add_decision(Decision(decision_id=f"D{n:03d}", case_id="CX", revision=db.revision(),
                             target_type=DecisionTargetType.observation, target_id="E01:ocr",
                             action=DecisionAction.reject,
                             old_value_json={"utr": "435100000001", "amount_paise": 2000000},
                             new_value_json=None, note="", decided_at=T, decided_by="SI Synthetic"))
    assert claims.current(db) == []


def test_a_corrected_party_takes_the_officers_source_and_drops_the_old_one(tmp_path, fake_ocr):
    db = case_with(tmp_path, {"V1_receipt.png": png()})
    decide(db, DecisionTargetType.observation, "E01:ocr", DecisionAction.correct,
           {"payee": "556677889900", "utr": "435100000001"})
    (claim,) = claims.current(db)
    assert claim.counterparty_acct == "556677889900" and claim.counterparty_upi is None
    assert "counterparty_upi" not in claim.field_sources and "counterparty_upi" not in claim.fields_conf
    assert claim.fields_conf["counterparty_acct"] == 1.0 and claim.field_sources["counterparty_acct"].bbox is None


def test_two_payments_that_fit_a_claim_without_utr_are_ambiguous_not_missing(tmp_path, fake_ocr):
    from sakshya_trail.contracts import Transfer
    db = case_with(tmp_path, {"V1_receipt.png": png()})
    decide(db, DecisionTargetType.observation, "E01:ocr", DecisionAction.correct, {"utr": None})
    t0 = datetime(2026, 11, 14, 10, 0, tzinfo=IST)
    ts = [transfer(f"T{i}", None, 2000000).model_copy(update={"ts": t0 + __import__("datetime").timedelta(minutes=i)})
          for i in (1, 3)]
    assert all(isinstance(t, Transfer) for t in ts)
    checks = claims.run(db, ts)
    assert [k.code for k in checks] == ["AMBIGUOUS_MATCH"] and "2 payments" in checks[0].message


def test_a_claim_with_no_utr_and_no_time_says_it_cannot_be_matched(tmp_path, fake_ocr):
    db = case_with(tmp_path, {"V1_receipt.png": png()})
    decide(db, DecisionTargetType.observation, "E01:ocr", DecisionAction.correct, {"utr": None, "ts": None})
    (k,) = claims.run(db, [])
    assert k.code == "CLAIM_NOT_FOUND" and "no UTR and no time" in k.message


def test_tesseract_runs_in_its_own_worker_when_paddleocr_crashes(tmp_path, fake_ocr, monkeypatch):
    tw = OcrWorker(cmd=FAKE, first_timeout=20, timeout=5)
    claims.set_tess_worker(tw)
    monkeypatch.setattr(claims, "tesseract_ready", lambda: None)
    try:
        db = case_with(tmp_path, {"crash_receipt.png": png()})
        (screen,) = db.all("screen_readings")
        assert screen.engine == "tesseract" and tw.served == 1
    finally:
        claims.set_tess_worker(None)
