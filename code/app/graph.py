"""The money trail as a Graphviz graph (D-31), drawn in the browser by st.graphviz_chart.

Victims on the left, layers left to right, cash exits on the right. Boxes show the bank, the account ending and
the holder; arrows show the amount and time. The colours are the app's own light palette (look.LIGHT), never the
theme's, so the graph looks and prints the same in both themes: white boxes on the light grey surface, graphite text,
borders and arrows (never pale grey), and a forest green border on an account with money to hold, since green means
"act here" across the app (uv, 21 Dec: one simple palette). Serious items are named in red text. An account with
no statement has a dashed border; a payment seen only in the trail report has a dashed arrow; a reversed or failed
payment is dotted and counts for nothing.
"""

from __future__ import annotations

from app.look import LIGHT, esc, rs

INK, BODY, MUTED, SERIOUS, PAPER, SURFACE, ACCENT, TINT, HAIR = (LIGHT[k] for k in (
    "ink", "body", "muted", "serious", "page", "surface", "accent", "tint", "hair"))
LINE = INK                      # box borders: graphite, 16.5:1 on white, so every box stands out (uv, 21 Dec)
ARROW = BODY                    # arrows: dark graphite, readable on the grey surface
FONT = "Noto Sans"              # the app's font (config.toml); the saved file falls back to Segoe UI, Arial


def _q(s: str) -> str:
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _hm(ts) -> str:
    return f"{ts.day} {ts:%b}, {ts:%H:%M}"


def _victims_by_account(v) -> dict:
    """Each victim's account, from the victim's own payments (confirmed seeds, then proposed ones); a name is used
    only when it belongs to one victim alone, so two victims with one name never share a loss."""
    out: dict = {}
    by_id = {t.transfer_id: t for t in v.transfers}
    for x in v.victims:
        for tid in x.seed_transfer_ids:
            if tid in by_id:
                out.setdefault(by_id[tid].from_entity, x)
    for p in v.payments:
        x = next((y for y in v.victims if y.victim_id == p.victim_id), None)
        if x is not None:
            out.setdefault(p.from_entity, x)
    for eid, e in v.entities.items():
        if e.party_class.value == "victim" and eid not in out:
            named = [x for x in v.victims if x.name_label in e.names]
            if len(named) == 1:
                out[eid] = named[0]
    return out


LIMIT = 12          # boxes that stay readable in the window; above it the trail is drawn one victim at a time


def _shown(v, victim: str | None, fold: bool) -> list:
    """The payments drawn: all, or those on one victim's trail (from the victim's account onward); with fold, the
    payments of accounts with only ordinary traffic (genuine parties) are left out of the drawing."""
    # a row that names no other party (interest, a charge, cash at the counter) is money in or out of the account,
    # not a payment between two accounts: it stays in the payments table, never as a box here (review B2)
    # ... unless the officer named that row's sender a victim (whois: a statement alone, no complaint)
    def drawn(eid: str) -> bool:
        e = v.entities.get(eid)
        return not eid.startswith("unknown:") or (e is not None and e.party_class.value == "victim")

    out = [t for t in v.transfers if drawn(t.from_entity) and drawn(t.to_entity)]
    if fold:
        genuine = {eid for eid, e in v.entities.items() if e.party_class.value == "genuine"}
        out = [t for t in out if t.from_entity not in genuine and t.to_entity not in genuine]
    if victim is None:
        return out
    reach = {eid for eid, x in _victims_by_account(v).items() if x.victim_id == victim}
    keep, grew = [], True
    while grew:
        grew = False
        for t in out:
            if t.from_entity in reach and t not in keep:
                keep.append(t)
                if t.status.value == "ok" and t.to_entity not in reach:
                    reach.add(t.to_entity)
                grew = True
    return keep


def too_large(v, limit: int = LIMIT) -> bool:
    """True when the whole trail, as drawn, has more boxes than can be read in the window. A payment naming no
    other party (a printed statement's hundreds of UPI senders with no account) is never a box, so it does not count
    (case 7: 8 boxes drawn, 441 parties in its payments)."""
    shown = _shown(v, None, False)
    return len({t.from_entity for t in shown} | {t.to_entity for t in shown}) > limit


def dot(v, rule: str | None = None, victim: str | None = None, fold: bool = False) -> str:
    """The DOT text for the case's trail. rule picks whose holds are written in the boxes (default: in use);
    victim draws only that victim's trail; fold leaves out accounts with only ordinary traffic."""
    rule = rule or (v.rule.value if v.rule else "sequence")
    holds = {a.entity_id: a for a in v.splits.get(rule, [])}
    serious_t = {t for k in v.serious for t in k.transfer_ids}
    serious_e = {e for k in v.serious for e in k.entity_ids}
    shown = _shown(v, victim, fold)
    used = {t.from_entity for t in shown} | {t.to_entity for t in shown}
    victim_of = _victims_by_account(v)
    lines = [
        "digraph trail {",
        (f'  graph [rankdir=LR, bgcolor="{SURFACE}", fontname="{FONT}", nodesep=0.35, ranksep=0.7, pad=0.2, '
         'forcelabels=true];'),
        # boxes made extra clear (uv, 21 Dec): rounded, a dark 1.4 pt border, more room inside; victims on a light
        # green wash (where the money starts), cash exits on grey (where it leaves the banks), accounts white
        (f'  node [shape=box, style="rounded,filled", fillcolor="{PAPER}", color="{LINE}", fontcolor="{INK}", '
        f'fontname="{FONT}", fontsize=12.5, margin="0.36,0.10", penwidth=1.4];'),
        f'  edge [color="{ARROW}", fontcolor="{BODY}", fontname="{FONT}", fontsize=10.5, arrowsize=0.6, penwidth=1];',
    ]
    ranks: dict[str, list[str]] = {}
    to_hold: set[str] = set()
    for eid in sorted(used):
        e = v.entities.get(eid)
        cls = e.party_class.value if e else "unknown"
        name = v.entity_name(eid)
        rows = [f"<b>{esc(name)}</b>"]
        if cls == "victim":
            victim = victim_of.get(eid)
            if victim:
                rows.append(f'<font point-size="10" color="{MUTED}">loss {esc(rs(victim.loss_net_paise))}</font>')
            rank = "victims"
        elif cls == "cashout_point":
            rows.append(f'<font point-size="10" color="{MUTED}">cash out, not recoverable</font>')
            rank = "exits"
        else:
            st_ = v.statement_for(eid)
            if e and e.layer:
                rows.append(f'<font point-size="10" color="{MUTED}">layer {e.layer}'
                            + ("" if st_ else ", no statement yet") + "</font>")
            a = holds.get(eid)
            if a is not None and a.hold_paise:
                kind = "hold" if a.hold_kind.value == "exact" else "hold up to"
                rows.append(f'<font point-size="11" color="{ACCENT}"><b>{kind} {esc(rs(a.hold_paise))}</b></font>')
                to_hold.add(eid)
            rank = f"layer{e.layer if e and e.layer else 9}"
        if eid in serious_e:
            rows.append(f'<font point-size="10" color="{SERIOUS}">serious check open</font>')
        style = 'style="rounded,filled,dashed", ' if cls not in ("victim", "cashout_point") \
            and not v.statement_for(eid) else ""
        if cls == "victim":
            style += f'fillcolor="{TINT}", '
        elif cls == "cashout_point":
            style += f'fillcolor="{HAIR}", '

        full = ", ".join((e.accounts + e.upi_ids) if e else []) or name   # the whole number on hover (U2-16)
        mark = f'color="{ACCENT}", penwidth=2.6, ' if eid in to_hold else ""      # money to hold: act here
        lines.append(f"  {_q(eid)} [{style}{mark}tooltip={_q(full)}, label=<{'<br/>'.join(rows)}>];")
        ranks.setdefault(rank, []).append(eid)
    for rank, ids in ranks.items():
        where = "source" if rank == "victims" else "sink" if rank == "exits" else "same"
        lines.append(f"  {{ rank={where}; " + " ".join(_q(i) for i in ids) + " }")
    rank_of = {eid: rank for rank, ids in ranks.items() for eid in ids}
    for t in sorted(shown, key=lambda x: x.order_key):
        # between two accounts of one layer the arrow is short and upright: a centred label would sit on it, so it
        # goes beside the arrow head, at an angle off the line (uv's test, 21 Dec)
        same = rank_of.get(t.from_entity) == rank_of.get(t.to_entity)
        lab = "headlabel" if same else "label"
        if t.status.value != "ok":
            attrs = [f'{lab}="{rs(t.amount_paise)} {t.status.value}"', 'style="dotted"', f'fontcolor="{MUTED}"']
        else:
            attrs = [f'{lab}="{rs(t.amount_paise)}\\n{_hm(t.ts)}"']
        if same:                       # set off to the side of the arrow head, never on the line
            attrs += ["labelangle=-60", "labeldistance=6", "labelfontsize=10.5"]
        if t.status.value == "ok" and t.seen_in.value == "report_only":
            attrs.append('style="dashed"')
        if t.transfer_id in serious_t:
            attrs += [f'fontcolor="{SERIOUS}"']
        lines.append(f"  {_q(t.from_entity)} -> {_q(t.to_entity)} [{', '.join(attrs)}];")
    lines.append("}")
    return "\n".join(lines)


# ---------------------------------------------------------------- no victim known yet (whois)

TOP_PARTIES = 4     # with no victim known: the biggest senders and receivers drawn one by one, the rest as one box


def victim_known(v) -> bool:
    """A victim's payment is confirmed, or proposed by a complaint or trail report: the trail can be drawn from it."""
    return any(x.seed_transfer_ids for x in v.victims) or any(
        p.state in ("proposed", "confirmed", "changed") for p in v.payments)


def grouped(v, top: int = TOP_PARTIES, holders: set[str] | None = None) -> dict:
    """The trail with no victim known (a statement alone, files with no backstory): each statement's account in the
    middle, the money in on the left and out on the right. Parties printed by name only (no account, no UPI ID) are
    grouped by that printed name, marked "name only, may be more than one person"; the `top` largest on each side
    are drawn, the rest are one box. Payments between two statement accounts are drawn as they are. For looking only:
    nothing here feeds the holds, which follow only payments named as a victim's (approve.name_victim_payment).
    holders: only these statement accounts (one file's trail); default every one."""
    from sakshya_trail import whois

    rows = [r for r in whois.rows(v.store) if r.side != "other" and r.status == "ok"]
    nodes: dict[str, dict] = {}
    edges: list[dict] = []
    for holder in sorted({r.holder for r in rows if r.holder and (holders is None or r.holder in holders)}):
        mine = [r for r in rows if r.holder == holder]
        ins = [r for r in mine if r.side == "in"]
        outs = [r for r in mine if r.side == "out"]
        nodes[holder] = {"id": holder, "name": v.entity_name(holder), "cls": "mule", "col": 2, "hold": None,
                         "dashed": False, "serious": False, "full": holder, "also": [],
                         "lines": ["statement account", f"{len(ins)} payments in, {len(outs)} out"]}
        for side, group, col in (("in", ins, 1), ("out", outs, 3)):
            by: dict[str, list] = {}
            for r in group:
                by.setdefault(r.other_id if not r.other_id.startswith("unknown:") else "name:" + whois._key(r.other),
                              []).append(r)
            ranked = sorted(by.items(), key=lambda kv: (-sum(r.amount_paise for r in kv[1]), kv[0]))
            for key, rs_ in ranked[:top]:
                name_only = key.startswith("name:")
                nid = f"group:{holder}:{side}:{key}"
                nodes[nid] = {"id": nid, "name": rs_[0].other if name_only else v.entity_name(key), "cls": "group",
                              "col": col, "hold": None, "dashed": True, "serious": False, "also": [],
                              "full": rs_[0].other if name_only else key,
                              "lines": [f"{len(rs_)} payment{'s' if len(rs_) > 1 else ''}"]
                              + (["name only, may be more than one person"] if name_only else [])}
                edges.append(_group_edge(nid, holder, side, rs_))
            rest = [r for _, rs_ in ranked[top:] for r in rs_]
            if rest:
                nid = f"group:{holder}:{side}:+"
                k = len(ranked) - top
                nodes[nid] = {"id": nid, "name": f"+ {k} more {'senders' if side == 'in' else 'receivers'}",
                              "cls": "group", "col": col, "hold": None, "dashed": True, "serious": False,
                              "also": [], "full": f"{k} more", "lines": [f"{len(rest)} payments"]}
                edges.append(_group_edge(nid, holder, side, rest))
    for r in rows:                                     # money between two statement accounts: drawn as it is
        if r.side == "between" and r.other_id in nodes:
            edges.append({"id": r.transfer_id, "from": r.other_id, "to": r.holder, "amount": rs(r.amount_paise),
                          "time": _hm(r.ts), "ok": True, "status": "ok", "dashed": False, "serious": False})
    return {"nodes": list(nodes.values()), "edges": edges,
            "heads": {"1": "Paid in by", "2": "Statement account", "3": "Paid out to"}}


def _group_edge(nid: str, holder: str, side: str, rows: list) -> dict:
    one = len(rows) == 1
    return {"id": nid, "from": nid if side == "in" else holder, "to": holder if side == "in" else nid,
            "amount": rs(sum(r.amount_paise for r in rows)),
            "time": _hm(rows[0].ts) if one else f"{len(rows)} payments", "ok": True, "status": "ok",
            "dashed": False, "serious": False}


def file_trails(v) -> list[dict]:
    """With no victim known, one trail per statement file: [{"id": "file:<evidence id>", "name": "File n: <short
    name>", "holders": {accounts}}], in the order the files were added (uv, 23 Dec: see which file has which trail)."""
    out: dict[str, set[str]] = {}
    for s in v.statements:
        if s.owner_acct and s.evidence_id not in v.removed:
            out.setdefault(s.evidence_id, set()).add(s.owner_acct)
    order = {e.evidence_id: n for n, e in enumerate(v.evidence)}
    files = []
    for i, eid in enumerate(sorted(out, key=lambda x: (order.get(x, 0), x)), 1):
        e = v.ev(eid)
        name = (e.file.replace("\\", "/").rsplit("/", 1)[-1]) if e else eid
        short = name if len(name) <= 28 else name[:25] + "…"
        files.append({"id": f"file:{eid}", "name": f"File {i}: {short}", "full": e.file if e else eid,
                      "holders": out[eid]})
    return files
