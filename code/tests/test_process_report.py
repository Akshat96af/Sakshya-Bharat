"""The process report (log.report): built from the process log only, it shows what was read, joined and split,
what the officer decided, every file's sha256 and every line's hash, and says whether the chain is intact."""

import hashlib
from pathlib import Path

import pytest

from sakshya_trail import log, pipeline

CODE = Path(__file__).resolve().parents[1]
C01 = CODE / "data" / "extra_reference" / "cases" / "C01"


@pytest.fixture
def c01(tmp_path):
    runs = tmp_path / "runs"
    store, _ = pipeline.run_folder(C01, runs)
    pipeline.confirm_proposed_seeds(store, "SI Test Officer")
    pipeline.recompute(store)
    yield store, runs
    store.close()


def log_lines(runs) -> list[str]:
    return (runs / "C01" / "process_log.jsonl").read_text(encoding="utf-8").splitlines()


def test_the_report_shows_the_files_steps_and_the_officers_decisions_with_their_hashes(c01):
    store, runs = c01
    page = log.report("C01", runs)
    assert page.startswith("<!DOCTYPE html>") and "Process report" in page
    for ev in store.all("evidence"):
        assert ev.sha256 in page                                    # each file's sha256 in full
    for line in log_lines(runs):
        assert hashlib.sha256(line.encode("utf-8")).hexdigest() in page     # each line's hash, to check by hand
    assert "SI Test Officer confirmed 2 victim payment(s)" in page
    assert "Chain intact" in page and f"{len(log_lines(runs))} entries" in page
    decisions = page.split("What the officer decided")[1].split("</table>")[0]
    assert "confirmed 2 victim payment(s)" in decisions and "Sorted 4 file(s)" not in decisions


def test_the_same_log_gives_the_same_report(c01):
    _, runs = c01
    assert log.report("C01", runs) == log.report("C01", runs)


def test_a_changed_log_is_reported_as_broken(c01):
    _, runs = c01
    path = runs / "C01" / "process_log.jsonl"
    path.write_text(path.read_text(encoding="utf-8").replace("Sorted 4 file(s)", "Sorted 5 file(s)"),
                    encoding="utf-8", newline="\n")
    page = log.report("C01", runs)
    assert "Chain broken" in page and "Chain intact" not in page


def test_what_the_log_says_is_shown_as_text_never_as_markup(tmp_path):
    log.record("X1", 0, "decision", "note", 'Officer wrote <script>alert("x")</script> & left', actor="officer",
               runs_dir=tmp_path)
    page = log.report("X1", tmp_path)
    assert "<script>alert" not in page and "&lt;script&gt;" in page


@pytest.mark.parametrize("damage", ["deleted", "emptied", "not text"])
def test_a_log_deleted_emptied_or_unreadable_after_steps_were_logged_is_reported_as_broken(c01, damage):
    """The case file keeps the line count, so a log that is gone, empty or unreadable is not a new case."""
    _, runs = c01
    path = runs / "C01" / "process_log.jsonl"
    if damage == "deleted":
        path.unlink()
    elif damage == "emptied":
        path.write_bytes(b"")
    else:
        path.write_bytes(b"\xff\xfe not utf-8 \xc3")
    page = log.report("C01", runs)
    assert "Chain broken" in page and "Chain intact" not in page
    assert "No step of this case has been logged yet" not in page


def test_a_case_with_no_log_says_so(tmp_path):
    page = log.report("NONE", tmp_path)
    assert "No step of this case has been logged yet." in page
