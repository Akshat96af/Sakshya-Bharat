"""Self-checks for the split engine: python -m sakshya_trail.split (exit code 0 = every line PASS).

Runs the published examples (SOP Annexure V Illustrations 1 and 2, design 6.5.1 / B6) under each rule they
give figures for, and checks the shares, the holds, and that no serious check was raised.
"""

import sys

from sakshya_trail.contracts import Severity
from sakshya_trail.fmt import fmt_rs
from sakshya_trail.split.engine import run_with_checks
from sakshya_trail.split.examples import all_examples


def main() -> int:
    failed = 0
    for ex in all_examples():
        for rule, want in ex.shares.items():
            splits, shares, _, checks = run_with_checks(*ex.inputs(), rule)
            got = {s.victim_id: s.total_paise for s in shares}
            holds = {a.entity_id: (a.hold_paise, a.hold_kind.value) for a in splits}
            serious = [k.message for k in checks if k.severity == Severity.serious]
            problems = []
            if got != want:
                problems.append("shares " + ", ".join(f"{v} {fmt_rs(got.get(v, 0))} (want {fmt_rs(a)})"
                                                      for v, a in want.items() if got.get(v) != a))
            for eid, h in ex.holds[rule].items():
                if holds.get(eid) != h:
                    problems.append(f"hold at {eid} {holds.get(eid)} (want {h})")
            if serious:
                problems.append("serious checks: " + " | ".join(serious))
            label = "PASS" if not problems else "FAIL"
            failed += bool(problems)
            summary = ", ".join(f"{v} {fmt_rs(a)}" for v, a in got.items())
            print(f"{label}  {ex.title}, {rule.replace('_', '-')}: {summary}")
            for p in problems:
                print(f"      {p}")
            print(f"      figures from: {ex.source}")
    print("All split self-checks passed." if not failed else f"{failed} split self-check(s) FAILED.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
