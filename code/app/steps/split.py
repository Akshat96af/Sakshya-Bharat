"""Step 6, Recommendation (was Split): how the money held could be shared among the victims under both SOP rules
(Annexure V), side by side, with the working in words. The IO cannot decide the sharing: the court does (BNSS s.497,
s.503, s.107), or the SP/DCP approves an interim custody under s.106(3) (MHA SOP). So the officer only recommends a
rule; holds and papers do not depend on it (uv, 22 Dec, from the IO's feedback)."""

from __future__ import annotations

from app.look import esc, rs, tip, when, word
from sakshya_trail import approve

RULES = {
    "sequence": ("Sequence rule", ("SOP Annexure V, Illustration 1. Money that leaves an account is taken from the "
                                  "most recent victim credit first, so a victim whose money moved on gets nothing "
                                  "from later credits. The holder's own money goes out last.")),
    "pro_rata": ("Pro-rata rule", ("SOP Annexure V, Illustration 2. Money that leaves an account is shared among the "
                                  "victims whose money is in it at that moment, in proportion to their amounts. The "
                                  "holder's own money goes out last.")),
}
# The engine's state "withdrawn" is shown as Excluded: in this app "withdrawal" means cash taken out (feedback B5).
PAY_WORD = {"proposed": "Proposed", "confirmed": "Confirmed", "withdrawn": "Excluded", "changed": "Changed"}


def _victim(v, victim_id: str) -> str:
    x = next((x for x in v.victims if x.victim_id == victim_id), None)
    return x.name_label if x else victim_id


PAPER = {"hold_notice": "hold notice (s.106(1))", "next_bank_notice": "notice to the next bank",
         "s106_3_report": "report to the Magistrate"}


def where_first(v) -> str:
    """Where to act first (the Report shows it): largest amount, then the account the money reached last. The same
    under both rules, as the hold amounts are."""
    items = v.actions.get(approve.HOLD_BASIS.value, [])
    if not items:
        return '<p class="say">No account has victims\' money to hold.</p>'
    rows = "".join(
        f"<tr><td class='num'>{i.rank}</td><td>{tip(v.entity_name(i.entity_id), i.entity_id)}</td>"
        f"<td class='num'>{esc(rs(i.amount_paise))}</td>"
        f"<td>{word('Exact') if i.kind.value == 'exact' else word('Up to')}</td>"
        f"<td class='small'>{esc(when(i.last_arrival_ts))}</td><td>{esc(PAPER[i.paper_needed.value])}</td></tr>"
        for i in items)
    return ('<div class="tblwrap"><table class="tbl"><tr><th class="num">#</th><th>Account</th>'
            '<th class="num">Amount</th><th></th><th>Money last arrived</th><th>Paper</th></tr>' + rows
            + "</table></div>")
