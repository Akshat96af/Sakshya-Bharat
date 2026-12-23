"""The loading bar's engine hooks (progress.py in read.run, claims, pdfread, pipeline.recompute) change nothing that
is read or computed: a case read with a progress receiver and without one gives the same money (holds, shares and
next-bank notices under both SOP rules), the same checks and the same process log entries once the time fields are
removed, and the log's hash chain holds. Nothing about progress is written to the log.

Uses data/cases/2_mistakes_in_xl and the OCR cache (SAKSHYA_OCR_CACHE, or code/data/runs/ocr_cache): with a cold
cache its 3 pictures are read by OCR once, which is slow but gives the same answer.
"""

from pathlib import Path

import pytest

from sakshya_trail import claims, log, pipeline, progress, read
from sakshya_trail.contracts import EvidenceKind

CASE = Path(__file__).resolve().parents[1] / "data" / "cases" / "2_mistakes_in_xl"
TIME_FIELDS = {"ts", "duration_ms", "prev_hash"}


def outcome(store, res) -> dict:
    money = {rule: ([a.model_dump(mode="json") for a in res.splits[rule]],
                    [s.model_dump(mode="json") for s in res.shares[rule]],
                    [n.model_dump(mode="json") for n in res.notices[rule]]) for rule in ("sequence", "pro_rata")}
    checks = sorted((k.check_id, k.code.value, k.severity.value, k.message) for k in res.checks)
    entries = [{k: v for k, v in e.model_dump(mode="json").items() if k not in TIME_FIELDS}
               for e in log.read(store.case_id, store.runs_dir)]
    return {"money": money, "checks": checks, "log": entries}


@pytest.fixture(scope="module")
def both(tmp_path_factory):
    plain_dir, tracked_dir = tmp_path_factory.mktemp("plain"), tmp_path_factory.mktemp("tracked")
    store, res = pipeline.run_folder(CASE, runs_dir=plain_dir)
    with store:
        plain = outcome(store, res)
        assert log.chain_ok(store.case_id, plain_dir)
    seen: list[dict] = []
    with progress.sink(seen.append) as tracker:
        store, res = pipeline.run_folder(CASE, runs_dir=tracked_dir)
    with store:
        tracked = outcome(store, res)
        assert log.chain_ok(store.case_id, tracked_dir)
        todo = [ev for ev in store.all("evidence") if ev.status.value == "ok" and ev.kind in read.READ_KINDS]
    return plain, tracked, seen, tracker, todo


def test_money_checks_and_log_are_the_same_with_and_without_a_sink(both):
    plain, tracked, _, _, _ = both
    assert plain["money"]["sequence"][0], "the case should hold money somewhere"
    assert tracked["money"] == plain["money"]
    assert tracked["checks"] == plain["checks"]
    assert tracked["log"] == plain["log"]


def test_nothing_about_progress_reaches_the_log(both):
    _, tracked, _, _, _ = both
    text = " ".join(str(e) for e in tracked["log"]).lower()
    for word in ("percent", "progress", "model start", "second reader…", "scanned page"):
        assert word not in text


def test_the_plan_counts_the_files_read_run_reads(both):
    _, tracked, seen, tracker, todo = both
    read_entry = next(e for e in tracked["log"] if e["action"] == "read_files")
    read_in = read_entry["counts"]["in"]                          # the log's count of files read
    assert tracker.items == len(todo) == read_in == len(read_entry["files"])
    pcts = [s["percent"] for s in seen]
    assert pcts == sorted(pcts) and max(pcts) == progress.CAP   # the trail and split closed the plan
    assert [s["item"] for s in seen if s["item"]][-1] == len(todo)


def test_cached_reading_agrees_with_ocr_reading(both):
    *_, todo = both
    pictures = [ev for ev in todo if ev.kind == EvidenceKind.screenshot]
    assert pictures
    for ev in pictures:
        data = Path(ev.stored_path).read_bytes()
        hit = claims.cached_reading(ev.sha256)
        reading, from_cache, _, _ = claims.ocr_reading(Path(ev.stored_path), data, ev.sha256)
        assert from_cache and hit == reading                    # read once above, so now in the cache


def test_model_start_sits_on_the_first_uncached_picture_only(both, monkeypatch):
    *_, todo = both
    pictures = [ev.sha256 for ev in todo if ev.kind == EvidenceKind.screenshot]
    uncached = set(pictures[1:])                                  # the first picture cached, the others not
    monkeypatch.setattr(claims, "cached_reading", lambda sha: None if sha in uncached else {"engine": "x"})
    monkeypatch.setattr(claims, "paddle_ready", lambda: None)
    monkeypatch.setattr(claims, "worker_running", lambda: False)
    units = dict(read.progress_plan(todo))
    names = {ev.sha256: ev.file for ev in todo}
    first_new = next(ev.file for ev in todo if ev.sha256 in uncached)
    for ev in todo:
        expected = progress.OTHER
        if ev.sha256 in uncached:
            expected = progress.PICTURE_NEW + (progress.MODEL_START if ev.file == first_new else 0.0)
        assert units[ev.file] == expected, ev.file
    assert units[names[pictures[0]]] == progress.OTHER
    monkeypatch.setattr(claims, "worker_running", lambda: True)  # the worker is up: no model start at all
    assert max(u for _, u in read.progress_plan(todo)) == progress.PICTURE_NEW


def test_without_a_sink_no_plan_is_worked_out(monkeypatch, tmp_path):
    monkeypatch.setattr(read, "progress_plan", lambda todo: (_ for _ in ()).throw(AssertionError("planned")))
    store, _ = pipeline.run_folder(CASE, runs_dir=tmp_path)
    store.close()


def test_a_statement_saved_as_a_photo_weighs_as_a_picture(both, monkeypatch):
    """anyfile reads a statement or complaint saved as a photo by the same OCR, so the plan weighs it as a picture:
    otherwise the bar would sit still on it and then jump."""
    *_, todo = both
    statement = next(ev for ev in todo if ev.kind == EvidenceKind.statement)
    photo = statement.model_copy(update={"stored_path": str(Path(statement.stored_path).with_suffix(".jpg"))})
    monkeypatch.setattr(claims, "cached_reading", lambda sha: None)
    monkeypatch.setattr(claims, "paddle_ready", lambda: None)
    monkeypatch.setattr(claims, "worker_running", lambda: True)
    others = [ev for ev in todo if ev.kind != EvidenceKind.screenshot and ev is not statement]
    units = [u for _, u in read.progress_plan([photo, *others])]
    assert units[0] == progress.PICTURE_NEW
    assert all(u == progress.OTHER for u in units[1:])
    monkeypatch.setattr(claims, "cached_reading", lambda sha: {"engine": "x"})   # read before: instant
    assert read.progress_plan([photo])[0][1] == progress.OTHER
