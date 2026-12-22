"""Worked examples with their published answers, built as the trail step would hand them to the split.

- SOP_ILL1: SOP on NCRP-CFCFRMS (MHA, 2 Jan 2026), Annexure V, Illustration 1 (sequence), printed pp. 93-94.
- SOP_ILL2: the same Annexure, Illustration 2 (pro-rata), printed pp. 95-96.
- C01: design v3 section 6.5.1 and Part B6 (one victim's money spreading through three mules; a second victim).

Expected figures are copied from those pages, never computed here. Ids, accounts and UTRs are synthetic. How
the SOP tables became these transfers (and every difference) is in code/tests/SOP_NOTES.md. Used by the
self-check (python -m sakshya_trail.split) and by the synthetic case builder.
"""

import hashlib
from dataclasses import dataclass
from datetime import datetime

from sakshya_trail.contracts import IST, Entity, Source, Statement, Transfer, Victim


@dataclass(frozen=True)
class Example:
    name: str
    title: str
    source: str                                   # where the expected figures are printed
    transfers: tuple[Transfer, ...]
    victims: tuple[Victim, ...]
    entities: tuple[Entity, ...]
    statements: tuple[Statement, ...]
    shares: dict[str, dict[str, int]]             # rule -> victim_id -> share in paise (published)
    holds: dict[str, dict[str, tuple[int, str]]]  # rule -> entity_id -> (hold paise, exact|ceiling)

    def inputs(self):
        return list(self.transfers), list(self.victims), list(self.entities), list(self.statements)


def _rs(rupees: int) -> int:
    return rupees * 100


def _at(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=IST)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _entity(eid: str, party_class: str, bank: str | None) -> Entity:
    return Entity(entity_id=eid, accounts=[f"ACC_{eid}"], upi_ids=[], names=[], bank=bank, party_class=party_class,
                  layer=None, party_class_conf=1.0, linked_by_utrs=[])


def _statement(case: str, eid: str, bank: str, opening: int | None, closing: int, start: str, end: str,
               rows: int) -> Statement:
    return Statement(statement_id=f"{case}-S-{eid}", evidence_id=f"{case}-E-{eid}", owner_acct=f"ACC_{eid}",
                     bank=bank, period_start=start, period_end=end, opening_balance_paise=opening,
                     closing_balance_paise=closing, row_count=rows, layout="known:synthetic_csv")


def _transfer(case: str, n: int, frm: str, to: str, paise: int, when: str, row: int, statement_of: str, *,
              exit_type: str | None = None, txn_type: str = "UPI") -> Transfer:
    ts = _at(when)
    src = Source(evidence_id=f"{case}-E-{statement_of}", file=f"{case}_{statement_of}_statement.csv",
                 sha256=_sha(f"{case}-{statement_of}"), row=row)
    return Transfer(transfer_id=f"{case}-T{n}", case_id=case, utr=None if exit_type else f"4350{n:08d}",
                    from_entity=frm, to_entity=to, amount_paise=paise, ts=ts, ts_ref=None, txn_type=txn_type,
                    exit_type=exit_type, status="ok", order_key=(ts, row), obs_ids=[], sources=[src], layer=None,
                    layer_source=None, report_row_kind=None, report_disputed_paise=None,
                    trail_report_match="no_statement", seen_in="statement_only")


def _victim(case: str, vid: str, label: str, seeds: list[str], gross: int, n: int) -> Victim:
    return Victim(victim_id=vid, case_id=case, name_label=label, complaint_evidence_id=None,
                  ncrp_ack_no=f"3151224{n:07d}", state="Uttarakhand", loss_gross_paise=gross, loss_net_paise=gross,
                  loss_reasons=[], already_restored_paise=0, seed_transfer_ids=seeds)


def sop_ill1() -> Example:
    """Mule M's statement 14-15.12.2024: opening Rs 873; A in 97,000, out 97,000; B in 58,000, out 50,000;
    C in 1,50,000; balance 1,58,873. The SOP's restoration: A 0, B 8,000, C 1,50,000 (Rs 873 stays)."""
    case = "SOP_ILL1"
    entities = (_entity("VA", "victim", "Victim A's bank"), _entity("VB", "victim", "Victim B's bank"),
                _entity("VC", "victim", "Victim C's bank"), _entity("M", "mule", "Mule's bank"),
                _entity("NEXT1", "mule", None), _entity("NEXT2", "mule", None))
    rows = [("VA", "M", 97000, "13:02"), ("M", "NEXT1", 97000, "13:09"), ("VB", "M", 58000, "14:17"),
            ("M", "NEXT2", 50000, "14:22"), ("VC", "M", 150000, "15:11")]
    transfers = tuple(_transfer(case, i, f, t, _rs(a), f"2024-12-15 {hm}", i + 1, "M")
                      for i, (f, t, a, hm) in enumerate(rows, 1))
    victims = (_victim(case, "A", "Victim A", [f"{case}-T1"], _rs(97000), 1),
               _victim(case, "B", "Victim B", [f"{case}-T3"], _rs(58000), 2),
               _victim(case, "C", "Victim C", [f"{case}-T5"], _rs(150000), 3))
    statements = (_statement(case, "M", "Mule's bank", _rs(873), _rs(158873), "2024-12-14", "2024-12-15", 6),)
    want = {"A": 0, "B": _rs(8000), "C": _rs(150000)}
    hold = {"M": (_rs(158000), "exact")}
    return Example(case, "SOP Annexure V Illustration 1",
                   "SOP on NCRP-CFCFRMS (MHA, 2 Jan 2026), Annexure V, Illustration 1, printed pp. 93-94",
                   transfers, victims, entities, statements, {"sequence": want, "pro_rata": want},
                   {"sequence": hold, "pro_rata": hold})


def sop_ill2() -> Example:
    """Mule M's statement 15.12.2024: V 85,326, W 38,443, X 50,000, Y 50,000, Z 30,000 in; 47,226 out;
    balance 2,06,543 frozen. The SOP's pro-rata shares: V 69,446.97, W 31,288.82, X 40,695.08,
    Y 40,695.08, Z 24,417.05 (sum 2,06,543)."""
    case = "SOP_ILL2"
    credits = [("V", 85326, "12:20"), ("W", 38443, "12:51"), ("X", 50000, "13:23"), ("Y", 50000, "13:55"),
               ("Z", 30000, "14:30")]
    entities = tuple(_entity(f"V{v}", "victim", f"Victim {v}'s bank") for v, _, _ in credits) + \
        (_entity("M", "mule", "Mule's bank"), _entity("NEXT1", "mule", None))
    transfers = tuple(_transfer(case, i, f"V{v}", "M", _rs(a), f"2024-12-15 {hm}", i, "M")
                      for i, (v, a, hm) in enumerate(credits, 1)) + \
        (_transfer(case, 6, "M", "NEXT1", _rs(47226), "2024-12-15 15:06", 6, "M"),)
    victims = tuple(_victim(case, v, f"Victim {v}", [f"{case}-T{i}"], _rs(a), i)
                    for i, (v, a, _) in enumerate(credits, 1))
    statements = (_statement(case, "M", "Mule's bank", 0, _rs(206543), "2024-12-15", "2024-12-15", 6),)
    return Example(case, "SOP Annexure V Illustration 2",
                   "SOP on NCRP-CFCFRMS (MHA, 2 Jan 2026), Annexure V, Illustration 2, printed pp. 95-96",
                   transfers, victims, entities, statements,
                   {"pro_rata": {"V": 6944697, "W": 3128882, "X": 4069508, "Y": 4069508, "Z": 2441705}},
                   {"pro_rata": {"M": (_rs(206543), "exact")}})


def c01() -> Example:
    """M1 (own Rs 5,000) gets Victim 1's Rs 20,000; ATM Rs 8,000, M2 Rs 10,000, M3 Rs 4,000 (no statement);
    M2 (own Rs 1,000) gets Victim 2's Rs 15,000, then loses Rs 6,000 by AePS. Design B6: sequence M2 holds
    V1 10,000 + V2 9,000; pro-rata V1 7,600 + V2 11,400; M3 ceiling 2,000 (V1); M1 holds 0 (own 3,000)."""
    case = "C01"
    entities = (_entity("V1E", "victim", "State Bank of India"), _entity("V2E", "victim", "Punjab National Bank"),
                _entity("M1", "mule", "Axis Bank"), _entity("M2", "mule", "ICICI Bank"),
                _entity("M3", "mule", "HDFC Bank"), _entity("ATM1", "cashout_point", "Axis Bank"),
                _entity("AEPS1", "cashout_point", "ICICI Bank"))
    transfers = (
        _transfer(case, 1, "V1E", "M1", _rs(20000), "2026-11-14 10:00", 1, "M1"),
        _transfer(case, 2, "M1", "ATM1", _rs(8000), "2026-11-14 10:20", 2, "M1", exit_type="atm", txn_type="ATM"),
        _transfer(case, 3, "M1", "M2", _rs(10000), "2026-11-14 10:40", 3, "M1"),
        _transfer(case, 4, "M1", "M3", _rs(4000), "2026-11-14 11:00", 4, "M1", txn_type="IMPS"),
        _transfer(case, 5, "V2E", "M2", _rs(15000), "2026-11-14 11:30", 2, "M2"),
        _transfer(case, 6, "M2", "AEPS1", _rs(6000), "2026-11-14 12:00", 3, "M2", exit_type="aeps",
                  txn_type="AEPS"),
    )
    victims = (_victim(case, "V1", "Victim 1", [f"{case}-T1"], _rs(20000), 1),
               _victim(case, "V2", "Victim 2", [f"{case}-T5"], _rs(15000), 2))
    statements = (_statement(case, "M1", "Axis Bank", _rs(5000), _rs(3000), "2026-11-01", "2026-11-30", 4),
                  _statement(case, "M2", "ICICI Bank", _rs(1000), _rs(20000), "2026-11-01", "2026-11-30", 3))
    holds = {"M1": (0, "exact"), "M2": (_rs(19000), "exact"), "M3": (_rs(2000), "ceiling")}
    return Example(case, "Design 6.5.1 money spreading (C01)", "design v3 section 6.5.1 and Part B6",
                   transfers, victims, entities, statements,
                   {"sequence": {"V1": _rs(10000), "V2": _rs(9000)}, "pro_rata": {"V1": _rs(7600), "V2": _rs(11400)}},
                   {"sequence": holds, "pro_rata": holds})


def all_examples() -> list[Example]:
    return [sop_ill1(), sop_ill2(), c01()]
