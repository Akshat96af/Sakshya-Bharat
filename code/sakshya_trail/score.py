"""The scoreboard: every case with a truth file, run offline from its folder and compared with its truth.

    res = score.case(case_id, truth_path, db)       one case (db: its store after pipeline.run_folder)
    json_text, md_text = score.report(results)      counts with their denominators, per case and in total
    python -m sakshya_trail.score [--write]         every case in data/cases that has data/truth/<case_id>.json;
                                                    --write saves data/eval/results.json and results.md
    python -m sakshya_trail.score --reference       also the older datasets kept in data/extra_reference
    python -m sakshya_trail.score --case C01        one case, from data/cases or data/extra_reference

How a case is run: intake, sort, read, trail and split from the case folder, in a temporary runs folder. The scorer
then stands in for the officer in one way only, and says so: it confirms the victim payments the tool proposed
(SEED_PROPOSED), as the split needs confirmed victim payments. Nothing else is decided for the tool.

What is counted (PLAN section 8), each as right / out of:
file kinds; transfers found that are in the truth (precision) and truth transfers found (recall), by UTR, payer,
payee and amount (a transfer is a payment between two named accounts or UPI IDs: a row with no named other party,
such as interest, is counted with the statement rows and noted); statement rows' classes; parties' classes and
layers; victim payments proposed; holds and shares under each SOP rule, exact to Rs 1 (holds also by kind: exact or
up to); next-bank notices; the bank's own holds against the victim money (REPORT_HOLD_DIFFERS, where the case has an
expected checks file with report_holds); where to act first; problems planted in the case that a check catches,
and checks raised on decoys; values read from screenshots; and every source of a payment or a check that resolves
to a file of the case with the same sha256. A case built from an SOP Annexure V illustration counts as reproduced
when every hold and share under both rules is right.

Measured results only: no target is written in these files. Truth files are read here and nowhere else.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from sakshya_trail import act, pipeline
from sakshya_trail.common import now_ist
from sakshya_trail.contracts import Rule, TruthFile

CODE = Path(__file__).resolve().parents[1]
CASES, TRUTH, EVAL = CODE / "data" / "cases", CODE / "data" / "truth", CODE / "data" / "eval"
HELDOUT = CODE / "data" / "heldout"
REFERENCE = CODE / "data" / "extra_reference"   # older datasets kept for the tests and reference; the app lists none
RUPEE = 100                       # holds and shares count as right within Rs 1
STAND_IN = "scorer (confirms the proposed victim payments, as the officer would)"


@dataclass
class Measure:
    name: str
    right: int
    total: int
    misses: list[str] = field(default_factory=list)


@dataclass
class CaseResult:
    case_id: str
    seconds: float
    measures: list[Measure]
    notes: list[str] = field(default_factory=list)

    def get(self, name: str) -> Measure | None:
        return next((m for m in self.measures if m.name == name), None)


def _accounts(entities) -> dict[str, set[str]]:
    return {e.entity_id: {*e.accounts, *e.upi_ids} for e in entities}


def _entity_of(entities, account: str) -> str | None:
    return next((e.entity_id for e in entities if account in e.accounts or account in e.upi_ids), None)


def _norm(path: str | None) -> str:
    """A file's path inside its case folder, with forward slashes (as the truth names files)."""
    return (path or "").replace("\\", "/")


def _measure(name: str, pairs: list[tuple[bool, str]]) -> Measure:
    return Measure(name, sum(ok for ok, _ in pairs), len(pairs), [why for ok, why in pairs if not ok])


def _field_ok(truth, got) -> bool:
    if truth is None:
        return got in (None, "")
    if got is None:
        return False
    if isinstance(truth, str) and truth.startswith("acct:"):
        return str(got).endswith(truth[5:])
    if isinstance(truth, str):
        return str(got).lower() == truth.lower()
    return truth == got


def case(case_id: str, truth_path, db, seconds: float = 0.0) -> CaseResult:
    """Compare one case's store (after pipeline.run_folder and the scorer's confirmation of the proposed victim
    payments) with its truth file."""
    truth = TruthFile.model_validate_json(Path(truth_path).read_text(encoding="utf-8"))
    evidence = db.all("evidence")
    by_file = {_norm(e.file): e for e in evidence}
    entities = db.all("entities")
    accounts = _accounts(entities)
    transfers = db.all("transfers")
    checks = db.all("checks")
    out: list[Measure] = []

    # files
    pairs = []
    for fk in truth.file_kinds:
        ev = by_file.get(fk.file)
        got = ev.kind.value if ev is not None and ev.kind else None
        pairs.append((got == fk.kind.value, f"{fk.file}: {got or 'not in the case'}, truth {fk.kind.value}"))
    out.append(_measure("file kinds", pairs))

    # transfers (payments between accounts; cash-outs are exits, not transfers)
    def key(utr, frm, to, amount):
        return (utr or "").upper(), frm, to, amount

    truth_keys = [key(t.utr, t.from_, t.to, t.amount_paise) for t in truth.transfers]   # a list: a repeat counts
    found, used, unnamed = [], set(), 0
    for t in sorted(transfers, key=lambda x: x.transfer_id):
        if t.exit_type is not None or t.status.value != "ok":
            continue
        frm, to = accounts.get(t.from_entity, set()), accounts.get(t.to_entity, set())
        if not frm or not to:
            unnamed += 1                     # interest, a cash deposit: no named other party, not a payment between two
            continue
        match = next((i for i, k in enumerate(truth_keys) if i not in used and k[0] == (t.utr or "").upper()
                      and k[1] in frm and k[2] in to and k[3] == t.amount_paise), None)   # a truth transfer counts once
        if match is not None:
            used.add(match)
        found.append((match, t))
    out.append(Measure("transfers found that are in the truth (precision)", sum(m is not None for m, _ in found),
                       len(found), [f"{t.utr} {t.amount_paise / 100:,.2f} {t.from_entity} -> {t.to_entity}"
                                    for m, t in found if m is None]))
    out.append(_measure("truth transfers found (recall)",
                        [(i in used, f"UTR {k[0]} {k[1]} -> {k[2]} {k[3] / 100:,.2f}")
                         for i, k in sorted(enumerate(truth_keys), key=lambda x: x[1])]))

    # statement rows and parties
    obs: dict[tuple[str, int], list] = {}
    for o in db.all("observations"):
        if o.kind.value == "statement":
            obs.setdefault((_norm(o.source.file), o.source.row), []).append(o)
    pairs = []
    for rc in truth.row_classes:
        same = obs.get((rc.file, rc.row), [])
        places = sorted({(o.source.page or 0, o.source.sheet or "") for o in same})
        if len(places) > 1:          # a truth row names no page or sheet: never score it against one of them
            pairs.append((False, (f"{rc.file} row {rc.row}: printed on {len(places)} pages or sheets; "
                                  "the truth names no page")))
            continue
        o = same[-1] if same else None
        got = o.row_class.value if o is not None and o.row_class else None
        pairs.append((got == rc.class_.value, f"{rc.file} row {rc.row}: {got or 'not read'}, truth {rc.class_.value}"))
    out.append(_measure("statement rows: class", pairs))
    pairs = []
    for pc in truth.party_classes:
        eid = _entity_of(entities, pc.account_or_upi)
        e = next((x for x in entities if x.entity_id == eid), None)
        ok = e is not None and e.party_class.value == pc.class_.value and e.layer == pc.layer
        pairs.append((ok, f"{pc.account_or_upi}: " + (f"{e.party_class.value} layer {e.layer}" if e else "not found")
                      + f", truth {pc.class_.value} layer {pc.layer}"))
    out.append(_measure("parties: class and layer", pairs))

    # victim payments proposed (before the stand-in confirmed them)
    # (victim, UTR) pairs: a payment found for the wrong victim is a miss
    proposed = {(str((k.expected or {}).get("victim_id") or ""), str((k.observed or {}).get("utr") or "").upper())
                for k in checks if k.code.value == "SEED_PROPOSED"}
    proposed |= {(v.victim_id, (db.get("transfers", tid).utr or "").upper()) for v in db.all("victims")
                 for tid in v.seed_transfer_ids if db.get("transfers", tid) is not None}
    pairs = [((v.victim_id, u.upper()) in proposed, f"victim payment {u} not proposed for {v.victim_id}")
             for v in truth.victims for u in v.seed_utrs]
    out.append(_measure("victim payments proposed", pairs))

    # holds, shares, notices, order: per rule
    for rule in (Rule.sequence, Rule.pro_rata):
        split_truth = getattr(truth.splits, rule.value)
        splits = {a.entity_id: a for a in db.all("account_splits", group=rule.value)}
        pairs = []
        for h in split_truth.holds:
            a = splits.get(_entity_of(entities, h.account_or_upi) or "")
            ok = a is not None and abs(a.hold_paise - h.hold_paise) <= RUPEE and a.hold_kind.value == h.hold_kind.value
            pairs.append((ok, f"{h.account_or_upi}: " + (f"{a.hold_paise / 100:,.2f} {a.hold_kind.value}" if a else
                                                         "no split") + f", truth {h.hold_paise / 100:,.2f} "
                                                                       f"{h.hold_kind.value}"))
        out.append(_measure(f"holds, {rule.value.replace('_', '-')} rule (to Rs 1)", pairs))
        shares = {s.victim_id: s for s in db.all("victim_shares", group=rule.value)}
        pairs = [(s.victim_id in shares and abs(shares[s.victim_id].total_paise - s.total_paise) <= RUPEE,
                  f"{s.victim_id}: {shares[s.victim_id].total_paise / 100:,.2f}" if s.victim_id in shares else
                  f"{s.victim_id}: no share") for s in split_truth.shares]
        out.append(_measure(f"shares, {rule.value.replace('_', '-')} rule (to Rs 1)", pairs))
        notices = {n.entity_id: n for n in db.all("next_notices", group=rule.value)}
        pairs = []                   # the truth's ceilings do not depend on the rule: each rule is held to them
        for n in truth.next_notices:
            got = notices.get(_entity_of(entities, n.account_or_upi) or "")
            pairs.append((got is not None and abs(got.ceiling_paise - n.ceiling_paise) <= RUPEE,
                           f"{n.account_or_upi}: " + (f"{got.ceiling_paise / 100:,.2f}" if got else "no notice")
                           + f", truth {n.ceiling_paise / 100:,.2f}"))
        out.append(_measure(f"next-bank notices, {rule.value.replace('_', '-')} rule (up to, to Rs 1)", pairs))
        ranked = act.rank(list(splits.values()), list(notices.values()), transfers, entities)
        order = [next(iter(sorted(a for a in accounts.get(i.entity_id, set()) if a in truth.action_order)), i.entity_id)
                 for i in ranked]
        out.append(_measure(f"where to act first, {rule.value.replace('_', '-')} rule (whole order)",
                            [(order == truth.action_order, f"order {order}, truth {truth.action_order}")]))
    if truth.sop_illustration:
        parts = [m for m in out if m.name.startswith(("holds,", "shares,"))]
        ok = all(m.right == m.total for m in parts)
        out.append(Measure(f"SOP Annexure V {truth.sop_illustration.replace('annex5_', '').replace('ill', 'Ill. ')} "
                           "reproduced (both rules)", int(ok), 1, [] if ok else ["a hold or share differs"]))

    # the bank's own holds against the victim money (WP1): from <case>.expected_checks.json, when the case has one
    hold_truth = _expected_checks(truth_path).get("report_holds")
    if hold_truth:
        out.append(_bank_holds(hold_truth, checks))

    # planted problems
    codes_by_file: dict[str, set[str]] = {}
    for k in checks:
        for s in k.sources:
            ev = db.get("evidence", s.evidence_id)
            if ev is not None:
                codes_by_file.setdefault(_norm(ev.file), set()).add(k.code.value)
    real = [p for p in truth.planted if not p.is_decoy]
    decoys = [p for p in truth.planted if p.is_decoy]
    if real:
        out.append(_measure("planted problems caught", [(p.expect_check.value in codes_by_file.get(p.file, set()),
                                                         f"{p.id} {p.kind}: no {p.expect_check.value} on {p.file}")
                                                        for p in real]))
    if decoys:
        out.append(_measure("decoys left alone (no false alarm)",
                            [(p.expect_check.value not in codes_by_file.get(p.file, set()),
                              f"{p.id}: {p.expect_check.value} raised on {p.file}") for p in decoys]))

    # values read from screenshots (claims as read, before any officer decision)
    if truth.fields:
        read_from: dict[str, list] = {}
        for o in sorted(db.all("observations"), key=lambda x: x.obs_id):
            if o.kind.value == "claim":
                read_from.setdefault(_norm(o.source.file), []).append(o)
        pairs = []
        for f in truth.fields:
            found_here = read_from.get(f.file, [])                     # the payment with the truth's UTR, if read
            o = next((x for x in found_here if f.utr and (x.utr or "").upper() == f.utr.upper()),
                     found_here[0] if found_here else None)
            for name, want, have in (
                    ("UTR", f.utr, o.utr if o else None), ("amount", f.amount_paise, o.amount_paise if o else None),
                    ("payer", f.payer, (o.claim_payer_upi or o.claim_payer_acct) if o else None),
                    ("payee", f.payee, (o.counterparty_upi or o.counterparty_acct) if o else None),
                    ("time", f.ts.isoformat() if f.ts else None, o.ts.isoformat() if o and o.ts else None)):
                pairs.append((_field_ok(want, have), f"{f.file} {name}: {have!r}, truth {want!r}"))
        out.append(_measure("screenshot values read (UTR, amount, payer, payee, time)", pairs))

    # every source resolves
    shas = {e.evidence_id: e.sha256 for e in evidence}
    stored = {e.evidence_id: e.stored_path for e in evidence}
    now = {}
    for eid, path in stored.items():
        try:
            now[eid] = hashlib.sha256(Path(path).read_bytes()).hexdigest()
        except OSError:
            now[eid] = None
    pairs = []
    for owner, sources in [(t.transfer_id, t.sources) for t in transfers] + [(k.check_id, k.sources) for k in checks]:
        for s in sources:
            ok = shas.get(s.evidence_id) == s.sha256 == now.get(s.evidence_id)
            pairs.append((ok, f"{owner}: {s.file} does not resolve to the file in the case"))
    out.append(_measure("sources of payments and checks that resolve to the file (sha256)", pairs))
    notes = [(f"{unnamed} statement row(s) with no named other party (interest, cash at the counter) are not "
              "counted as transfers; their class is counted with the statement rows.")] if unnamed else []
    return CaseResult(case_id, round(seconds, 1), out, notes)


def _expected_checks(truth_path) -> dict:
    """The case's expected checks file (data/truth/<case_id>.expected_checks.json), or {} when it has none."""
    path = Path(truth_path).with_name(Path(truth_path).stem + ".expected_checks.json")
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _bank_holds(hold_truth: list[dict], checks) -> Measure:
    """Each account the truth says the bank holds money in: REPORT_HOLD_DIFFERS with the truth's situation and
    difference (to Rs 1), or no such check where the truth says the holds are equal; a check on an account the truth
    does not name is a false alarm and counts as a miss."""
    got = {str((k.observed or {}).get("account")): k for k in checks if k.code.value == "REPORT_HOLD_DIFFERS"}
    pairs = []
    for h in hold_truth:
        k = got.pop(h["account"], None)
        if h["situation"] == "equal":
            pairs.append((k is None, f"{h['account']}: REPORT_HOLD_DIFFERS raised, truth equal"))
            continue
        seen = (k.observed or {}) if k is not None else {}
        diff = seen.get("difference_paise")
        ok = (k is not None and seen.get("situation") == h["situation"] and diff is not None
              and abs(diff - h["difference_paise"]) <= RUPEE)
        pairs.append((ok, f"{h['account']}: " + (f"{seen.get('situation')} {diff}" if k is not None else "no check")
                      + f", truth {h['situation']} {h['difference_paise']}"))
    pairs += [(False, f"{acct}: REPORT_HOLD_DIFFERS raised on an account the truth does not name") for acct in got]
    return _measure("bank holds against the victim money (hold check)", pairs)


def run_case(case_dir: Path, truth_path: Path) -> CaseResult:
    """Run one case folder offline in a temporary runs folder, confirm the proposed victim payments, score it."""
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="score-") as runs:
        store, _ = pipeline.run_folder(case_dir, Path(runs))
        try:
            if pipeline.confirm_proposed_seeds(store, STAND_IN):
                pipeline.recompute(store)
            result = case(store.case_id, truth_path, store, seconds=time.perf_counter() - started)
        finally:
            store.close()
    return result


def _commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=CODE,
                              timeout=10).stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def report(results: list[CaseResult], heldout: list[CaseResult] = (), when: datetime | None = None,
           commit: str | None = None) -> tuple[str, str]:
    """(results.json text, results.md text): each case's measures, a total per measure, dev and held-out apart."""
    when = when or now_ist()
    commit = commit or _commit()
    data = {"run_at": when.isoformat(), "commit": commit, "stand_in": STAND_IN,
            "dev": [asdict(r) for r in results], "heldout": [asdict(r) for r in heldout]}
    intro = (f"Run {when:%d %b %Y %H:%M} IST on commit {commit}, offline, by `python -m sakshya_trail.score "
             "--write`. Each case is read from its folder; the only stand-in for the officer confirms the victim "
             "payments the tool proposed. Counts are right / out of; holds and shares count as right within Rs 1. "
             "Seconds are for files to split on this PC, with pictures already read once served from the OCR cache. "
             "Measured results only. Screenshot reading is also scored on its own sets of pictures in code/data/ocr "
             "(ocr_eval.py).")
    lines = ["# Scoreboard (measured)", "", intro, ""]
    lines += _table("Development cases (built and seen while the code was written: not blind)",
                    "Development cases (not blind)", results)
    if heldout:
        lines += _table("Held-out cases (blind)", "Held-out cases (blind)", heldout)
    else:
        lines += ["## Held-out cases (blind)", "",
                  ("Not run here: no held-out case is in `code/data/heldout/`. Held-out cases are kept apart and run "
                   "once; their counts are reported in their own table, never added to these."),
                  ""]
    notes = [(r.case_id, n) for r in [*results, *heldout] for n in r.notes]
    if notes:
        lines += ["## Notes", "", *[f"- {c}: {n}" for c, n in notes], ""]
    misses = [(r.case_id, m.name, w) for r in results for m in r.measures for w in m.misses]
    lines += ["## What was missed (development cases)", ""]
    lines += [f"- {c}, {n}: {w}" for c, n, w in misses[:60]] or ["- Nothing: every count above is complete."]
    if len(misses) > 60:
        lines.append(f"- and {len(misses) - 60} more (results.json lists them all)")
    lines.append("")
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n", "\n".join(lines)


ORDER = ("file kinds", "transfers found", "truth transfers", "statement rows", "parties", "victim payments",
         "holds, sequence", "shares, sequence", "next-bank notices, sequence", "where to act first, sequence",
         "holds, pro-rata", "shares, pro-rata", "next-bank notices, pro-rata", "where to act first, pro-rata",
         "SOP Annexure", "bank holds", "planted", "decoys", "screenshot values", "sources")


def _place(name: str) -> int:
    return next((i for i, start in enumerate(ORDER) if name.startswith(start)), len(ORDER))


def _table(title: str, label: str, results: list[CaseResult]) -> list[str]:
    names = sorted({m.name for r in results for m in r.measures}, key=lambda n: (_place(n), n))
    head = f"| {label} | " + " | ".join(r.case_id for r in results) + " | All |"
    rows = [f"## {title}", "", head, "|" + "---|" * (len(results) + 2)]
    for n in names:
        cells, right, total = [], 0, 0
        for r in results:
            m = r.get(n)
            cells.append(f"{m.right}/{m.total}" if m and m.total else "")
            if m:
                right, total = right + m.right, total + m.total
        rows.append(f"| {n} | " + " | ".join(cells) + f" | {right}/{total} |")
    rows.append("| seconds to run the case (files to split) | " + " | ".join(f"{r.seconds:.1f}" for r in results)
                + f" | {sum(r.seconds for r in results):.1f} |")
    return [*rows, ""]


def cases_with_truth(cases_dir: Path = CASES, truth_dir: Path = TRUTH) -> list[tuple[Path, Path]]:
    return [(d, truth_dir / f"{d.name}.json") for d in sorted(cases_dir.iterdir())
            if d.is_dir() and (d / "case_meta.json").is_file() and (truth_dir / f"{d.name}.json").is_file()]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Score every case that has a truth file (offline).")
    ap.add_argument("--write", action="store_true", help="save data/eval/results.json and results.md")
    ap.add_argument("--case", action="append", help="only these case ids")
    ap.add_argument("--reference", action="store_true", help="also the datasets in data/extra_reference")
    args = ap.parse_args(argv)
    results = []
    pairs = cases_with_truth()
    if args.reference or args.case:
        pairs += cases_with_truth(REFERENCE / "cases", REFERENCE / "truth")
    for case_dir, truth_path in pairs:
        if args.case and case_dir.name not in args.case:
            continue
        r = run_case(case_dir, truth_path)
        results.append(r)
        done = ", ".join(f"{m.name} {m.right}/{m.total}" for m in r.measures if m.right != m.total)
        print(f"{r.case_id}: {r.seconds:.1f} s; " + (f"missed: {done}" if done else "every count complete"))
    json_text, md_text = report(results)
    if args.write:
        EVAL.mkdir(parents=True, exist_ok=True)
        (EVAL / "results.json").write_text(json_text, encoding="utf-8", newline="\n")
        (EVAL / "results.md").write_text(md_text, encoding="utf-8", newline="\n")
        print(f"wrote {EVAL / 'results.md'}")
    else:
        sys.stdout.write(md_text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
