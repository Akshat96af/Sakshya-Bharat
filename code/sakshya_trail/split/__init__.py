"""Split engine: whose money is left where, under the SOP's sequence and pro-rata rules (design v3 6.5, D-14).

    from sakshya_trail import split
    account_splits, victim_shares, next_notices = split.run(transfers, victims, entities, statements, "pro_rata")
    account_splits, victim_shares, next_notices, checks = split.run_with_checks(...)

Run `python -m sakshya_trail.split` for the self-checks (SOP Annexure V Illustrations 1 and 2, design 6.5.1).
Pure Python: never imports the screens.
"""

from sakshya_trail.split import engine
from sakshya_trail.split.engine import VictimOrder, run, run_with_checks

__all__ = ["VictimOrder", "engine", "run", "run_with_checks"]
