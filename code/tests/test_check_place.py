"""web/check_place.py and the Developer panel's Reset (web/server.py set_aside, POST /api/reset).

A clean case shows no check while its victim payments wait for the Approve step, and none after; a messy case keeps
its real problems (serious ones always) on their files; Reset puts every case back to Not started, moves the work
aside; Reset sets the reading cache aside too, start-up keeps it.

Run: pytest -q tests/test_check_place.py
"""

from pathlib import Path

import pytest

from app import case as cs
from sakshya_trail import claims, pipeline
from web import check_place
from web import server as web

CASES = Path(__file__).resolve().parents[1] / "data" / "cases"


def _view(case_id, runs):
    store, _ = pipeline.run_folder(CASES / case_id, runs)
    meta = next(m for m in cs.scan_cases()[0] if m.case_id == case_id)
    return store, meta


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("SAKSHYA_CASES", str(CASES))
    monkeypatch.setenv("SAKSHYA_RUNS", str(tmp_path / "runs"))
    return tmp_path / "runs"


def _not_hindi_digits(v, checks):
    """Case 1's V2_sms_hindi.png is written in Hindi digits on purpose (23 Dec): every value read from converted
    digits is flagged for the officer (OCR_LOW_CONFIDENCE on that picture). Any other check is a real one."""
    sms = {e.evidence_id for e in v.evidence if e.file.endswith("V2_sms_hindi.png")}
    return [k for k in checks if not (k.code.value == "OCR_LOW_CONFIDENCE"
                                      and {s.evidence_id for s in k.sources} <= sms)]


def test_a_clean_case_shows_no_check_before_or_after_approve(env):
    store, meta = _view("1_simple", env)
    v = cs.load(store, meta)
    assert v.checks, "the engine still raises the Approve step's checks"
    assert check_place.waiting(v) == check_place.WAIT_FOR_CONFIRM
    assert _not_hindi_digits(v, check_place.shown(v)) == []
    pipeline.confirm_proposed_seeds(store, "Inspector Test Officer")
    pipeline.recompute(store)
    v = cs.load(store, meta)
    assert _not_hindi_digits(v, v.checks) == [] and check_place.waiting(v) == frozenset()
    store.close()


def test_a_messy_case_keeps_its_real_problems_on_their_files(env):
    store, meta = _view("4_messy_files", env)
    v = cs.load(store, meta)
    shown = check_place.shown(v)
    codes = {k.code.value for k in shown}
    assert {"BALANCE_BREAK", "PASSWORD_PENDING"} <= codes
    assert not codes & {c.value for c in check_place.WAIT_FOR_CONFIRM}
    assert all(k in shown for k in v.serious), "a serious check is never hidden"
    bob = next(e for e in v.evidence if e.file.endswith("M1_bob.pdf"))
    assert "BALANCE_BREAK" in {k.code.value for k in check_place.for_file(v, bob.evidence_id)}
    store.close()


def test_reset_sets_every_case_aside_and_keeps_the_cache(env):
    store, _ = _view("1_simple", env)
    store.close()
    cache = env / "ocr_cache"
    cache.mkdir(parents=True, exist_ok=True)
    (cache / "kept.json").write_text("{}", encoding="utf-8")
    where = web.set_aside()
    assert where is not None and (where / "1_simple.sqlite").is_file()
    assert not (env / "1_simple.sqlite").exists() and not (env / "1_simple").exists()
    assert (cache / "kept.json").is_file()
    assert web.set_aside() is None, "nothing left to set aside"


def test_reset_sets_the_reading_cache_aside_and_start_up_keeps_it(env, monkeypatch):
    cache = env / "ocr_cache"
    cache.mkdir(parents=True, exist_ok=True)
    (cache / "read.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(claims, "CACHE_DIR", cache)
    monkeypatch.setattr(web, "index_every_case", lambda say=None: 0)   # no re-reading in this test
    assert web.set_aside() is None and (cache / "read.json").is_file(), "start-up keeps the cache"
    where = web.reset_cases()
    assert where is not None and (where / "ocr_cache" / "read.json").is_file(), "set aside, never deleted"
    assert not cache.exists()
    assert "read again" in web.RESET_NOTE
    assert web.reset_cases() is None, "nothing left to set aside"


def test_reset_leaves_a_cache_outside_the_runs_folder_alone(env, tmp_path, monkeypatch):
    cache = tmp_path / "elsewhere" / "ocr_cache"
    cache.mkdir(parents=True)
    (cache / "read.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(claims, "CACHE_DIR", cache)
    monkeypatch.setattr(web, "index_every_case", lambda say=None: 0)
    web.reset_cases()
    assert (cache / "read.json").is_file()
