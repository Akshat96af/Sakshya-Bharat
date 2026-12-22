"""Step 3, Money trail: the graph of where the money went, and every payment with its source (D-31)."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from app import case, drawing, frame, graph
from app.look import esc, rs, txn_type, when
from sakshya_trail import claims

SEEN = {"both": "", "report_only": "report only", "statement_only": "statement only"}   # marked only when not both


def show(ctx: frame.Ctx, state, states) -> None:
    v = ctx.v
    frame.step_head("Money trail", "The path of the money: victims on the left, the last accounts and cash exits "
                                   "on the right. Pick a payment below to open its source.")
    frame.flash()
    if frame.waiting(state, states):
        frame.foot(states, "trail")
        return
    if not v.transfers:
        st.html('<p class="lead">No payments were found in the files read so far.</p>')
        frame.foot(states, "trail")
        return
    serious = [k for k in v.serious if k.stage.value in ("reading", "trail")]
    for n, k in enumerate(serious):
        frame.check_item({"check": k, "rules": set()}, f"trail-serious-{n}")
    victim, fold, victim_name = None, False, None
    if graph.too_large(v):                              # too many boxes to read at once: one victim at a time
        names = {x.victim_id: x.name_label for x in v.victims}
        victim = st.selectbox("Show the trail of", list(names), format_func=names.get, key="trail-victim")
        fold, victim_name = True, names.get(victim)
        st.html('<p class="say">This trail has too many accounts to read in one drawing, so it is drawn one '
                "victim at a time. Accounts with only ordinary traffic are left out of the drawing; every payment "
                "stays in the table below.</p>")
    with st.container(key="graph"):                     # fits the column; full size: fullscreen or the saved file
        st.graphviz_chart(graph.dot(v, victim=victim, fold=fold), width="stretch")
        drawing.save_buttons("graph", v.meta.case_id,
                             case.rule_name(v.rule) if v.rule else "sequence (no rule chosen yet)",
                             victim_name=victim_name, victim_id=victim)
    st.html('<p class="small">Dashed box: no statement for that account yet, so its figures are upper limits. '
            "Dashed arrow: in the trail report only. Dotted arrow: reversed or failed, not counted.</p>")
    support = claims.supports(ctx.store, v.transfers)
    shots = {o.obs_id: o.source.file for o in v.observations if o.kind.value == "claim"}
    rows = []
    for t in sorted(v.transfers, key=lambda x: x.order_key):
        pics = [shots.get(oid, oid) for oid in support.get(t.transfer_id, [])]
        rows.append({"When": when(t.ts), "From": v.entity_name(t.from_entity), "To": v.entity_name(t.to_entity),
                     "Amount": rs(t.amount_paise), "Type": txn_type(t.txn_type.value),
                     "UTR": " · ".join(x for x in (t.utr or "", "OCR" if pics else "", SEEN.get(t.seen_in.value, ""))
                                       if x),
                     "Status": "" if t.status.value == "ok" else t.status.value})
    if not any(r["Status"] for r in rows):            # every column in view at 1440 px (uv's test, 21 Dec)
        for r in rows:
            del r["Status"]
    st.html('<p class="sub">Payments</p>')
    event = st.dataframe(
        pd.DataFrame(rows), hide_index=True, on_select="rerun", selection_mode="single-row", key="trail-table",
        height="content" if len(rows) <= 30 else "auto",
        column_config={
            # every column in view at 1173 px (about 750 px for the table) (uv's test, 21 Dec)
            "When": st.column_config.TextColumn(width=126),
            "From": st.column_config.TextColumn(width=140),
            "To": st.column_config.TextColumn(width=150),
            "Amount": st.column_config.TextColumn(alignment="right", width=80),
            "Type": st.column_config.TextColumn(width=52),
            "Status": st.column_config.TextColumn(width=75),
            "UTR": st.column_config.TextColumn(width=168, help="OCR: a screenshot in the case shows the same "
                                                                "payment. Report only / statement only: found in "
                                                                "one of the two; no mark: in both."),
        })
    picked = event.selection.rows if event and event.selection else []
    ordered = sorted(v.transfers, key=lambda x: x.order_key)
    if picked:
        t = ordered[picked[0]]
        pics = [shots.get(oid, oid) for oid in support.get(t.transfer_id, [])]
        st.html(f'<p class="say">{esc("UTR " + t.utr + ": ") if t.utr else ""}{esc(rs(t.amount_paise))} from '
                f"{esc(v.entity_name(t.from_entity))} to {esc(v.entity_name(t.to_entity))}, {esc(when(t.ts))}."
                + (f" The screenshot {esc(', '.join(pics))} shows the same payment." if pics else "") + "</p>")
        frame.source_buttons(t.sources, f"trail-{t.transfer_id}", limit=4)
    else:
        st.html('<p class="small">Pick a payment to see each place it was read from.</p>')
    frame.foot(states, "trail", ready=True)
