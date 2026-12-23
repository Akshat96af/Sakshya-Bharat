"""Step 3, Money trail: the graph of where the money went, and every payment with its source (D-31)."""

from __future__ import annotations

import math

import pandas as pd
import streamlit as st

from app import case, drawing, frame, graph
from app.look import esc, rs, txn_type, when
from sakshya_trail import claims
from sakshya_trail.contracts import EvidenceKind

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
    seen_in = seen_in_files(v, claims.supports(ctx.store, v.transfers))
    rows = []
    for t in sorted(v.transfers, key=lambda x: x.order_key):
        pics = seen_in.get(t.transfer_id, {}).get("screenshot", [])
        rows.append({"When": when(t.ts), "From": v.entity_name(t.from_entity), "To": v.entity_name(t.to_entity),
                     "Amount": rs(t.amount_paise), "Type": txn_type(t.txn_type.value),
                     "UTR": " · ".join(x for x in (t.utr or "", "OCR" if pics else "", SEEN.get(t.seen_in.value, ""))
                                       if x),
                     "Status": "" if t.status.value == "ok" else t.status.value})
    if not any(r["Status"] for r in rows):            # every column in view at 1440 px (uv's test, 21 Dec)
        for r in rows:
            del r["Status"]
    st.html('<p class="sub">Payments</p>')
    width = widths(rows)
    event = st.dataframe(
        pd.DataFrame(rows), hide_index=True, on_select="rerun", selection_mode="single-row", key="trail-table",
        height="content" if len(rows) <= 30 else "auto",
        column_config={
            # each column as wide as its longest cell (app check 2, bug 13: cells were cut at 1280 px)
            "When": st.column_config.TextColumn(width=width["When"]),
            "From": st.column_config.TextColumn(width=width["From"]),
            "To": st.column_config.TextColumn(width=width["To"]),
            "Amount": st.column_config.TextColumn(alignment="right", width=width["Amount"]),
            "Type": st.column_config.TextColumn(width=width["Type"]),
            "Status": st.column_config.TextColumn(width=width.get("Status", 75)),
            "UTR": st.column_config.TextColumn(width=width["UTR"], help="OCR: a screenshot in the case shows the "
                                                                        "same payment. Report only / statement only: "
                                                                        "found in one of the two; no mark: in both."),
        })
    picked = event.selection.rows if event and event.selection else []
    ordered = sorted(v.transfers, key=lambda x: x.order_key)
    if picked:
        t = ordered[picked[0]]
        st.html(f'<p class="say">{esc("UTR " + t.utr + ": ") if t.utr else ""}{esc(rs(t.amount_paise))} from '
                f"{esc(v.entity_name(t.from_entity))} to {esc(v.entity_name(t.to_entity))}, {esc(when(t.ts))}."
                + "".join(f" {esc(s)}" for s in seen_words(seen_in.get(t.transfer_id, {}))) + "</p>")
        frame.source_buttons(t.sources, f"trail-{t.transfer_id}", limit=4)
    else:
        st.html('<p class="small">Pick a payment to see each place it was read from.</p>')
    frame.foot(states, "trail", ready=True)


# ------------------------------------------------------------------ pure helpers (the website uses them too)

def seen_in_files(v, support: dict[str, list[str]]) -> dict[str, dict[str, list[str]]]:
    """{transfer_id: {"screenshot": [file], "complaint": [file]}}: the files whose payment, as the officer left it
    (claims.supports: a rejected reading is not there), is this payment. A complaint is a complaint, not a
    screenshot (app check 2, bug 4); a payment typed by hand counts for the file it was typed from."""
    by_obs = {o.obs_id: o.source.evidence_id for o in v.observations if o.kind.value == "claim"}
    out: dict[str, dict[str, list[str]]] = {}
    for tid, obs_ids in support.items():
        for oid in obs_ids:
            e = v.ev(by_obs.get(oid) or oid.split(":")[0])
            if e is None:
                continue
            kind = "complaint" if e.kind == EvidenceKind.ncrp_complaint else "screenshot"
            files = out.setdefault(tid, {}).setdefault(kind, [])
            if e.file not in files:
                files.append(e.file)
    return out


def seen_words(seen: dict[str, list[str]]) -> list[str]:
    """The sentences under a picked payment: "The screenshot a.png shows the same payment.", "The complaints a.pdf
    and b.pdf name the same payment." (one file or many)."""
    def names(files: list[str]) -> str:
        return files[0] if len(files) == 1 else ", ".join(files[:-1]) + " and " + files[-1]

    out = []
    if shots := seen.get("screenshot"):
        out.append(f"The {'screenshot' if len(shots) == 1 else 'screenshots'} {names(shots)} "
                   f"{'shows' if len(shots) == 1 else 'show'} the same payment.")
    if complaints := seen.get("complaint"):
        out.append(f"The {'complaint' if len(complaints) == 1 else 'complaints'} {names(complaints)} "
                   f"{'names' if len(complaints) == 1 else 'name'} the same payment.")
    return out


CHAR_PX, CELL_PX = 7.5, 24             # about one character of the table's font, and a cell's padding


def widths(rows: list[dict]) -> dict[str, int]:
    """Each column as wide as its longest cell or its title, so no cell is cut (app check 2, bug 13: at 1280 px
    "No other party named", "YESB0091, Muzaffarnagar" and a UTR with its marks were cut)."""
    cols = list(rows[0]) if rows else []
    return {c: math.ceil(max(len(c) + 2, *(len(str(r.get(c) or "")) for r in rows)) * CHAR_PX + CELL_PX)
            for c in cols}
