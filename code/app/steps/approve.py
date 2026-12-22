"""Step 5, Approve: the victims' payments (confirm, or exclude from the split: the engine's withdraw_payment,
#34) and the holds of the chosen rule (approve or
reject). An approval keeps what it was given for; when a later file or correction changes the amount, the kind of
hold or the payments into the account, it goes stale and says what changed (approve.hold_candidates)."""

from __future__ import annotations

import streamlit as st

from app import case as cs
from app import frame
from app.look import esc, mono, prose, rs, tip, when, word
from app.steps.split import PAY_WORD, _victim
from sakshya_trail import approve
from sakshya_trail.contracts import HoldCandidateStatus

HOLD_WORD = {HoldCandidateStatus.proposed: "Proposed", HoldCandidateStatus.approved: "Approved",
             HoldCandidateStatus.rejected: "Rejected", HoldCandidateStatus.stale: "Stale"}


def show(ctx: frame.Ctx, state, states) -> None:
    v = ctx.v
    frame.step_head("Approve", "Confirm which payments are the victims', and approve each hold. Papers are drafted "
                               "only from approved holds.")
    frame.flash()
    if state.go in ("files", "readings") and frame.waiting(state, states):
        frame.foot(states, "approve")
        return
    _payments(ctx)
    _holds(ctx, states)
    frame.foot(states, "approve", ready=any(h.status == HoldCandidateStatus.approved for h in v.holds))


def _decided(d) -> str:
    if d is None:
        return ""
    return (f"<div class='small'>{esc(d.decided_by)}, {esc(when(d.decided_at))}"
            + (f": {esc(d.note)}" if d.note else "") + "</div>")


def _payments(ctx) -> None:
    v = ctx.v
    st.html('<p class="sec">Victims\' payments</p><p class="small">A confirmation records the victim, the NCRP '
            "acknowledgement, the UTR, the amount and both accounts. Excluding one takes it out of the split.</p>")
    if not v.payments:
        st.html('<p class="say">No payment from a victim was found yet.</p>')
        return
    for p in v.payments:
        route = tip(f"{v.entity_name(p.from_entity)} to {v.entity_name(p.to_entity)}",
                    f"{p.from_entity} to {p.to_entity}")
        with st.container(key=f"row-pay-{p.transfer_id}", gap="small"):
            st.html(f'<div class="{"rule-warn" if p.state == "changed" else ""}">{word(PAY_WORD[p.state])}&ensp;'
                    f"<b>{esc(_victim(v, p.victim_id))}</b>, {esc(rs(p.amount_paise))}, UTR {mono(p.utr or 'none')}, "
                    f"{route}, {esc(when(p.ts))}<span class='small'>, NCRP {esc(p.ack or 'not known')}</span>"
                    + _decided(p.decision) + "</div>")
            with st.container(horizontal=True, gap="small"):
                if p.sources:
                    with st.popover("Source", type="tertiary"):
                        frame.source_buttons(p.sources, f"pay-src-{p.transfer_id}")
                if p.state in ("proposed", "changed", "withdrawn") and st.button(
                        "Confirm" if p.state != "withdrawn" else "Confirm again", key=f"pay-ok-{p.transfer_id}",
                        disabled=not ctx.can_decide):
                    ctx.do(lambda p=p: approve.confirm_payment(ctx.store, p.transfer_id, p.victim_id, ctx.by,
                                                               ack=p.ack),
                           f"{_victim(v, p.victim_id)}'s payment of {rs(p.amount_paise)} is confirmed.",
                           keep=f"row-pay-{p.transfer_id}")
                if p.state != "withdrawn":                   # shown as "Excluded" (feedback B5)
                    with st.popover("Not the victim's", disabled=not ctx.can_decide):
                        why = st.text_input("Reason", key=f"pay-why-{p.transfer_id}")
                        if st.button("Exclude from the split", key=f"pay-no-{p.transfer_id}",
                                     disabled=not why.strip()):
                            ctx.do(lambda p=p, why=why: approve.withdraw_payment(ctx.store, p.transfer_id, ctx.by,
                                                                                 why.strip()),
                                   f"{_victim(v, p.victim_id)}'s payment of {rs(p.amount_paise)} is excluded "
                                   "from the split.", keep=f"row-pay-{p.transfer_id}")
    frame.need_name(ctx)


def payments_into(v, transfer_ids) -> str:
    """The payments an approval rests on, in words: amount, from whom, when."""
    by_id = {t.transfer_id: t for t in v.transfers}
    parts = []
    for tid in transfer_ids:
        t = by_id.get(tid)
        parts.append(f"{rs(t.amount_paise)} from {v.entity_name(t.from_entity)}, {when(t.ts)}" if t else tid)
    return "; ".join(parts) or "none"


def _holds(ctx, states) -> None:
    v = ctx.v
    if v.rule is None:
        st.html('<p class="sec">Holds</p><p class="say">The holds appear once a rule is chosen in step 4, '
                "Split.</p>")
        if st.button("Go to Split", key="approve-go-split"):
            frame.go("split")
        return
    st.html(f'<p class="sec">Holds, {esc(cs.rule_name(v.rule))} rule</p>')
    unsettled = [p for p in v.payments if p.state in ("proposed", "changed")]
    if unsettled:
        st.html('<p class="say">The holds wait until each victim\'s payment above is confirmed or excluded: the '
                "split counts only confirmed payments, so a hold approved now could leave a victim out.</p>")
        return
    if not v.holds:
        st.html('<p class="say">No account has money to hold under this rule.</p>')
        return
    for h in v.holds:
        name = v.entity_name(h.entity_id)
        kind = word("Exact") if h.hold_kind.value == "exact" else word("Up to")
        d = ctx.store.latest_decisions().get(("hold", h.hc_id))
        with st.container(key=f"row-hold-{h.hc_id.replace(':', '-')}", gap="small"):
            st.html(f'<div class="{"rule-serious" if h.status == HoldCandidateStatus.stale else ""}">'
                    f"{word(HOLD_WORD[h.status])}&ensp;<b>{tip(name, h.entity_id)}</b>&ensp;"
                    f"{esc(rs(h.amount_paise))} {kind}"
                    f"<div class='say'>Money came in: {esc(payments_into(v, h.supporting_transfers))}</div>"
                    + (f"<div class='say'>{esc(prose(h.stale_reason))}. Approve again to use it.</div>"
                       if h.stale_reason else "") + (_decided(d) if d else "") + "</div>")
            split = next((a for a in v.splits.get(v.rule.value, []) if a.entity_id == h.entity_id), None)
            by_id = {t.transfer_id: t for t in v.transfers}
            sources = list(split.sources if split else []) + [x for tid in h.supporting_transfers
                                                              for x in (by_id[tid].sources if tid in by_id else [])]
            with st.container(horizontal=True, gap="small"):
                if sources:
                    with st.popover("Sources", type="tertiary"):
                        st.html('<p class="small">The statement and report rows this hold is worked out from.</p>')
                        frame.source_buttons(sources, f"hold-src-{h.hc_id.replace(':', '-')}", limit=12)
                if h.status != HoldCandidateStatus.approved and h.amount_paise and st.button(
                        "Approve" if h.status == HoldCandidateStatus.proposed else "Approve again",
                        key=f"hold-ok-{h.hc_id}", type="primary", disabled=not ctx.can_decide):  # main action (A11)
                    ctx.do(lambda h=h: approve.approve_hold(ctx.store, h.rule, h.entity_id, ctx.by, seen={
                        "amount_paise": h.amount_paise, "hold_kind": h.hold_kind.value}),
                           f"Hold of {rs(h.amount_paise)} on {name} approved.", recompute=False,
                           keep=f"row-hold-{h.hc_id.replace(':', '-')}")
                if h.status != HoldCandidateStatus.rejected:
                    with st.popover("Do not approve", disabled=not ctx.can_decide):
                        why = st.text_input("Reason", key=f"hold-why-{h.hc_id}")
                        if st.button("Record: not approved", key=f"hold-no-{h.hc_id}", disabled=not why.strip()):
                            ctx.do(lambda h=h, why=why: approve.reject_hold(ctx.store, h.rule, h.entity_id, ctx.by,
                                                                            why.strip()),
                                   f"Hold on {name} not approved.", recompute=False,
                                   keep=f"row-hold-{h.hc_id.replace(':', '-')}")
