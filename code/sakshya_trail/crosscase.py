"""Cross-case warning (WP5): the same account, UPI ID or UTR in another case.

    n = crosscase.index_case(store)            write this case's identifiers into the shared index (runs folder)
    checks = crosscase.find_links(store)       ACCOUNT_IN_OTHER_CASE checks for this case (not stored)
    checks = crosscase.run(store)              both, and the checks stored in group "crosscase" (pipeline.recompute)
    ids = crosscase.rebuild(runs_dir)          the index again from every case store in a runs folder
    marks = crosscase.also_in(checks)          entity_id -> the other cases, for the website's "Also in case" mark

The index is one SQLite file, index.sqlite, in the same runs folder as the case stores (so a test run or the
website's scratch read in a temporary folder never touches the real one). Table ids(kind, value, case_id,
entity_id, role), kinds:
    account      a full account number, digits only
    account_end  bank + last 4 digits ("yes bank|0603"), for full and masked numbers with a known bank
    upi          a UPI ID in lower case
    utr          a payment's UTR in upper case (entity_id: the account it went to, role "payment")
plus cases(case_id, fir, acks): the case's FIR and NCRP acknowledgement numbers.

The rules (build brief WP5 and the team's decision of 23 Dec):
- two cases that share an NCRP acknowledgement number hold the same complaints: one info line ("case X holds the same
  complaints (ack ...)"), and no warning per account between them;
- otherwise a full account number, UPI ID or UTR found in another case is ACCOUNT_IN_OTHER_CASE (warn), one check per
  identifier naming every other case and where it is there;
- a match on bank + last 4 digits only, where at least one side is a masked number, is info ("possible, a masked
  number"); two different full numbers that end alike are no link;
- accounts of wallets, merchants and cash-out points are shared by many unrelated cases and are not linked.
A check only flags: no money figure changes. The links are found when a case is recomputed; a case recomputed
before another case was indexed learns of it at its next recompute (the website indexes every case at start-up).
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

from sakshya_trail.common import make_check, source_of
from sakshya_trail.contracts import (
    Check,
    CheckCode,
    CheckStage,
    EvidenceKind,
    ObservationKind,
    PartyClass,
    Severity,
)
from sakshya_trail.read import is_masked
from sakshya_trail.store import RUNS_DIR, Store

INDEX_NAME = "index.sqlite"
GROUP = "crosscase"
SHARED_ROLES = frozenset({PartyClass.wallet_gateway.value, PartyClass.merchant_end_use.value,
                          PartyClass.cashout_point.value})
MIN_FULL_DIGITS = 9                                   # Indian account numbers have 9 to 18 digits
_KIND_WORD = {"account": "Account", "upi": "UPI ID", "utr": "UTR"}
_ROLE_WORD = {"payment": "a payment to", "mule": "mule account", "victim": "victim's account",
              "genuine": "other party", "intermediary": "intermediary account"}
_BANK_DROP = frozenset({"ltd", "limited", "the", "co"})
_BANK_ALIAS = {"sbi": "state bank of india", "pnb": "punjab national bank", "bob": "bank of baroda",
               "boi": "bank of india", "ubi": "union bank of india", "iob": "indian overseas bank",
               "cbi": "central bank of india", "kotak bank": "kotak mahindra bank"}


# ------------------------------------------------------------------ normalising

def account_digits(acct: str | None) -> str | None:
    """A full account number as digits only ("9992-0000 0603" -> "999200000603"); None for a masked or short one."""
    if not acct or "@" in acct or is_masked(acct):
        return None
    digits = re.sub(r"\D", "", acct)
    return digits if len(digits) >= MIN_FULL_DIGITS else None


def bank_key(bank: str | None) -> str | None:
    """A bank name as compared: lower-case words, 'Ltd' and the like dropped, a few short names spelt out
    ("YES BANK LTD" -> "yes bank", "SBI" -> "state bank of india", "HDFC" -> "hdfc bank"). None when unknown."""
    words = [w for w in re.findall(r"[a-z0-9]+", str(bank or "").lower()) if w not in _BANK_DROP]
    if not words or {"not", "printed"} <= set(words) or "unknown" in words:
        return None
    name = " ".join(words)
    name = _BANK_ALIAS.get(name, name)
    return name if "bank" in name.split() else _BANK_ALIAS.get(f"{name} bank", f"{name} bank")


def utr_key(utr: str | None) -> str | None:
    key = re.sub(r"[^0-9A-Za-z]", "", str(utr or "")).upper()
    return key or None


def upi_key(upi: str | None) -> str | None:
    key = re.sub(r"\s", "", str(upi or "")).lower()
    return key if "@" in key else None


def _end(bank: str | None, acct: str) -> str | None:
    digits = re.sub(r"\D", "", acct)
    key = bank_key(bank)
    return f"{key}|{digits[-4:]}" if key and len(digits) >= 4 else None


# ------------------------------------------------------------------ the index

def index_path(runs_dir) -> Path:
    return Path(runs_dir) / INDEX_NAME


def _connect(runs_dir) -> sqlite3.Connection:
    Path(runs_dir).mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(index_path(runs_dir), timeout=30)
    with con:
        con.execute("CREATE TABLE IF NOT EXISTS ids (kind TEXT NOT NULL, value TEXT NOT NULL, case_id TEXT NOT NULL, "
                    "entity_id TEXT NOT NULL, role TEXT NOT NULL)")
        con.execute("CREATE INDEX IF NOT EXISTS ids_value ON ids (kind, value)")
        con.execute("CREATE INDEX IF NOT EXISTS ids_case ON ids (case_id)")
        con.execute("CREATE TABLE IF NOT EXISTS cases (case_id TEXT PRIMARY KEY, fir TEXT NOT NULL, "
                    "acks TEXT NOT NULL)")
    return con


def case_rows(store) -> list[tuple[str, str, str, str]]:
    """This case's identifiers as (kind, value, entity_id, role), normalised, without repeats."""
    out: dict[tuple, None] = {}
    for e in store.all("entities"):
        role = e.party_class.value
        for a in e.accounts:
            full = account_digits(a)
            if full:
                out[("account", full, e.entity_id, role)] = None
            if full or is_masked(a):
                end = _end(e.bank, a)
                if end:
                    out[("account_end", end, e.entity_id, role)] = None
        for u in e.upi_ids:
            if upi_key(u):
                out[("upi", upi_key(u), e.entity_id, role)] = None
    for t in store.all("transfers"):
        if utr_key(t.utr):
            out[("utr", utr_key(t.utr), t.to_entity, "payment")] = None
    return list(out)


def _acks(store) -> list[str]:
    meta = store.get("case_meta", store.case_id)
    acks = list(meta.ncrp_ack_nos) if meta else []
    acks += [v.ncrp_ack_no for v in store.all("victims")]
    return sorted(set(acks))


def _fir(store) -> str:
    meta = store.get("case_meta", store.case_id)
    return f"{meta.fir_no}/{meta.fir_year}" if meta else ""


def index_case(store, runs_dir=None) -> int:
    """Write the case's identifiers into the index in runs_dir (default: the store's own runs folder), replacing
    what the case had there. Returns the number of rows written."""
    runs = Path(runs_dir) if runs_dir is not None else store.runs_dir
    rows = case_rows(store)
    con = _connect(runs)
    try:
        with con:
            con.execute("DELETE FROM ids WHERE case_id = ?", (store.case_id,))
            con.executemany("INSERT INTO ids VALUES (?, ?, ?, ?, ?)",
                            [(k, v, store.case_id, e, r) for k, v, e, r in rows])
            con.execute("INSERT INTO cases VALUES (?, ?, ?) ON CONFLICT (case_id) DO UPDATE SET fir = excluded.fir, "
                        "acks = excluded.acks", (store.case_id, _fir(store), " ".join(_acks(store))))
    finally:
        con.close()
    return len(rows)


def forget(runs_dir, case_id: str) -> None:
    """Take a removed case out of the index: no other case links to it any more."""
    if not index_path(runs_dir).is_file():
        return
    con = _connect(runs_dir)
    try:
        with con:
            con.execute("DELETE FROM ids WHERE case_id = ?", (case_id,))
            con.execute("DELETE FROM cases WHERE case_id = ?", (case_id,))
    finally:
        con.close()


def rebuild(runs_dir, from_dir=None) -> list[str]:
    """Empty the index in runs_dir and index every case store found directly in from_dir (default: runs_dir).
    Folders inside it, such as runs/_earlier, are skipped, so work set aside leaves no stale link. Returns the
    case ids indexed, in name order."""
    src = Path(from_dir) if from_dir is not None else Path(runs_dir)
    con = _connect(runs_dir)
    try:
        with con:
            con.execute("DELETE FROM ids")
            con.execute("DELETE FROM cases")
    finally:
        con.close()
    done = []
    for p in sorted(src.glob("*.sqlite")):
        if p.name == INDEX_NAME:
            continue
        try:
            st = Store(p.stem, src)
        except ValueError:                                # not a case store's name
            continue
        with st:
            if st.get("case_meta", st.case_id) is None:
                continue
            index_case(st, runs_dir)
            done.append(st.case_id)
    return done


# ------------------------------------------------------------------ the links

def _where(other: dict) -> str:
    fir = f"FIR {other['fir']}, " if other["fir"] else ""
    what = _ROLE_WORD.get(other["role"], f"{other['role'].replace('_', ' ')} account")
    return f"{other['case_id']} ({fir}{what} {other['entity_id']})"


def _sources(store, entity_ids=(), utr=None) -> tuple[list, list]:
    """The rows where this case sees the identifier: the payments to or from the account, or with the UTR."""
    ts = [t for t in store.all("transfers")
          if (utr is not None and utr_key(t.utr) == utr)
          or (utr is None and (t.from_entity in entity_ids or t.to_entity in entity_ids))]
    return [t.transfer_id for t in ts], [s for t in ts for s in t.sources]


def _ack_sources(store, acks, evidence: dict) -> tuple[list, list]:
    """Where this case holds the acknowledgement numbers: the complaint file's reading of each (a claim from an NCRP
    complaint names its ack) and the trail-report rows of each, plus a victim's complaint file when it is known.
    Without these the same-complaints line would name no file and the website would show it nowhere."""
    want = set(acks)
    obs, srcs = [], [source_of(evidence[v.complaint_evidence_id]) for v in store.all("victims")
                     if v.ncrp_ack_no in want and v.complaint_evidence_id in evidence]
    for o in store.all("observations"):
        ev = evidence.get(o.source.evidence_id)
        named = (o.kind == ObservationKind.claim and ev is not None and ev.kind == EvidenceKind.ncrp_complaint
                 and o.raw.get("ack") in want) or (o.kind == ObservationKind.trail_report
                                                   and o.raw.get("acknowledgement_no") in want)
        if named:
            obs.append(o.obs_id)
            srcs.append(o.source)
    return obs, srcs


def find_links(store, runs_dir=None) -> list[Check]:
    """This case's links to the other cases in the index (index the case first). Not stored; see run()."""
    runs = Path(runs_dir) if runs_dir is not None else store.runs_dir
    if not index_path(runs).is_file():
        return []
    cid, rev = store.case_id, store.revision()
    mine_acks = set(_acks(store))
    con = _connect(runs)
    try:
        cases = {c: {"fir": f, "acks": set(a.split())} for c, f, a in
                 con.execute("SELECT case_id, fir, acks FROM cases WHERE case_id != ?", (cid,))}
        hits = con.execute(
            "SELECT m.kind, m.value, m.entity_id, m.role, o.case_id, o.entity_id, o.role FROM ids m JOIN ids o "
            "ON o.kind = m.kind AND o.value = m.value AND o.case_id != m.case_id WHERE m.case_id = ? "
            "ORDER BY m.rowid, o.case_id, o.rowid", (cid,)).fetchall()
        full_ends = {(c, e, v[-4:]) for c, e, v in con.execute("SELECT case_id, entity_id, value FROM ids "
                                                               "WHERE kind = 'account'")}
    finally:
        con.close()
    checks: list[Check] = []
    same = {c: sorted(mine_acks & x["acks"]) for c, x in cases.items() if mine_acks & x["acks"]}
    evidence = {e.evidence_id: e for e in store.all("evidence")}
    banks = {e.entity_id: e.bank for e in store.all("entities") if bank_key(e.bank)}
    for other, acks in sorted(same.items()):
        obs, srcs = _ack_sources(store, acks, evidence)
        checks.append(make_check(
            f"crosscase-same-{other}", cid, rev, CheckStage.split, CheckCode.ACCOUNT_IN_OTHER_CASE, Severity.info,
            f"Case {other}" + (f" (FIR {cases[other]['fir']})" if cases[other]["fir"] else "")
            + f" holds the same complaints (ack {', '.join(acks)}): accounts found in both are not warned about "
            "one by one.",
            "The same NCRP complaint was taken into two cases (the same fraud read again, or registered twice).",
            "Work the complaint in one case, or make sure the two cases do not ask a bank to hold the same money "
            "twice.", observed={"match": "same_complaints", "acks": acks,
                                "other": [{"case_id": other, "fir": cases[other]["fir"], "entity_id": "",
                                           "role": ""}]},
            obs_ids=obs, sources=srcs))
    full: dict[tuple, dict] = {}
    masked: dict[tuple, dict] = {}
    for kind, value, eid, role, ocid, oeid, orole in hits:
        if ocid in same or ocid not in cases or role in SHARED_ROLES or orole in SHARED_ROLES:
            continue
        other = {"case_id": ocid, "fir": cases[ocid]["fir"], "entity_id": oeid, "role": orole}
        if kind == "account_end":
            last4 = value[-4:]
            if (cid, eid, last4) in full_ends and (ocid, oeid, last4) in full_ends:
                continue                                  # two full numbers: the account rows decide
            masked.setdefault((eid, ocid, oeid), {"value": value, "role": role, "other": other})
            continue
        item = full.setdefault((kind, value), {"eids": [], "other": []})
        if eid not in item["eids"]:
            item["eids"].append(eid)
        if other not in item["other"]:
            item["other"].append(other)
    for (kind, value), item in full.items():
        others = item["other"]
        tids, srcs = _sources(store, item["eids"], utr=value if kind == "utr" else None)
        n = len({o["case_id"] for o in others})
        bank = next((banks[e] for e in item["eids"] if banks.get(e)), None) if kind == "account" else None
        what = f"{_KIND_WORD[kind]} {value}" + (f" (a payment to {item['eids'][0]})" if kind == "utr" else
                                                 f" ({bank})" if bank else "")
        checks.append(make_check(
            f"crosscase-{kind}-{value}", cid, rev, CheckStage.split, CheckCode.ACCOUNT_IN_OTHER_CASE, Severity.warn,
            f"{what} is also in {'another case' if n == 1 else f'{n} other cases'}: "
            + "; ".join(_where(o) for o in others) + ". No NCRP acknowledgement number is shared with "
            + ("it." if n == 1 else "them."),
            "The same account is used against other victims, or the same fraud was registered again under another "
            "complaint.",
            "Open the other case and tell its IO. A hold asked for in both cases comes out of one balance: agree "
            "the amounts before writing to the bank.",
            observed={"match": "full", "kind": kind, "value": value, "entity_ids": item["eids"], "other": others},
            transfer_ids=tids, entity_ids=item["eids"], sources=srcs))
    for (eid, ocid, oeid), m in masked.items():
        bank, last4 = m["value"].split("|")
        mine = eid.split(" (", 1)[0]
        theirs = oeid.split(" (", 1)[0]
        tids, srcs = _sources(store, [eid])
        checks.append(make_check(
            f"crosscase-masked-{eid}-{ocid}-{oeid}", cid, rev, CheckStage.split, CheckCode.ACCOUNT_IN_OTHER_CASE,
            Severity.info,
            f"Account {mine} here and account {theirs} in case {_where(m['other'])} have the same bank ({bank}) "
            f"and the same last 4 digits ({last4}): possible, a masked number.",
            "A masked number names no single account: many accounts of one bank end in the same 4 digits.",
            "Ask the bank for the full number before treating the two as one account.",
            observed={"match": "masked", "kind": "account_end", "value": m["value"], "entity_ids": [eid],
                      "other": [m["other"]]},
            transfer_ids=tids, entity_ids=[eid], sources=srcs, confidence=0.5))
    return checks


def run(store) -> list[Check]:
    """Index the case, find its links and store them as the case's "crosscase" checks. A failure here never stops
    the case: it is one warn check (MODULE_ERROR) and the money is untouched."""
    try:
        index_case(store)
        checks = find_links(store)
    except (sqlite3.Error, OSError) as exc:
        checks = [make_check(
            "crosscase-error", store.case_id, store.revision(), CheckStage.system, CheckCode.MODULE_ERROR,
            Severity.warn, f"The cross-case index could not be read or written ({type(exc).__name__}: {exc}).",
            "The index file is locked by another program or the runs folder cannot be written.",
            "Close other programs using the runs folder and open the case again; links to other cases are not "
            "shown until then.")]
    store.replace("checks", [(k.check_id, k) for k in checks], group=GROUP)
    return checks


def also_in(checks) -> dict[str, list[dict]]:
    """entity_id -> [{case_id, fir, sure}] from this case's ACCOUNT_IN_OTHER_CASE checks: the website's "Also in case"
    mark. sure is False for a masked-number match."""
    out: dict[str, list[dict]] = {}
    for k in checks:
        if k.code != CheckCode.ACCOUNT_IN_OTHER_CASE or k.observed.get("match") not in ("full", "masked"):
            continue
        sure = k.observed["match"] == "full"
        for eid in k.entity_ids:
            have = out.setdefault(eid, [])
            for o in k.observed.get("other", []):
                if not any(x["case_id"] == o["case_id"] for x in have):
                    have.append({"case_id": o["case_id"], "fir": o["fir"], "sure": sure})
                elif sure:
                    next(x for x in have if x["case_id"] == o["case_id"])["sure"] = True
    return out


def main(argv=None) -> int:
    """python -m sakshya_trail.crosscase [RUNS_DIR]: rebuild the index from the case stores in a runs folder and print
    every case's links (the module's runnable check)."""
    import argparse

    ap = argparse.ArgumentParser(prog="python -m sakshya_trail.crosscase", description=main.__doc__.splitlines()[0])
    ap.add_argument("runs_dir", nargs="?", default=str(RUNS_DIR))
    a = ap.parse_args(argv)
    for cid in rebuild(a.runs_dir):
        with Store(cid, a.runs_dir) as st:
            found = find_links(st)
        print(f"{cid}: {len(found)} link(s)")
        for k in found:
            print(f"  [{k.severity.value}] {k.message}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
