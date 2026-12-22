"""Step 4, Split: the victims' payments are confirmed first (U2-20); then both SOP rules side by side, where to
act first, and the working in words. The officer picks the rule used for holds and papers."""

from __future__ import annotations

import streamlit as st

from app import case as cs
from app import frame
from app.look import esc, mono, prose, rs, tip, when, word
from sakshya_trail import approve
from sakshya_trail.common import plural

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
PAPER = {"hold_notice": "hold notice (s.106(1))", "next_bank_notice": "notice to the next bank",
         "s106_3_report": "report to the Magistrate"}


def payments_table(v, payments) -> str:
    rows = []
    for p in payments:
        hover = f"{p.from_entity} to {p.to_entity}"
        rows.append(f"<tr><td>{esc(_victim(v, p.victim_id))}</td><td>{mono(p.ack or '')}</td>"
                    f"<td>{mono(p.utr or '')}</td><td class='num'>{esc(rs(p.amount_paise))}</td>"
                    f"<td>{tip(v.entity_name(p.from_entity) + ' to ' + v.entity_name(p.to_entity), hover)}</td>"
                    f"<td class='small'>{esc(when(p.ts))}</td>"
                    f"<td>{word(PAY_WORD[p.state])}</td></tr>")
    return ('<div class="tblwrap"><table class="tbl"><tr><th>Victim</th><th>NCRP acknowledgement</th><th>UTR</th>'
            '<th class="num">Amount</th><th>From and to</th><th>When</th><th></th></tr>' + "".join(rows)
            + "</table></div>")


def _victim(v, victim_id: str) -> str:
    x = next((x for x in v.victims if x.victim_id == victim_id), None)
    return x.name_label if x else victim_id


def show(ctx: frame.Ctx, state, states) -> None:
    v = ctx.v
    frame.step_head("Split", "The victims' money left in each account, divided among them under both SOP rules "
                             "(Annexure V). Choose the rule for the holds and papers.")
    frame.flash()
    if frame.waiting(state, states):
        frame.foot(states, "split")
        return
    unconfirmed = [p for p in v.payments if p.state in ("proposed", "changed")]
    if unconfirmed:
        st.html(frame.sec_head("First, confirm the victims' payments", "The app finds each victim's payment from "
                               "the UTR in the victim's complaint, in the trail report.")
                + '<p class="say">Confirm the victims\' payments first; the split counts only confirmed ones.</p>'
                + payments_table(v, unconfirmed))
        with st.container(horizontal=True, gap="small"):
            for p in unconfirmed:
                if p.sources:
                    with st.popover(f"Source: {_victim(v, p.victim_id)}, {rs(p.amount_paise)}", type="tertiary"):
                        frame.source_buttons(p.sources, f"seed-src-{p.transfer_id}")
        if st.button("Confirm and split", type="primary", key="confirm-split", disabled=not ctx.can_decide):
            def go():
                for p in unconfirmed:
                    approve.confirm_payment(ctx.store, p.transfer_id, p.victim_id, ctx.by, ack=p.ack)
            ctx.do(go, f"{plural(len(unconfirmed), 'victim payment')} confirmed; the split is worked out again.")
        frame.need_name(ctx)
        st.html('<p class="small">A payment that is not a victim\'s can be excluded in step 5, Approve.</p>')
        frame.foot(states, "split")
        return
    if not any(p.state == "confirmed" for p in v.payments):
        st.html('<p class="lead">' + ("Every victim payment is excluded, so no money is traced to a victim. "
                                      "Confirm one again in step 5, Approve." if v.payments else
                                      "No payment from a victim was found in the trail, so no money is traced to a "
                                      "victim yet. The victims' payments come from the complaints' UTRs in the "
                                      "trail report.") + "</p>")
    with st.container(key="rules"):                     # side by side, or one under the other when narrow (A1)
        cols = st.columns(2, gap="large")
        for col, rule in zip(cols, ("sequence", "pro_rata"), strict=True):
            with col:
                _rule(ctx, rule)
    if v.rule is None:
        frame.need_name(ctx)                             # beside the rule buttons it disables (B4)
    _where_first(ctx)
    _working(ctx)
    frame.foot(states, "split", ready=v.rule is not None)


def _rule(ctx, rule: str) -> None:
    v = ctx.v
    name, help_ = RULES[rule]
    in_use = v.rule is not None and v.rule.value == rule
    splits = [a for a in v.splits.get(rule, []) if a.hold_paise or a.composition]
    exact = sum(a.hold_paise for a in splits if a.hold_kind.value == "exact")
    ceiling = sum(a.hold_paise for a in splits if a.hold_kind.value == "ceiling")
    st.html(frame.sec_head(name, help_, word("In use") if in_use else "")
            + f'<div class="fig">{esc(rs(exact))}</div><div class="fig-l">to hold exactly'
            + (f", and up to {esc(rs(ceiling))} where no statement is in yet" if ceiling else "") + "</div>")
    rows = []
    for a in sorted(splits, key=lambda x: -x.hold_paise):
        if not a.hold_paise:
            continue
        victims = [c for c in a.composition if c.source not in ("genuine", "other")]
        own = [c for c in a.composition if c.source in ("genuine", "other")]
        parts = [f"{esc(_victim(v, c.source))} {esc(rs(c.amount_paise))}" for c in victims]
        parts += [f"<span class='quiet'>{'not the victims’' if c.source == 'genuine' else 'other senders'} "
                  f"{esc(rs(c.amount_paise))}</span>" for c in own]
        kind = word("Exact") if a.hold_kind.value == "exact" else word("Up to")
        rows.append(f"<tr><td>{tip(v.entity_name(a.entity_id), a.entity_id)}</td>"
                    f"<td class='num'>{esc(rs(a.hold_paise))}</td><td>{kind}</td><td>{', '.join(parts)}</td></tr>")
        if a.assumed_via:
            via = ", ".join(v.entity_name(x) for x in a.assumed_via)
            rows.append(f"<tr><td colspan='4' class='say'>This split assumes the money came through {esc(via)}, "
                        "which has no statement yet.</td></tr>")
    st.html('<div class="tblwrap"><table class="tbl"><tr><th>Account</th><th class="num">Hold</th><th></th>'
            "<th>Money in it</th></tr>" + "".join(rows) + "</table></div>" if rows
            else '<p class="say">Nothing to hold under this rule.</p>')
    holding = [a for a in sorted(splits, key=lambda x: -x.hold_paise) if a.hold_paise and a.sources]
    if holding:
        with st.container(horizontal=True, gap="small"):
            for a in holding:
                with st.popover(f"Sources: {v.entity_name(a.entity_id)}", type="tertiary"):
                    st.html(f'<p class="small">The rows the hold of {esc(rs(a.hold_paise))} is worked out from.</p>')
                    frame.source_buttons(a.sources, f"split-src-{rule}-{a.entity_id}", limit=12)
    shares = v.shares.get(rule, [])
    if shares:
        srows = "".join(f"<tr><td>{esc(_victim(v, s.victim_id))}</td><td class='num'>{esc(rs(s.total_paise))}</td>"
                        f"<td class='num'>{esc(rs(s.cashed_out_paise))}</td>"
                        f"<td class='num'>{esc(rs(s.ceiling_paise))}</td></tr>" for s in shares)
        st.html('<div class="tblwrap"><table class="tbl"><tr><th>Victim</th><th class="num">Share held</th>'
                '<th class="num">Cashed out</th><th class="num">Up to, no statement</th></tr>' + srows
                + "</table></div>")
    # While no rule is chosen, choosing one is the step's one decision, offered as two answers: both green (B4)
    if not in_use and st.button("Use this rule" if v.rule is None else "Use this rule instead", key=f"use-{rule}",
                                type="primary" if v.rule is None else "secondary", disabled=not ctx.can_decide,
                                help=None if ctx.can_decide else frame.NEED_NAME):
        ctx.do(lambda: approve.choose_rule(ctx.store, rule, ctx.by),
               f"The {cs.rule_name(rule)} rule is in use for holds and papers.", recompute=False)


def _where_first(ctx) -> None:
    v = ctx.v
    rule = v.rule.value if v.rule else None
    st.html(frame.sec_head("Where to act first", "Largest amount first; for equal amounts, the account the money "
                                                 "reached last."))
    if rule is None:
        st.html('<p class="say">Shown once a rule is chosen.</p>')
        return
    items = v.actions.get(rule, [])
    if not items:
        st.html('<p class="say">No account has money to hold under this rule.</p>')
        return
    rows = "".join(
        f"<tr><td class='num'>{i.rank}</td><td>{tip(v.entity_name(i.entity_id), i.entity_id)}</td>"
        f"<td class='num'>{esc(rs(i.amount_paise))}</td>"
        f"<td>{word('Exact') if i.kind.value == 'exact' else word('Up to')}</td>"
        f"<td class='small'>{esc(when(i.last_arrival_ts))}</td><td>{esc(PAPER[i.paper_needed.value])}</td></tr>"
        for i in items)
    st.html('<div class="tblwrap"><table class="tbl"><tr><th class="num">#</th><th>Account</th>'
            '<th class="num">Amount</th><th></th><th>Money last arrived</th><th>Paper</th></tr>' + rows
            + "</table></div>")


def _working(ctx) -> None:
    v = ctx.v
    rule = v.rule.value if v.rule else "sequence"
    st.html(f'<p class="sec">The working, {esc(cs.rule_name(rule))} rule</p>')
    for a in v.splits.get(rule, []):
        if not a.working:
            continue
        with st.expander(f"{v.entity_name(a.entity_id)}: hold {rs(a.hold_paise)}"
                         + (" (up to)" if a.hold_kind.value == "ceiling" else "")):
            st.html("".join(f'<p style="margin:0 0 4px 0">{esc(prose(w))}</p>' for w in a.working))
            frame.source_buttons(a.sources, f"work-{rule}-{a.entity_id}", limit=4)
