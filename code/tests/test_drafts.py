"""drafts.py: the papers, drafted from the officer's approved holds only: the s.106(1) notice to each bank with the
exact amount, the notice to the next bank where no statement is in yet, the s.106(3) report to the Magistrate (an
s.107 application where the case's legal basis says so), and the evidence register with the Part A details of the
s.63 BSA certificate (full sha256). Legal phrases carry [verify], unknown facts [fill: ...], and every paper says
PROVISIONAL while a serious check is open, a reading is unchecked or an approval went stale.

Run: pytest -q tests/test_drafts.py
"""

import re
import shutil
from pathlib import Path

import pytest

from sakshya_trail import approve, drafts, log, pipeline, review
from sakshya_trail.contracts import DraftStatus, HoldCandidateStatus, PaperType, Rule, TxnStatus

CASES = Path(__file__).resolve().parents[1] / "data" / "extra_reference" / "cases"
BY = "SI Synthetic"
M1, M2, M3 = "999200000201", "999200000202", "999200000203"


def worked(store, rule=Rule.sequence, approve_all=True):
    review.confirm_statements(store, BY)
    pipeline.confirm_proposed_seeds(store, BY)
    pipeline.recompute(store)
    approve.choose_rule(store, rule, BY)
    if approve_all:
        for h in approve.hold_candidates(store):
            approve.approve_hold(store, h.rule, h.entity_id, BY)
    return store


@pytest.fixture
def c01(tmp_path):
    store, _ = pipeline.run_folder(CASES / "C01", runs_dir=tmp_path)
    yield store
    store.close()


def by_type(papers, paper_type):
    return [p for p in papers if p.paper_type == paper_type]


def text(p) -> str:
    """The paper's words without tags, spaces made single."""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", p.html))


# ---------------------------------------------------------------- amounts in words

@pytest.mark.parametrize("paise, words", [
    (1900000, "Rupees nineteen thousand only"),
    (200000, "Rupees two thousand only"),
    (100, "Rupees one only"),
    (20654350, "Rupees two lakh six thousand five hundred forty-three and fifty paise only"),
    (12345678990, ("Rupees twelve crore thirty-four lakh fifty-six thousand seven hundred eighty-nine and ninety "
                   "paise only")),
    (0, "Rupees zero only"),
])
def test_an_amount_is_written_in_words_the_indian_way(paise, words):
    assert drafts.rupees_words(paise) == words


# ---------------------------------------------------------------- what is drafted

def test_with_nothing_approved_only_the_evidence_register_is_drafted(c01):
    papers = drafts.compose(c01)
    assert [p.paper_type for p in papers] == [PaperType.s63_part_a]


def test_c01_papers_follow_the_approved_holds(c01):
    worked(c01)
    papers = drafts.compose(c01)
    assert [p.paper_type for p in papers] == [PaperType.s106_notice, PaperType.next_bank_notice,
                                             PaperType.seizure_report_magistrate, PaperType.s63_part_a]
    notice = by_type(papers, PaperType.s106_notice)[0]
    words = text(notice)
    assert "ICICI Bank" in words and M2 in words and "Rs 19,000.00" in words
    assert "Rupees nineteen thousand only" in words
    assert M3 not in words and "Rs 2,000.00" not in words                      # only this bank's exact hold
    assert "0101/2026" in words and "[verify]" in words and "[fill:" in words
    assert notice.from_approved == [f"sequence:{M2}"]
    assert notice.filled["amount"] == "Rs 19,000.00"
    assert any("106(1)" in v for v in notice.verify_marks)
    nxt = by_type(papers, PaperType.next_bank_notice)[0]
    assert "HDFC Bank" in text(nxt) and M3 in text(nxt) and "up to Rs 2,000.00" in text(nxt)
    assert "435100000004" in text(nxt)                                           # the payment that reached it


def test_each_figure_in_a_notice_names_where_it_was_read(c01):
    worked(c01)
    notice = by_type(drafts.compose(c01), PaperType.s106_notice)[0]
    words = text(notice)
    assert "435100000003" in words and "435100000005" in words                  # the payments into the account
    assert "E02 row 9" in words and "E02 row 10" in words                       # and where each is printed
    assert "SYNTHETIC HOLDER TWO" in words                                      # the holder printed in E02


def test_the_report_to_the_magistrate_gives_each_victims_share_under_the_rule_in_use(c01):
    worked(c01, Rule.sequence)
    report = by_type(drafts.compose(c01), PaperType.seizure_report_magistrate)[0]
    words = text(report)
    assert "106(3)" in words and "Rs 19,000.00" in words
    assert re.search(r"Victim 1 .*?Rs 10,000\.00", words) and re.search(r"Victim 2 .*?Rs 9,000\.00", words)
    assert M3 in words and "statement" in words                                 # awaited, up to, not seized
    assert sorted(report.from_approved) == [f"sequence:{M2}", f"sequence:{M3}"]


def test_the_pro_rata_rule_gives_the_pro_rata_shares(tmp_path):
    store, _ = pipeline.run_folder(CASES / "C01", runs_dir=tmp_path)
    try:
        worked(store, Rule.pro_rata)
        words = text(by_type(drafts.compose(store), PaperType.seizure_report_magistrate)[0])
        assert "pro-rata" in words
        assert re.search(r"Victim 1 .*?Rs 7,600\.00", words) and re.search(r"Victim 2 .*?Rs 11,400\.00", words)
    finally:
        store.close()


def test_the_register_lists_every_file_with_its_full_hash(c01):
    review.remove_file(c01, "E04", BY, "a copy sent twice")
    register = by_type(drafts.compose(c01), PaperType.s63_part_a)[0]
    words = text(register)
    for e in c01.all("evidence"):
        assert e.sha256 in words and e.file in words                            # full, 64 characters
    assert "SHA-256" in words and "Part A" in words
    assert "a copy sent twice" in words                                         # a removed file stays listed


def test_only_approved_holds_that_are_not_stale_are_drafted(c01):
    worked(c01, approve_all=False)
    approve.approve_hold(c01, Rule.sequence, M2, BY)
    approve.reject_hold(c01, Rule.sequence, M3, BY, "the bank has already frozen it")
    papers = drafts.compose(c01)
    assert not by_type(papers, PaperType.next_bank_notice)
    review.correct_row(c01, "E02:r11", {"amount_paise": 500000}, BY)            # M2's hold moves: stale
    pipeline.recompute(c01)
    assert [h.status for h in approve.hold_candidates(c01) if h.entity_id == M2] == [HoldCandidateStatus.stale]
    papers = drafts.compose(c01)
    assert [p.paper_type for p in papers] == [PaperType.s63_part_a]
    assert any("stale" in r for r in papers[0].provisional)


# ---------------------------------------------------------------- provisional

def test_every_paper_is_provisional_while_a_serious_check_is_open(c01):
    worked(c01)
    copy = Path(next(e.stored_path for e in c01.all("evidence") if e.evidence_id == "E02"))
    copy.write_bytes(copy.read_bytes() + b"\n")                                  # the case copy changed
    pipeline.recompute(c01)
    papers = drafts.compose(c01)
    assert papers and all("PROVISIONAL" in p.html and p.provisional for p in papers)
    assert any("serious check" in r for r in papers[0].provisional)


def test_an_unconfirmed_statement_does_not_make_papers_provisional(c01):
    papers = drafts.compose(c01)       # only screenshot readings must be confirmed; statements are looked over
    assert not any("not yet checked" in r for r in papers[0].provisional)
    worked(c01)
    assert not any(p.provisional for p in drafts.compose(c01))


def test_values_from_the_files_are_escaped(c01):
    meta = c01.get("case_meta", "C01")
    c01.put("case_meta", "C01", meta.model_copy(update={"police_station": "PS <script>alert(1)</script>"}))
    worked(c01)
    for p in drafts.compose(c01):
        assert "<script>" not in p.html and "&lt;script&gt;" in p.html


def test_composing_twice_gives_the_same_papers(c01):
    worked(c01)
    assert [p.html for p in drafts.compose(c01)] == [p.html for p in drafts.compose(c01)]


# ---------------------------------------------------------------- saving

def test_saving_writes_the_papers_records_them_and_logs_it(c01):
    worked(c01, approve_all=False)
    approve.approve_hold(c01, Rule.sequence, M2, BY)
    assert drafts.outdated(c01) is None                                          # nothing saved yet
    saved = drafts.save(c01, BY)
    assert [d.paper_type for d in saved] == [PaperType.s106_notice, PaperType.seizure_report_magistrate,
                                             PaperType.s63_part_a]
    for d in saved:
        body = c01.runs_dir / d.body_path
        assert body.is_file() and d.status == DraftStatus.draft and d.revision == c01.revision()
    assert [d.draft_id for d in c01.all("drafts")] == [d.draft_id for d in saved]
    entry = log.read("C01", c01.runs_dir)[-1]
    assert entry.action == "draft_papers" and BY in entry.plain_en and len(entry.files) == 3
    assert drafts.outdated(c01) is False
    approve.approve_hold(c01, Rule.sequence, M3, BY)                             # one more approval
    assert drafts.outdated(c01) is True


def test_saving_needs_an_officer_name(c01):
    worked(c01)
    with pytest.raises(ValueError, match="officer"):
        drafts.save(c01, " ")


def test_a_case_under_section_107_gets_an_application_not_a_seizure_notice(tmp_path):
    case = tmp_path / "cases" / "C01"
    shutil.copytree(CASES / "C01", case)
    meta = (case / "case_meta.json").read_text(encoding="utf-8")
    (case / "case_meta.json").write_text(meta.replace('"s106_seizure"', '"s107_attachment"'), encoding="utf-8")
    store, _ = pipeline.run_folder(case, runs_dir=tmp_path / "runs")
    try:
        worked(store)
        kinds = [p.paper_type for p in drafts.compose(store)]
        assert PaperType.s106_notice not in kinds and PaperType.seizure_report_magistrate not in kinds
        assert PaperType.s107_application in kinds and PaperType.s63_part_a in kinds
        app = by_type(drafts.compose(store), PaperType.s107_application)[0]
        assert "107" in text(app) and "Rs 19,000.00" in text(app)
    finally:
        store.close()


# ---------------------------------------------------------------- review C (read-only GPT review) fixes

def test_a_failed_payment_into_the_account_is_named_apart_not_as_money_received(c01):
    worked(c01)
    t = c01.get("transfers", "T435100000005")
    c01.put("transfers", "T999", t.model_copy(update={"transfer_id": "T999", "utr": "999999999999",
                                                      "amount_paise": 5000000, "status": TxnStatus.failed}),
            group="trail")
    approve.approve_hold(c01, Rule.sequence, M2, BY)                  # the approval now covers it too
    words = text(by_type(drafts.compose(c01), PaperType.s106_notice)[0])
    received, _, rest = words.partition("Not counted")
    assert "999999999999" not in received.split("Payments into the account")[1]
    assert "999999999999" in rest and "failed" in rest


def test_a_provisional_paper_names_no_other_account_or_amount(c01):
    worked(c01)
    review.correct_row(c01, "E02:r11", {"amount_paise": 500000}, BY)    # M2's approval goes stale
    pipeline.recompute(c01)
    nxt = by_type(drafts.compose(c01), PaperType.next_bank_notice)[0]  # the notice to HDFC Bank about M3
    assert nxt.provisional and "PROVISIONAL" in nxt.html
    assert M2 not in text(nxt) and "stale" not in text(nxt)


def test_an_application_with_only_an_up_to_hold_asks_for_no_zero_amount(tmp_path):
    case = tmp_path / "cases" / "C01"
    shutil.copytree(CASES / "C01", case)
    meta = (case / "case_meta.json").read_text(encoding="utf-8")
    (case / "case_meta.json").write_text(meta.replace('"s106_seizure"', '"s107_attachment"'), encoding="utf-8")
    store, _ = pipeline.run_folder(case, runs_dir=tmp_path / "runs")
    try:
        worked(store, approve_all=False)
        approve.approve_hold(store, Rule.sequence, M3, BY)
        app = by_type(drafts.compose(store), PaperType.s107_application)[0]
        assert "Rs 0.00" not in text(app) and "up to Rs 2,000.00" in text(app)
        assert "Rs 0.00" not in app.title
    finally:
        store.close()


def test_the_report_leaves_the_date_of_each_bank_hold_to_fill(c01):
    worked(c01)
    report = by_type(drafts.compose(c01), PaperType.seizure_report_magistrate)[0]
    assert any("date the bank confirmed" in g for g in report.gaps)
    assert "Total seized" not in text(report)


def test_a_statement_copy_that_changed_gives_no_holder_name(c01):
    worked(c01)
    assert "SYNTHETIC HOLDER TWO" in text(by_type(drafts.compose(c01), PaperType.s106_notice)[0])
    copy = Path(next(e.stored_path for e in c01.all("evidence") if e.evidence_id == "E02"))
    copy.write_bytes(copy.read_bytes() + b"\n")
    assert "SYNTHETIC HOLDER TWO" not in text(by_type(drafts.compose(c01), PaperType.s106_notice)[0])


def test_a_save_that_fails_leaves_no_paper_file_or_record(c01, monkeypatch):
    worked(c01)

    def broken(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(log, "record", broken)
    with pytest.raises(OSError):
        drafts.save(c01, BY)
    assert c01.all("drafts") == []
    assert not list((c01.workspace / "papers").glob("*.html"))


def test_papers_are_never_written_through_a_redirected_folder(c01, tmp_path):
    worked(c01)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    link = c01.workspace / "papers"
    try:
        link.symlink_to(elsewhere, target_is_directory=True)
    except OSError:
        import subprocess
        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(elsewhere)], capture_output=True)
        if made.returncode != 0:
            pytest.skip("no symlink or junction can be made here")
    with pytest.raises(ValueError, match="papers"):
        drafts.save(c01, BY)
    assert not list(elsewhere.iterdir())


def test_no_paper_names_a_party_by_an_internal_id(tmp_path):
    """App check, 22 Dec: D1's notice to Bank of Baroda and the report to the Magistrate gave "From unknown:E06:r9"
    for Rs 23 interest (a statement row that names no other party) and "money of the holder of unknown:E06:r9, sent on
    from there"; Rs 1,500 from payer.0888@okicici (no statement) was called its holder's money sent on, though the
    working had just called it this holder's own."""
    ids = re.compile(r"unknown:|\bX-\d|\bT\d{6,}\b|sent on from there")
    store, _ = pipeline.run_folder(CASES / "D1_CLEAN", runs_dir=tmp_path)
    with store:
        papers = drafts.compose(worked(store))
        assert len(papers) == 6
        bad = [(p.title, m.group(0)) for p in papers for m in ids.finditer(text(p))]
        assert not bad, bad[:3]
        report = text(by_type(papers, PaperType.seizure_report_magistrate)[0])
        assert "No other party named" in report
