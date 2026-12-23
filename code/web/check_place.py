"""Which checks the officer website shows, and where: one place, so every page agrees with the Readings step.

The website has no separate list of checks. A check shows on the file it is about (Files and Readings) and, when it is
serious, on the Money trail too. What a check is about comes from its sources (Check.sources), as the engine set them.

Some checks are not problems but work still to do in the Approve step. While a victim's payment is only proposed
(SEED_PROPOSED: "confirm it as the victim's disputed payment"), the split cannot give it to the victim yet, so the
engine also raises VICTIM_PAYMENT_NOT_SEED and DISPUTED_VS_COMPUTED for every payment that follows from it. A clean
case (1_simple) has 24 such checks before Approve and none after "Confirm every payment". The Approve step already asks
for that confirmation, so these three are not shown while any payment waits for it. Once every proposed payment is
decided they show like any other check: then they are real findings (4_messy_files keeps two DISPUTED_VS_COMPUTED).

Nothing is removed from the engine: the checks, their severity and the "provisional" rule (any serious check) are
unchanged; serious checks are never hidden here.

    python -m web.check_place 1_simple      the checks of a case, shown and waiting
"""
from __future__ import annotations

from sakshya_trail.contracts import CheckCode, Severity

# the Approve step's work while a victim payment is only proposed (see the module text)
WAIT_FOR_CONFIRM = frozenset({CheckCode.SEED_PROPOSED, CheckCode.VICTIM_PAYMENT_NOT_SEED,
                              CheckCode.DISPUTED_VS_COMPUTED})


def waiting(v) -> frozenset:
    """The check codes not shown now: the Approve step's work while any victim payment waits to be confirmed."""
    return WAIT_FOR_CONFIRM if any(k.code == CheckCode.SEED_PROPOSED for k in v.checks) else frozenset()


def is_shown(k, hide: frozenset) -> bool:
    return k.severity == Severity.serious or k.code not in hide


def shown(v, checks=None) -> list:
    """The checks the website shows, out of `checks` (default: all of the case), in the engine's order."""
    hide = waiting(v)
    return [k for k in (v.checks if checks is None else checks) if is_shown(k, hide)]


def for_file(v, evidence_id: str) -> list:
    """The checks shown on one file's page: those whose sources name the file."""
    return shown(v, v.checks_for(evidence_id))


def _main(argv=None) -> None:
    import argparse
    from collections import Counter

    from web import server

    ap = argparse.ArgumentParser(description="The checks of a case: shown on the website, and waiting for Approve")
    ap.add_argument("case_id")
    a = ap.parse_args(argv)
    with server.Open(a.case_id) as o:
        v = o.v
        on = shown(v)
        print(f"{a.case_id}: {len(v.checks)} checks, {len(on)} shown")
        for code, n in sorted(Counter(k.code.value for k in on).items()):
            print(f"  shown    {n:3} {code}")
        for code, n in sorted(Counter(k.code.value for k in v.checks if k not in on).items()):
            print(f"  waiting  {n:3} {code}  (Approve: confirm the victim payments)")


if __name__ == "__main__":
    _main()
