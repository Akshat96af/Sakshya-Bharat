"""drafts: the papers after app check 2 (22 Dec, research 2026-12-22_app-check2-d1-d3.md, bugs 8, 9 and 12).

The PROVISIONAL banner counts the open matters the app lists (2 serious checks, not "1 matter"); the evidence
register lists every file received, a copy with the same bytes included, and says which files could not be read;
no doubled stops in the reasons or the save entry; the payments into an account are in time order.

Run: pytest -q tests/test_drafts_check2.py
"""

import html
import re
from datetime import datetime
from pathlib import Path

import pytest
from test_drafts import BY, CASES, by_type, worked

from sakshya_trail import drafts, log, pipeline, review
from sakshya_trail.contracts import CheckCode, PaperType

D3 = Path(__file__).resolve().parents[1] / "data" / "cases" / "4_messy_files"
COPY = "complaints/31511260000501.pdf"            # the same bytes as E01, complaints/31511260000501 (1).pdf


def confirm_readings(store):
    for i in review.status(store).items:
        if i.is_open:
            review.decide_claim(store, i.target_id, "confirm", BY)
    return store


@pytest.fixture(scope="module")
def d3(tmp_path_factory):
    """4_messy_files worked through once (sequence rule, every hold approved, readings left open)."""
    store, _ = pipeline.run_folder(D3, runs_dir=tmp_path_factory.mktemp("d3"))
    with store:
        yield worked(store)


@pytest.fixture(scope="module")
def d1(tmp_path_factory):
    store, _ = pipeline.run_folder(CASES / "D1_CLEAN", runs_dir=tmp_path_factory.mktemp("d1"))
    with store:
        yield worked(store)


def words(fragment: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def banner(p) -> str:
    found = re.search(r'<div class="provisional">(.*?)</div>', p.html)
    return words(found.group(1)) if found else ""


def register_rows(p) -> list[list[str]]:
    """Each row of the evidence register, as its cells in words."""
    return [[words(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", body.split("</tr>")[0])]
            for body in p.html.split("<tbody class=file>")[1:]]


def row_of(rows, file: str) -> list[str]:
    found = [r for r in rows if r[2] == file]
    assert len(found) == 1, (file, found)
    return found[0]


# ---------------------------------------------------------------- bug 8: the banner's count

def test_the_banner_counts_the_serious_checks_the_app_lists(d3):
    """The paper said "2 matters in the case are still open" (once readings were checked, "1 matter") while the app
    said "2 serious checks are open": the banner counted reasons, not checks."""
    serious = [k for k in d3.all("checks") if k.severity.value == "serious"]
    assert len(serious) == 2
    left = review.status(d3).open
    assert left
    for p in drafts.compose(d3):
        said = banner(p)
        assert said.startswith("PROVISIONAL"), said
        assert "2 serious checks are open" in said and f"{left} readings are not yet checked" in said, said
        assert "matter" not in said
        assert "Rs" not in said and "line 21" not in said and "M1_bob" not in said     # counts only, no details


def test_the_banner_counts_one_check_once(d3, monkeypatch):
    """The same serious check stored twice (one per rule's group) is one matter, in the banner and the reasons."""
    serious = next(k for k in d3.all("checks") if k.severity.value == "serious")
    real = d3.all

    def doubled(kind, *a, **kw):
        out = real(kind, *a, **kw)
        return out + [serious] if kind == "checks" and not a and not kw else out
    monkeypatch.setattr(d3, "all", doubled)
    assert drafts.provisional_reasons(d3)[0].startswith("2 serious checks are open")
    assert "2 serious checks are open" in banner(drafts.compose(d3)[-1])


# ---------------------------------------------------------------- bug 12: stops

def test_the_reasons_and_the_save_entry_have_no_doubled_stops(tmp_path):
    """").;" between the serious checks, and ".." at the end of the save entry when the last reason is a check."""
    store, _ = pipeline.run_folder(D3, runs_dir=tmp_path)
    with store:
        confirm_readings(worked(store))
        reasons = drafts.provisional_reasons(store)
        assert reasons and reasons[-1].startswith("2 serious checks are open"), reasons
        assert not any(".;" in r or r.endswith(".") for r in reasons), reasons
        drafts.save(store, BY)
        entry = log.read(store.case_id, store.runs_dir)[-1]
        assert entry.action == "draft_papers" and "They are provisional" in entry.plain_en
        assert ".." not in entry.plain_en and ".;" not in entry.plain_en and entry.plain_en.endswith(")."), \
            entry.plain_en[-120:]


# ---------------------------------------------------------------- bug 9: the evidence register

def test_the_register_lists_a_file_received_twice(d3):
    """complaints/31511260000501.pdf (the same bytes as E01) was received but not listed, under a heading that says
    the files below were received in this case."""
    assert any(k.code == CheckCode.DUPLICATE_FILE for k in d3.all("checks"))
    register = by_type(drafts.compose(d3), PaperType.s63_part_a)[0]
    rows = register_rows(register)
    first = next(e for e in d3.all("evidence") if e.evidence_id == "E01")
    copy = row_of(rows, COPY)
    assert copy[1] == "" and "Same bytes as E01" in copy[-1] and "not used twice" in copy[-1], copy
    assert "In use" not in copy
    assert rows[rows.index(copy) - 1][2] == first.file                         # listed under the file kept
    hashes = re.findall(r'<span class="hash">([0-9a-f]{64})</span>', register.html)
    assert hashes.count(first.sha256) == 2                                      # each copy with its hash
    assert len(rows) == len(d3.all("evidence")) + 1
    assert [r[0] for r in rows] == [str(n) for n in range(1, len(rows) + 1)]
    assert "received twice" in words(register.html)


def test_the_register_lists_a_file_once_when_the_same_folder_is_read_again(tmp_path):
    store, _ = pipeline.run_folder(CASES / "C01", runs_dir=tmp_path)
    with store:
        pipeline.run_folder(CASES / "C01", runs_dir=tmp_path)
        rows = register_rows(by_type(drafts.compose(store), PaperType.s63_part_a)[0])
        assert len(rows) == len(store.all("evidence"))


def test_the_register_says_which_files_could_not_be_read(d3):
    """The locked M2 statement, the empty CSV and the damaged XLSX were Kind "Other", Status "In use"."""
    rows = register_rows(by_type(drafts.compose(d3), PaperType.s63_part_a)[0])
    assert row_of(rows, "statements/M2_canara_locked.pdf")[-1] == "Locked (password), not read"
    assert row_of(rows, "statements/M3_yes_part2.csv")[-1] == "Empty, not read"
    assert row_of(rows, "statements/M4_icici_resent.xlsx")[-1] == "Damaged, could not be opened"
    for name in ("statements/M2_canara_locked.pdf", "statements/M3_yes_part2.csv",
                 "statements/M4_icici_resent.xlsx"):
        assert row_of(rows, name)[3] == "Not known", row_of(rows, name)
    assert row_of(rows, "statements/M1_bob.pdf")[-1] == "In use"


# ---------------------------------------------------------------- bug 12: payments in time order

def payment_times(p) -> dict[str, list[datetime]]:
    """Account (or "" when the table has one) -> the times of the payments into it, in the order printed."""
    table = p.html.split("Payments into the account")[1].split("</table>")[0]
    many = "<th>Account</th>" in table
    out: dict[str, list[datetime]] = {}
    for row in re.findall(r"<tr>(.*?)</tr>", table.split("<tbody>")[1]):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row)
        found = re.search(r'<span class="nowrap">([^<]+)</span> (\d\d:\d\d)', row)
        out.setdefault(words(cells[0]) if many else "", []).append(
            datetime.strptime(f"{found.group(1)} {found.group(2)}", "%d %b %Y %H:%M"))
    return out


@pytest.mark.parametrize("case", ["d1", "d3"])
def test_the_payments_into_an_account_are_in_time_order(case, request):
    """The Canara notice listed Rs 35,000 on 9 Dec before Rs 1,500 on 8 Dec."""
    papers = [p for p in drafts.compose(request.getfixturevalue(case))
              if p.paper_type in (PaperType.s106_notice, PaperType.next_bank_notice,
                                  PaperType.seizure_report_magistrate)]
    assert papers
    several = 0
    for p in papers:
        for account, when in payment_times(p).items():
            assert when == sorted(when), (p.title, account, when)
            several += len(when) > 1
    assert several
