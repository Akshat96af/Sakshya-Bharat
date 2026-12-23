"""The officer's check of what was read (D-05), before the trail is used, and the officer's corrections.

    st = review.status(store)                       what is left to check: each statement and each screenshot claim
    st.done, st.open                                every item checked? how many are not
    review.confirm_statements(store, by)            confirm each statement as read (account, bank, period, balances)
    review.decide_claim(store, obs_id, action, by)  confirm, correct or reject a payment read from a picture
    review.type_payment(store, evidence_id, value, by)    the officer types the payment shown in a picture
    review.correct_row(store, obs_id, values, by)   correct the UTR, amount or time of a statement or report row
    review.reject_row(store, obs_id, by, note)      leave a row out of the trail (a misread or a stray line)
    review.remove_file(store, evidence_id, by, note)      take a file added by mistake out (its copy is kept)
    review.set_kind(store, evidence_id, kind, by, note)   the officer says what a file is (then read it again)
    review.type_statement(store, evidence_id, value, by)  the officer types a statement no reader could read
    rows, outdated = review.rows_as_decided(store)  the rows the trail is built from (pipeline.recompute)

Every action is a Decision (CONTRACTS: statement_reading/confirm, observation/confirm|correct|reject,
evidence_kind/reject|correct, statement_reading/correct on "<evidence_id>:form" for a typed statement). A decision
on a row or a claim keeps the values it was made on (old_value_json): if the file is read again and gives other
values, the decision is not used and a SOURCES_DISAGREE check says so. The reading itself is never changed; the
trail uses the rows as decided. Decisions that change the numbers raise the revision.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from sakshya_trail import claims, log, read
from sakshya_trail.common import make_check, now_ist, officer
from sakshya_trail.contracts import (
    Actor,
    CheckCode,
    CheckStage,
    Decision,
    DecisionAction,
    DecisionTargetType,
    EvidenceKind,
    KindBy,
    Observation,
    ObservationKind,
    Severity,
)
from sakshya_trail.fmt import fmt_rs, fmt_when
from sakshya_trail.intake import IMAGE_SUFFIXES

ROW_FIELDS = ("utr", "amount_paise", "ts")           # what the officer may correct on a statement or report row
STATEMENT_KEYS = ("owner_acct", "bank", "period_start", "period_end", "opening_balance_paise",
                  "closing_balance_paise", "row_count")
ACTIONS = {"confirm": DecisionAction.confirm, "correct": DecisionAction.correct, "reject": DecisionAction.reject}
TYPED_KEYS = ("account", "bank", "holder", "opening_balance_paise", "rows")
TYPED_ROW_KEYS = ("ts", "narration", "utr", "debit_paise", "credit_paise", "balance_paise", "page")


@dataclass
class Item:
    """One thing the officer checks: a statement as read, or a payment read from a picture."""
    kind: str                     # "statement" | "claim"
    target_id: str                # statement_id | obs_id
    evidence_id: str
    file: str
    state: str                    # to_check | confirmed | corrected | rejected | changed (confirmed, then read anew)
    decision: Decision | None = None
    screenshot: bool = False      # a payment read from a file kept as a screenshot (a picture, or a PDF drawn as one)

    @property
    def picture(self) -> bool:
        """Read from a picture (a screenshot, whatever its file type): only these must be confirmed before the trail
        opens. Statements, the trail report and complaints are read from their own rows and are only looked over
        (leader, 22 Dec); one read by OCR from a photo of it is a picture too."""
        return self.screenshot or Path(self.file).suffix.lower() in IMAGE_SUFFIXES

    @property
    def is_open(self) -> bool:
        return self.picture and self.state in ("to_check", "changed")


@dataclass
class Status:
    items: list[Item] = field(default_factory=list)

    @property
    def open(self) -> int:
        return sum(i.is_open for i in self.items)

    @property
    def done(self) -> bool:
        return self.open == 0


def _next_id(store) -> str:
    return f"D{len(store.decisions()) + 1:03d}"


def _decide(store, target_type, target_id: str, action, *, old=None, new=None, note: str = "", by: str,
            bump: bool) -> Decision:
    d = Decision(decision_id=_next_id(store), case_id=store.case_id, revision=store.revision(),
                 target_type=target_type, target_id=target_id, action=action, old_value_json=old,
                 new_value_json=new, note=note, decided_at=now_ist(), decided_by=officer(by))
    store.add_decision(d)
    if bump:
        store.bump()
    return d


def removed(store) -> set[str]:
    return {tid for (tt, tid), d in store.latest_decisions().items()
            if tt == DecisionTargetType.evidence_kind.value and d.action == DecisionAction.reject}


def statements_in_use(store) -> list:
    """The statements the trail and the split may use: not from a file the officer removed (its rows are left out
    already; its balances and period must not make an account "exact" either)."""
    gone = removed(store)
    have = {e.evidence_id for e in store.all("evidence")}
    return [s for s in store.all("statements") if s.evidence_id in have and s.evidence_id not in gone]


def _statement_value(st, sha256: str) -> dict:
    v = st.model_dump(mode="json", include=set(STATEMENT_KEYS))
    return {"sha256": sha256, **v}


def status(store) -> Status:
    gone = removed(store)
    latest = store.latest_decisions()
    evidence = {e.evidence_id: e for e in store.all("evidence")}
    items: list[Item] = []
    for st in store.all("statements"):
        ev = evidence.get(st.evidence_id)
        if ev is None or ev.evidence_id in gone:
            continue
        if st.layout == read.TYPED_LAYOUT:                  # typed by the officer: checked as it was typed
            d = latest.get((DecisionTargetType.statement_reading.value, f"{ev.evidence_id}:form"))
            items.append(Item("statement", st.statement_id, ev.evidence_id, ev.file, "confirmed", d))
            continue
        d = latest.get((DecisionTargetType.statement_reading.value, st.statement_id))
        if d is None or d.action != DecisionAction.confirm:
            state = "to_check"
        else:
            state = "confirmed" if d.new_value_json == _statement_value(st, ev.sha256) else "changed"
        items.append(Item("statement", st.statement_id, ev.evidence_id, ev.file, state, d))
    for o in store.all("observations"):
        if o.kind != ObservationKind.claim or o.source.evidence_id in gone:
            continue
        d = latest.get((DecisionTargetType.observation.value, o.obs_id))
        if d is None:
            state = "to_check"
        elif not claims.same_reading(o, d.old_value_json):
            state = "changed"
        else:
            state = {DecisionAction.correct: "corrected", DecisionAction.reject: "rejected"}.get(d.action,
                                                                                                "confirmed")
        ev = evidence.get(o.source.evidence_id)
        items.append(Item("claim", o.obs_id, o.source.evidence_id, o.source.file, state, d,
                          screenshot=ev is not None and ev.kind == EvidenceKind.screenshot))
    order = {e: n for n, e in enumerate(evidence)}
    items.sort(key=lambda i: (order.get(i.evidence_id, 0), i.target_id))
    return Status(items)


def confirm_statements(store, by: str, statement_ids: list[str] | None = None) -> int:
    """Confirm each statement still to check (or read anew since it was confirmed). Returns how many."""
    by = officer(by)
    evidence = {e.evidence_id: e for e in store.all("evidence")}
    todo = [i for i in status(store).items if i.kind == "statement" and i.state in ("to_check", "changed")
            and (statement_ids is None or i.target_id in statement_ids)]
    for i in todo:
        st = store.get("statements", i.target_id)
        _decide(store, DecisionTargetType.statement_reading, i.target_id, DecisionAction.confirm,
                new=_statement_value(st, evidence[i.evidence_id].sha256), note="statement checked as read", by=by,
                bump=False)
    if todo:
        log.record(store.case_id, store.revision(), "decision", "confirm_readings",
                   f"{by} confirmed {len(todo)} statement(s) as read: "
                   + ", ".join(i.file for i in todo) + ".",
                   counts=(len(todo), len(todo), 0, 0), actor=Actor.officer, runs_dir=store.runs_dir)
    return len(todo)


def decide_claim(store, obs_id: str, action: str, by: str, value: dict | None = None, note: str = "") -> Decision:
    """confirm | correct (value: utr, amount_paise, ts, payer, payee) | reject a payment read from a picture."""
    o = store.get("observations", obs_id)
    if o is None or o.kind != ObservationKind.claim:
        raise ValueError(f"{obs_id} is not a payment read from a picture")
    if action == "correct":
        bad = sorted(set(value or {}) - set(claims.FORM_FIELDS))
        if bad or not value:
            raise ValueError(f"{', '.join(bad) or 'nothing'}: cannot be corrected on a picture's payment")
    d = _decide(store, DecisionTargetType.observation, obs_id, ACTIONS[action], old=claims.claim_seen(o),
                new=value if action == "correct" else None, note=note, by=by, bump=action != "confirm")
    log.record(store.case_id, store.revision(), "decision", f"claim_{action}",
               f"{by}: {action} the payment read from {o.source.file} ({obs_id})" + (f": {note}" if note else "")
               + ".", counts=(1, 1, 0, 0), actor=Actor.officer, runs_dir=store.runs_dir)
    return d


def type_payment(store, evidence_id: str, value: dict, by: str, note: str = "", add: bool = False) -> Decision:
    """The payment shown in a picture no engine could read, as the officer typed it (claims.current uses it).
    add: one more payment from the file (a complaint listing payments the app could not read), kept as a decision
    of its own ("<evidence_id>:form:<n>"); without it, typing again replaces the file's typed payment."""
    bad = sorted(set(value) - set(claims.FORM_FIELDS) - {"ack"})
    if bad:
        raise ValueError(f"{', '.join(bad)}: not a field of the payment form")
    target = f"{evidence_id}:form"
    if add:
        taken = [int(tid.rsplit(":", 1)[1]) for tt, tid in store.latest_decisions()
                 if tt == DecisionTargetType.observation.value and tid.startswith(f"{evidence_id}:form:")
                 and tid.rsplit(":", 1)[1].isdigit()]
        target = f"{evidence_id}:form:{max(taken, default=0) + 1}"
    d = _decide(store, DecisionTargetType.observation, target, DecisionAction.correct, new=value,
                note=note or "typed from the picture", by=by, bump=True)
    log.record(store.case_id, store.revision(), "decision", "claim_typed",
               f"{by} typed the payment shown in {evidence_id} ({', '.join(sorted(value))}).", counts=(1, 1, 0, 0),
               actor=Actor.officer, runs_dir=store.runs_dir)
    return d


def _row_seen(o: Observation) -> dict:
    """The row as the officer saw it when deciding: a decision applies to this reading only."""
    return {"utr": o.utr, "amount_paise": o.amount_paise, "ts": o.ts.isoformat() if o.ts else None,
            "direction": o.direction.value if o.direction else None, "counterparty_acct": o.counterparty_acct,
            "counterparty_upi": o.counterparty_upi, "counterparty_raw": o.counterparty_raw,
            "status": o.status.value}


def _checked_values(values: dict) -> dict:
    """A row keeps an amount and a time: clearing either would drop the payment from the trail without saying so
    (leaving a row out is reject_row)."""
    out = {}
    for k, v in values.items():
        if k == "amount_paise":
            if type(v) is not int or v <= 0:
                raise ValueError("the amount must be a whole number of paise above zero")
        elif k == "ts":
            if not isinstance(v, str) or claims.parse_when(v) is None:
                raise ValueError("the time must be a date and time (to leave the row out, reject it instead)")
        elif k == "utr":
            v = str(v).strip() or None if v is not None else None
        out[k] = v
    return out


def _row(store, obs_id: str) -> Observation:
    o = store.get("observations", obs_id)
    if o is None or o.kind == ObservationKind.claim:
        raise ValueError(f"{obs_id} is not a statement or trail-report row")
    return o


def correct_row(store, obs_id: str, values: dict, by: str, note: str = "") -> Decision:
    bad = sorted(set(values) - set(ROW_FIELDS))
    if bad or not values:
        raise ValueError(f"{', '.join(bad) or 'nothing'}: cannot be corrected (only the UTR, amount and time can)")
    o = _row(store, obs_id)
    values = _checked_values(values)
    before = store.latest_decisions().get((DecisionTargetType.observation.value, obs_id))
    if (before is not None and before.action == DecisionAction.correct and isinstance(before.new_value_json, dict)
            and _same_row(o, before.old_value_json)):
        values = {**before.new_value_json, **values}       # a second correction keeps the first (latest one wins)
    d = _decide(store, DecisionTargetType.observation, obs_id, DecisionAction.correct, old=_row_seen(o), new=values,
                note=note, by=by, bump=True)
    log.record(store.case_id, store.revision(), "decision", "row_correct",
               f"{by} corrected {', '.join(sorted(values))} of {o.source.file} row {o.source.row} ({obs_id})"
               + (f": {note}" if note else "") + ".", counts=(1, 1, 0, 0), actor=Actor.officer,
               runs_dir=store.runs_dir)
    return d


def reject_row(store, obs_id: str, by: str, note: str = "") -> Decision:
    o = _row(store, obs_id)
    d = _decide(store, DecisionTargetType.observation, obs_id, DecisionAction.reject, old=_row_seen(o), note=note,
                by=by, bump=True)
    log.record(store.case_id, store.revision(), "decision", "row_reject",
               f"{by} left {o.source.file} row {o.source.row} ({obs_id}) out of the trail"
               + (f": {note}" if note else "") + ".", counts=(1, 0, 1, 0), actor=Actor.officer,
               runs_dir=store.runs_dir)
    return d


def remove_file(store, evidence_id: str, by: str, note: str = "") -> Decision:
    """A file added by mistake: out of the case from now on; its copy and hash stay on record."""
    ev = store.get("evidence", evidence_id)
    if ev is None:
        raise ValueError(f"{evidence_id} is not a file of this case")
    d = _decide(store, DecisionTargetType.evidence_kind, evidence_id, DecisionAction.reject,
                old={"kind": ev.kind.value if ev.kind else None}, note=note or "removed by the officer", by=by,
                bump=True)
    log.record(store.case_id, store.revision(), "decision", "remove_file",
               f"{by} took {ev.file} ({evidence_id}, sha256 {ev.sha256[:12]}) out of the case"
               + (f": {note}" if note else "") + "; its copy is kept on record.", counts=(1, 0, 1, 0),
               files=[(ev.evidence_id, ev.sha256)], actor=Actor.officer, runs_dir=store.runs_dir)
    return d


def set_kind(store, evidence_id: str, kind: str, by: str, note: str = "") -> Decision:
    """What a file is, as the officer says (a scanned page no engine could read, a layout the sorter does not know).
    Sorting never changes it again; read the case again afterwards (pipeline.reread)."""
    ev = store.get("evidence", evidence_id)
    if ev is None:
        raise ValueError(f"{evidence_id} is not a file of this case")
    if evidence_id in removed(store):
        raise ValueError(f"{ev.file} was taken out of the case; add it again to use it")
    try:
        new = EvidenceKind(kind)
    except ValueError:
        raise ValueError(f"{kind!r} is not a kind of file") from None
    d = _decide(store, DecisionTargetType.evidence_kind, evidence_id, DecisionAction.correct,
                old={"kind": ev.kind.value if ev.kind else None}, new={"kind": new.value},
                note=note or "kind set by the officer", by=by, bump=True)
    store.put("evidence", evidence_id, ev.model_copy(update={"kind": new, "kind_conf": 1.0, "kind_by": KindBy.officer}))
    store.delete("checks", f"sort-unsure-{evidence_id}")
    log.record(store.case_id, store.revision(), "decision", "set_kind",
               f"{d.decided_by} set {ev.file} ({evidence_id}) as {new.value.replace('_', ' ')}"
               + (f": {note}" if note else "") + ".", counts=(1, 1, 0, 0),
               files=[(ev.evidence_id, ev.sha256)], actor=Actor.officer, runs_dir=store.runs_dir)
    return d


def _paise_or_none(value, what: str):
    if value is None:
        return None
    if type(value) is not int:
        raise ValueError(f"{what} must be in whole paise")
    return value


def typed_value(value: dict) -> dict:
    """A typed statement as kept in the decision: the account, bank, holder, opening balance and rows, each row with
    an IST time, a debit or a credit above zero, and its balance, UTR, narration and page when given."""
    if not isinstance(value, dict):
        raise ValueError("the statement form is empty")
    extra = sorted(set(value) - set(TYPED_KEYS))
    if extra:
        raise ValueError(f"{', '.join(extra)}: not a field of the statement form")
    account = read.account_text(value.get("account"))
    if not account or not read._ACCOUNT_LIKE.fullmatch(account) or read.is_masked(account):
        raise ValueError("the account number is needed (in full, as printed)")
    rows = value.get("rows")
    if not isinstance(rows, list) or not rows:
        raise ValueError("at least one row is needed")
    out_rows = []
    for n, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError(f"row {n} is empty")
        extra = sorted(set(row) - set(TYPED_ROW_KEYS))
        if extra:
            raise ValueError(f"row {n}: {', '.join(extra)} is not a column of the form")
        debit = _paise_or_none(row.get("debit_paise"), f"row {n}: the debit")
        credit = _paise_or_none(row.get("credit_paise"), f"row {n}: the credit")
        if (debit is None) == (credit is None) or (debit if debit is not None else credit) <= 0:
            raise ValueError(f"row {n}: give a debit or a credit (one of them, above zero)")
        when = claims.parse_when(row.get("ts")) if isinstance(row.get("ts"), str) else None
        if when is None:
            raise ValueError(f"row {n}: the time must be a date and time")
        page = row.get("page")
        if page is not None and (type(page) is not int or page < 1):
            raise ValueError(f"row {n}: the page must be a number from 1")
        out_rows.append({"ts": when.isoformat(), "narration": str(row.get("narration") or "").strip() or None,
                         "utr": str(row.get("utr") or "").strip() or None, "debit_paise": debit,
                         "credit_paise": credit,
                         "balance_paise": _paise_or_none(row.get("balance_paise"), f"row {n}: the balance"),
                         "page": page})
    return {"account": account, "bank": str(value.get("bank") or "").strip() or None,
            "holder": str(value.get("holder") or "").strip() or None,
            "opening_balance_paise": _paise_or_none(value.get("opening_balance_paise"), "the opening balance"),
            "rows": out_rows}


def type_statement(store, evidence_id: str, value: dict, by: str, note: str = "") -> Decision:
    """The officer's typing of a statement no reader could read (a scanned page with no OCR engine): from now on
    it is how the file is read (read.typed_statement). Read the case again afterwards (pipeline.reread)."""
    ev = store.get("evidence", evidence_id)
    if ev is None:
        raise ValueError(f"{evidence_id} is not a file of this case")
    if evidence_id in removed(store):
        raise ValueError(f"{ev.file} was taken out of the case; add it again to use it")
    clean = typed_value(value)
    officer(by)
    d = _decide(store, DecisionTargetType.statement_reading, f"{evidence_id}:form", DecisionAction.correct,
                new=clean, note=note or "typed from the file", by=by, bump=True)
    log.record(store.case_id, store.revision(), "decision", "statement_typed",
               f"{d.decided_by} typed the statement of account {clean['account']} from {ev.file} ({evidence_id}): "
               f"{len(clean['rows'])} row(s).", counts=(len(clean["rows"]), len(clean["rows"]), 0, 0),
               files=[(ev.evidence_id, ev.sha256)], actor=Actor.officer, runs_dir=store.runs_dir)
    return d


def _same_row(o: Observation, old) -> bool:
    if not isinstance(old, dict):
        return True
    return all(old[k] == v for k, v in _row_seen(o).items() if k in old)


def rows_as_decided(store) -> tuple[list[Observation], list[tuple[Observation, Decision]]]:
    """(observations, outdated). Statement and trail-report rows with the officer's corrections; rejected rows and
    rows of removed files are left out; claims stay as read (claims.current applies the officer's decisions on
    them, and the trail does not use claims). outdated: decisions made on another reading, not applied."""
    gone = removed(store)
    latest = store.latest_decisions()
    out, outdated = [], []
    for o in store.all("observations"):
        if o.source.evidence_id in gone:
            continue
        d = latest.get((DecisionTargetType.observation.value, o.obs_id)) if o.kind != ObservationKind.claim else None
        if d is None:
            out.append(o)
        elif not _same_row(o, d.old_value_json):
            outdated.append((o, d))
            out.append(o)
        elif d.action == DecisionAction.reject:
            continue
        elif d.action == DecisionAction.correct and isinstance(d.new_value_json, dict):
            out.append(claims.corrected(o, {k: v for k, v in d.new_value_json.items() if k in ROW_FIELDS}))
        else:
            out.append(o.model_copy(update={"confirmed_by_officer": True}))
    return out, outdated


def outdated_checks(store, outdated: list[tuple[Observation, Decision]]) -> list:
    """SOURCES_DISAGREE for each row decision made on another reading of its file (group "review")."""
    revision = store.revision()

    def seen(v: dict) -> str:
        party = v.get("counterparty_acct") or v.get("counterparty_upi") or v.get("counterparty_raw")
        parts = [v.get("direction") or "",
                 f"UTR {v['utr']}" if v.get("utr") else "",
                 fmt_rs(v["amount_paise"]) if v.get("amount_paise") is not None else "",
                 fmt_when(claims.parse_when(v["ts"])) if v.get("ts") and claims.parse_when(v["ts"]) else "",
                 f"other party {party}" if party else "",
                 f"status {v['status']}" if v.get("status") not in (None, "ok") else ""]
        return ", ".join(p for p in parts if p) or "no UTR, amount or time"

    checks = []
    for n, (o, d) in enumerate(outdated, 1):
        now = _row_seen(o)
        checks.append(make_check(
            f"review-{n:03d}", store.case_id, revision, CheckStage.reading, CheckCode.SOURCES_DISAGREE,
            Severity.warn,
            f"{o.source.file} row {o.source.row}: decision {d.decision_id} ({d.action.value}) was made when the row "
            f"read {seen(d.old_value_json)}; it now reads {seen(now)}. The decision is not used.",
            "the file was read again (a corrected file, or a newer reader) and gave other values",
            "Open the row and decide again.", expected=d.old_value_json, observed=now, obs_ids=[o.obs_id],
            sources=[o.source]))
    store.replace("checks", [(k.check_id, k) for k in checks], group="review")
    return checks
