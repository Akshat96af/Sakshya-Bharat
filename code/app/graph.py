"""What the website needs to draw the money trail (D-31): which accounts and payments to show, for one victim or
all, whose money reached each account, and whether the trail is too large to draw whole. The drawing itself is
done by the browser (web/static/app.js).
"""

from __future__ import annotations

from app.look import rs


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
