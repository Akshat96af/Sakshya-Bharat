"""Pipeline: a case folder from files to split, offline, every step in the process log.

    store, res = pipeline.run_folder(case_dir, runs_dir=None)   intake -> sort -> read -> trail -> split
    new, reused = pipeline.read_new(store, paths)               only files not yet in the case (then recompute)
    n = pipeline.confirm_proposed_seeds(store, decided_by=...)  the officer confirms the proposed victim payments
    res = pipeline.recompute(store)                             trail and split again (after any decision)
    pipeline.reread(store, only)                                read again (a kind set, a statement typed): only those
                                                                files when given, every file otherwise

The case folder holds case_meta.json, statements/, trail_report/ and any other files (CONTRACTS "Case folder").
Results live in the case's SQLite store (code/data/runs/<case_id>.sqlite) and are returned as a Result. Both SOP
rules are computed every time. Nothing here opens the network or a truth file.
"""

from dataclasses import dataclass, field
from pathlib import Path
from time import perf_counter

from sakshya_trail import (
    approve,
    archives,
    behaviour,
    claims,
    crosscase,
    holdcheck,
    intake,
    log,
    progress,
    read,
    review,
    sort,
    split,
    trail,
)
from sakshya_trail.common import now_ist
from sakshya_trail.contracts import (
    AccountSplit,
    Actor,
    CaseMeta,
    Check,
    CheckCode,
    Decision,
    DecisionAction,
    DecisionTargetType,
    Entity,
    NextNotice,
    Rule,
    Severity,
    Transfer,
    Victim,
    VictimShare,
)
from sakshya_trail.fmt import fmt_rs
from sakshya_trail.store import Store

SKIP_NAMES = ("case_meta.json",)


@dataclass
class Result:
    case_id: str
    revision: int
    victims: list[Victim] = field(default_factory=list)
    entities: list[Entity] = field(default_factory=list)
    transfers: list[Transfer] = field(default_factory=list)
    splits: dict[str, list[AccountSplit]] = field(default_factory=dict)
    shares: dict[str, list[VictimShare]] = field(default_factory=dict)
    notices: dict[str, list[NextNotice]] = field(default_factory=dict)
    checks: list[Check] = field(default_factory=list)
    behaviour: list = field(default_factory=list)    # behaviour.AccountBehaviour: facts, never money

    @property
    def provisional(self) -> bool:
        """While any serious check is open, split results and papers are provisional (CONTRACTS)."""
        return any(k.severity == Severity.serious for k in self.checks)


def case_files(case_dir: Path) -> list[Path]:
    """Every file of the case folder except case_meta.json, hidden files, Office lock files and the other files a
    computer makes by itself (Thumbs.db, desktop.ini, __MACOSX/: archives.is_junk), in path order."""
    case_dir = Path(case_dir)
    return sorted(p for p in case_dir.rglob("*")
                  if p.is_file() and p.name not in SKIP_NAMES and not p.name.startswith((".", "~$"))
                  and not archives.is_junk(p.relative_to(case_dir).as_posix()))


def run_folder(case_dir, runs_dir=None) -> tuple[Store, Result]:
    case_dir = Path(case_dir)
    meta = CaseMeta.model_validate_json((case_dir / "case_meta.json").read_text(encoding="utf-8"))
    store = Store(meta.case_id, runs_dir)
    try:
        store.put("case_meta", meta.case_id, meta)
        evidence = intake.add(meta.case_id, case_files(case_dir), store)
        sort.classify([e for e in evidence if not intake.is_container(e)], store)   # a ZIP or email: told at intake
        read.run(meta.case_id, store)
        return store, recompute(store)
    except BaseException:
        store.close()                                     # the caller never gets this store: close it here
        raise


def read_new(store: Store, paths) -> tuple[int, int]:
    """Add and read only the files not yet in the case under that name with those bytes (U2-09). A file already
    read is reused, not flagged again; the same bytes under another name are still recorded as a duplicate (intake).
    Returns (new, reused); call recompute afterwards."""
    have = {(e.file, e.sha256) for e in store.all("evidence")}
    fresh, reused = [], 0
    for p in map(Path, paths):
        try:
            known = (intake.case_relative(p), intake.sha256_of(p)) in have
        except OSError:
            known = False                                 # intake reports a file it cannot open
        if known:
            reused += 1
        else:
            fresh.append(p)
    if fresh:
        added = intake.add(store.case_id, fresh, store)
        sort.classify([e for e in added if e.kind is None], store)
        read.run(store.case_id, store)
    return len(fresh), reused


def reread(store: Store, only: set[str] | None = None) -> None:
    """Read files of the case again: after the officer set a file's kind or typed a statement, only that file
    (only: evidence ids; every other file keeps its reading), else every file. The OCR cache keeps pictures from
    being read twice. Call recompute afterwards."""
    read.run(store.case_id, store, only)


def recompute(store: Store) -> Result:
    """Trail and split again from the stored readings and the officer's decisions. Every case copy is hashed
    again first: a copy changed since it was read makes the results provisional (HASH_CHANGED)."""
    progress.begin(progress.TAIL, "trail")                # the loading bar only (no-op without a plan)
    intake.verify_copies(store)
    rows, outdated = review.rows_as_decided(store)        # the officer's corrections; the readings stay as read
    review.outdated_checks(store, outdated)
    statements = review.statements_in_use(store)          # a removed file's statement no longer counts either
    entities, transfers, _ = trail.run(rows, store, stored={o.obs_id: o for o in store.all("observations")},
                                       statements=statements)
    claims.run(store, transfers)                          # screenshots' claims against the payments (checks only)
    victims = store.all("victims")
    started = perf_counter()
    revision = store.revision()
    res = Result(case_id=store.case_id, revision=revision, victims=victims, entities=entities, transfers=transfers)
    split_checks: list[Check] = []
    lines = []
    for rule in (Rule.sequence, Rule.pro_rata):
        splits, shares, notices, checks = split.run_with_checks(transfers, victims, entities, statements, rule,
                                                                revision=revision, case_id=store.case_id)
        store.replace("account_splits", [(f"{rule.value}:{a.entity_id}", a) for a in splits], group=rule.value)
        store.replace("victim_shares", [(f"{rule.value}:{s.victim_id}", s) for s in shares], group=rule.value)
        store.replace("next_notices", [(f"{rule.value}:{n.entity_id}", n) for n in notices], group=rule.value)
        res.splits[rule.value], res.shares[rule.value], res.notices[rule.value] = splits, shares, notices
        split_checks += checks
        exact = sum(a.hold_paise for a in splits if a.hold_kind.value == "exact")
        ceiling = sum(a.hold_paise for a in splits if a.hold_kind.value == "ceiling")
        lines.append(f"{rule.value.replace('_', '-')}: hold {fmt_rs(exact)} exactly"
                     + (f" and up to {fmt_rs(ceiling)} where no statement is in yet" if ceiling else "")
                     + "; shares " + ", ".join(f"{s.victim_id} {fmt_rs(s.total_paise)}" for s in shares))
    store.replace("checks", [(k.check_id, k) for k in split_checks], group="split")
    bank_holds = holdcheck.run(store, rows, entities, res.splits[approve.HOLD_BASIS.value])  # checks only (WP1)
    links = crosscase.run(store)                          # this case into the shared index; links to other cases
    approve.record_candidates(store)                      # holds as the officer left them (stale when changed)
    res.checks = store.all("checks")
    seeds = sum(len(v.seed_transfer_ids) for v in victims)
    serious = sum(k.severity == Severity.serious for k in res.checks)
    text = (f"Split the money under both SOP rules ({seeds} confirmed victim payment(s)). " + ". ".join(lines) + ". "
            + (f"{serious} serious check(s) open: results are provisional." if serious
               else "No serious check is open.")
            + (" " + holdcheck.summary(bank_holds) if bank_holds else "") + crosscase_words(links))
    res.behaviour = behaviour.run(transfers, entities, victims, statements, store.all("observations"))  # never money
    if res.behaviour:                                     # account behaviour: facts by fixed rules, after the split
        text += (f" Account behaviour by fixed rules for {len(res.behaviour)} account(s) that received victim money ("
                 + ", ".join(f"{b.account}: {b.pattern_words.lower()}" for b in res.behaviour)
                 + "); facts only, the officer decides.")
    log.record(store.case_id, revision, "split", "split_both_rules", text,
               counts=(len(transfers), len(transfers), 0, 0), duration_ms=int((perf_counter() - started) * 1000),
               warnings=[k.message for k in split_checks if k.severity == Severity.serious], runs_dir=store.runs_dir)
    progress.end()
    return res


def crosscase_words(links: list[Check]) -> str:
    """The process log's words for the cross-case links ("" when there are none)."""
    found = [k for k in links if k.code == CheckCode.ACCOUNT_IN_OTHER_CASE]
    full = sum(k.observed.get("match") == "full" for k in found)
    same = sum(k.observed.get("match") == "same_complaints" for k in found)
    masked = sum(k.observed.get("match") == "masked" for k in found)
    parts = ([f"{full} account(s), UPI ID(s) or UTR(s) also in another case"] if full else []) + (
        [f"{same} other case(s) with the same complaints"] if same else []) + (
        [f"{masked} possible masked-number match(es)"] if masked else [])
    return f" Other cases: {'; '.join(parts)}." if parts else ""


def confirm_proposed_seeds(store: Store, decided_by: str) -> int:
    """Record the officer's confirmation of every proposed victim payment (SEED_PROPOSED) not yet decided.
    Returns how many were confirmed; the revision goes up by one when any was."""
    latest = store.latest_decisions()
    revision = store.revision()
    seq = len(store.decisions())
    confirmed = []
    names = {x.victim_id: x.name_label for x in store.all("victims")}
    for k in store.all("checks"):
        if k.code != CheckCode.SEED_PROPOSED or not k.transfer_ids:
            continue
        tid = k.transfer_ids[0]
        t = store.get("transfers", tid)
        if (DecisionTargetType.seed.value, tid) in latest or t is None:
            continue
        seq += 1
        value = {"victim_id": k.expected["victim_id"], "ack": k.expected.get("ack"), "utr": t.utr,
                 "amount_paise": t.amount_paise, "from_entity": t.from_entity, "to_entity": t.to_entity}
        decision = Decision(decision_id=f"D{seq:03d}", case_id=store.case_id, revision=revision,
                            target_type=DecisionTargetType.seed, target_id=tid, action=DecisionAction.confirm_seed,
                            old_value_json=None, new_value_json=value,
                            note="confirmed as proposed: the complainant's payment named in the trail report",
                            decided_at=now_ist(), decided_by=decided_by)
        store.add_decision(decision)
        latest[(DecisionTargetType.seed.value, tid)] = decision
        confirmed.append(f"UTR {t.utr or 'none'} ({fmt_rs(t.amount_paise)}) as "      # no internal id (bug 11)
                         f"{names.get(k.expected['victim_id'], 'the victim')}'s")
    if confirmed:
        store.bump()
        log.record(store.case_id, store.revision(), "decision", "confirm_seed",
                   f"{decided_by} confirmed {len(confirmed)} victim payment(s): {', '.join(confirmed)}.",
                   counts=(len(confirmed), len(confirmed), 0, 0), actor=Actor.officer, runs_dir=store.runs_dir)
    return len(confirmed)


def main(argv=None) -> int:
    """python -m sakshya_trail.pipeline data/extra_reference/cases/C01 [--confirm-seeds] [--runs DIR]

    Runs a case folder from files to split, offline, and prints what the officer would see first. The run's
    store and process log go to a fresh temporary folder unless --runs is given."""
    import argparse
    import tempfile

    ap = argparse.ArgumentParser(prog="python -m sakshya_trail.pipeline", description=main.__doc__.splitlines()[0])
    ap.add_argument("case_dir")
    ap.add_argument("--confirm-seeds", action="store_true", help="confirm every proposed victim payment (test runs)")
    ap.add_argument("--runs", help="folder for the store and process log (default: a new temporary folder)")
    args = ap.parse_args(argv)
    runs = Path(args.runs) if args.runs else Path(tempfile.mkdtemp(prefix="sakshya_run_"))
    store, res = run_folder(args.case_dir, runs_dir=runs)
    with store:
        if args.confirm_seeds and confirm_proposed_seeds(store, decided_by="command line (--confirm-seeds)"):
            res = recompute(store)
        print(f"Case {res.case_id}, revision {res.revision}: {len(res.transfers)} payments, "
              f"{len(res.entities)} accounts, {len(res.victims)} victims"
              + ("  [PROVISIONAL: serious checks open]" if res.provisional else ""))
        for v in res.victims:
            print(f"  {v.victim_id} {v.name_label}: loss {fmt_rs(v.loss_net_paise)}, confirmed payments "
                  f"{', '.join(v.seed_transfer_ids) or 'none yet'}")
        for rule in ("sequence", "pro_rata"):
            holds = [a for a in res.splits[rule] if a.hold_paise]
            print(f"{rule.replace('_', '-')}:")
            for a in holds:
                print(f"  hold {fmt_rs(a.hold_paise)} at {a.entity_id} ({a.hold_kind.value})")
            print("  shares: " + ", ".join(f"{s.victim_id} {fmt_rs(s.total_paise)}" for s in res.shares[rule]))
            for n in res.notices[rule]:
                print(f"  next-bank notice: {n.entity_id} ({n.bank or 'bank not known'}), "
                      f"up to {fmt_rs(n.ceiling_paise)}")
        if res.checks:
            print("checks:")
        for k in res.checks:                               # split checks are made once per rule: say which
            rule = next((r for r in ("sequence", "pro_rata") if k.check_id.startswith(f"split-{r}-")), None)
            label = f" ({rule.replace('_', '-')})" if rule else ""
            print(f"  [{k.severity.value}] {k.code.value}{label}: {k.message}")
        print(f"Store and process log: {runs}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
