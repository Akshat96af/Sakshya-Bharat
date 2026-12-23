"""The case as the screens see it, read from the case's store once per screen run, and the step states.

The app works out no result of its own: every number comes from the engine (pipeline, review, approve, act,
claims). One store per case lives on (code/data/runs/<case_id>.sqlite), so the revision continues across visits.
SAKSHYA_CASES and SAKSHYA_RUNS point the app at other folders (the screen tests use copies).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from functools import cached_property
from pathlib import Path

from sakshya_trail import act, approve, drafts, formats, intake, log, pipeline, review
from sakshya_trail import store as store_mod
from sakshya_trail.common import plural
from sakshya_trail.contracts import (
    CaseMeta,
    CheckCode,
    DraftStatus,
    EvidenceKind,
    EvidenceStatus,
    HoldCandidateStatus,
    Rule,
    Severity,
    case_title,
)
from sakshya_trail.store import Store

CODE = Path(__file__).resolve().parents[1]
STEPS = (("files", "Files"), ("readings", "Readings"), ("trail", "Money trail"), ("split", "Split"),
         ("approve", "Approve"), ("papers", "Papers"))
UPLOADS = "uploads"
MAX_UPLOAD = 50 * 1024 * 1024                # the same as server.maxUploadSize in code/.streamlit/config.toml
NAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')    # not allowed in a Windows file name (':' would be a stream)
DEVICE_NAMES = {"CON", "PRN", "AUX", "NUL", *(f"COM{n}" for n in range(1, 10)), *(f"LPT{n}" for n in range(1, 10))}
READ_KINDS = (EvidenceKind.statement, EvidenceKind.trail_report, EvidenceKind.screenshot, EvidenceKind.ncrp_complaint)
FILE_PROBLEMS = (CheckCode.FILE_UNREADABLE, CheckCode.UNKNOWN_LAYOUT, CheckCode.HASH_CHANGED,
                 CheckCode.PASSWORD_PENDING)


def cases_dir() -> Path:
    return Path(os.environ.get("SAKSHYA_CASES") or CODE / "data" / "cases")


def runs_dir() -> Path:
    return Path(os.environ.get("SAKSHYA_RUNS") or store_mod.RUNS_DIR)


def removed_dir() -> Path:
    """Where a removed case goes (code/data/removed_cases beside the cases folder, or SAKSHYA_REMOVED): the website
    never reads it, git ignores it, and Reset never cleans it up."""
    return Path(os.environ.get("SAKSHYA_REMOVED") or cases_dir().parent / "removed_cases")


def remove_case(case_id: str, by: str, reason: str = "") -> Path:
    """Take a case off the Cases page (uv, 23 Dec): its folder and all its work (copies, readings, decisions, log)
    move to removed_dir()/<case>_<time>/ as case/ and runs/, with removed.json saying who, when, why and from where.
    Nothing is deleted: moving the case/ folder back into the cases folder brings the case back (not started). Its
    lines in the cross-case index go, so no other case links to it. Returns the folder it went to."""
    from sakshya_trail import crosscase

    root = cases_dir().resolve()
    src = cases_dir() / str(case_id or "")
    if (not case_id or not re.fullmatch(r"[A-Za-z0-9_.-]+", case_id) or case_id.startswith(".")
            or not src.is_dir() or src.resolve().parent != root):
        raise ValueError(f"there is no case {case_id} on the Cases page")
    runs = runs_dir()
    rev = 0
    if (runs / f"{case_id}.sqlite").is_file():
        with Store(case_id, runs) as st:             # never open_store: that would read the case
            rev = st.revision()
    who = by.strip() or "The officer (name not given)"
    log.record(case_id, rev, "intake", "remove_case",
               f"{who} removed case {case_id} from the Cases page" + (f": {reason.strip()}" if reason.strip() else "")
               + ". Its folder and work were moved to the removed cases folder; nothing was deleted.",
               actor="officer", runs_dir=runs)
    dest = removed_dir() / f"{case_id}_{datetime.now():%Y%m%d-%H%M%S}"
    (dest / "runs").mkdir(parents=True)
    shutil.move(str(src), str(dest / "case"))
    for p in [runs / case_id, *runs.glob(f"{case_id}.sqlite*")]:
        if p.exists():
            shutil.move(str(p), str(dest / "runs" / p.name))
    (dest / "removed.json").write_text(json.dumps(
        {"case_id": case_id, "removed_by": who, "at": datetime.now().isoformat(timespec="seconds"),
         "reason": reason.strip(), "from": str(src), "work_from": str(runs),
         "to_bring_back": f"move case/ back into {cases_dir()} as {case_id}"}, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8")
    crosscase.forget(runs, case_id)
    return dest


def list_cases() -> list[CaseMeta]:
    """Every case folder with a valid case_meta.json whose case id is the folder name (#38)."""
    return scan_cases()[0]


def scan_cases() -> tuple[list[CaseMeta], list[tuple[str, str]]]:
    """(cases that open, [(folder, why it cannot be opened)]): a folder is never left out without a reason."""
    out, skipped = [], []
    root = cases_dir()
    if not root.is_dir():
        return out, skipped
    for d in sorted(p for p in root.iterdir() if p.is_dir()):
        f = d / "case_meta.json"
        if not f.is_file():
            skipped.append((d.name, "it has no case_meta.json"))
            continue
        try:
            meta = CaseMeta.model_validate_json(f.read_text(encoding="utf-8"))
            store_mod.case_dir(meta.case_id, runs_dir())
        except ValueError as e:
            first = str(e).strip().splitlines()
            skipped.append((d.name, "its case_meta.json does not pass the contract: "
                            + " ".join(first[1:3] if len(first) > 2 else first)[:200]))
            continue
        except OSError as e:
            skipped.append((d.name, f"its case_meta.json cannot be read ({type(e).__name__}: {e})"))
            continue
        if meta.case_id == d.name:
            out.append(meta)
        else:
            skipped.append((d.name, f"its case_meta.json names case {meta.case_id}, not the folder name"))
    return out, skipped


def title(meta: CaseMeta) -> str:
    return case_title(meta)


def picker_name(meta: CaseMeta) -> str:
    """The case picker's label, FIR number first, so cut names still tell cases apart (feedback A10):
    "FIR 0101/2026 · UPI fraud, two victims, three mule accounts, Dehradun"."""
    fir = f"FIR {meta.fir_no}/{meta.fir_year}"
    rest = (meta.display_name or meta.police_station).replace(f", {fir}", "").replace(fir, "").strip(" ,")
    return f"{fir} · {rest}" if rest else fir


TABLE_KEYS = ("files-table", "trail-table")        # and rows-<evidence id> on Readings, files-table-<order> on Files


def clear_selections(state) -> None:
    """Forget every table's ticked row: they are kept by row number, so on another case they would tick another
    file (uv's test, 21 Dec)."""
    for k in [k for k in state if k in TABLE_KEYS or str(k).startswith(("rows-", "files-table-"))]:
        del state[k]


def first_open(case_id: str) -> tuple[bool, int]:
    """(the case has never been read on this PC, how many pictures its folder holds): the pictures are what take
    time on a first open (OCR)."""
    try:
        with Store(case_id, runs_dir()) as s:
            if s.all("evidence"):
                return False, 0
    except Exception:  # noqa: BLE001 - open_store will raise it with the error panel
        return True, 0
    folder = cases_dir() / case_id
    return True, sum(1 for p in pipeline.case_files(folder) if p.suffix.lower() in intake.IMAGE_SUFFIXES)


def opening_message(title: str, first: bool, pictures: int) -> str:
    if not first:
        return f"Opening {title}…"
    with_pictures = f", with {pictures} picture{'s' if pictures != 1 else ''}" if pictures else ""
    return (f"Opening {title}: copying, hashing and reading its files{with_pictures} (first time only; later visits "
            "open at once)…")


def open_store(case_id: str) -> Store:
    """The case's store; on the first visit the case folder is taken in and read (pipeline.run_folder, which closes
    its store itself if taking the folder in fails)."""
    s = Store(case_id, runs_dir())
    try:
        if s.all("evidence"):
            return s
    except BaseException:
        s.close()
        raise
    s.close()
    store, _ = pipeline.run_folder(cases_dir() / case_id, runs_dir=runs_dir())
    return store


def uploads_dir(store: Store) -> Path:
    return store.workspace / UPLOADS


def all_files(store: Store) -> list[Path]:
    """The case folder's files and the files the officer added in the app, in path order."""
    up = uploads_dir(store)
    added = sorted(p for p in up.iterdir() if p.is_file()) if up.is_dir() else []
    return pipeline.case_files(cases_dir() / store.case_id) + added


def pending(store: Store) -> list[Path]:
    """Files whose bytes are not in the case yet: what "Read new files" will read. A file with the same bytes as
    one already in the case (under any name) is not pending: intake keeps the first copy and says so once."""
    have = {e.sha256 for e in store.all("evidence")}
    out = []
    for p in all_files(store):
        try:
            if intake.sha256_of(p) not in have:
                out.append(p)
        except OSError:
            out.append(p)
    return out


def safe_name(name: str) -> str:
    """The browser's file name made safe to save on Windows: its last part only, no drive, folder, stream or device
    name, characters Windows refuses replaced, at most 120 characters."""
    base = re.split(r"[\\/]", str(name or ""))[-1]
    base = NAME_CHARS.sub("_", base).strip(" .")
    if not base or base.split(".")[0].strip().upper() in DEVICE_NAMES:
        base = f"file_{base}" if base else "file"
    if len(base) > 120:
        p = Path(base)
        base = p.stem[: 120 - len(p.suffix)] + p.suffix
    return base


def save_upload(store: Store, name: str, data: bytes, by: str = "") -> tuple[Path | None, str]:
    """Keep a file the officer added (in the case's runs folder, never in the case folder itself). Returns (path,
    what happened): "saved"; or not saved because its type is not one a case takes (formats.refusal's reason: a
    video, a RAR...), or the same bytes are in the case already (named) or were added and wait to be read. A ZIP or
    an email is kept whole and taken apart when it is read (intake), like one in the case folder. A different file
    with the same name gets a numbered name. Too large: ValueError."""
    reason = formats.refusal(safe_name(name))
    if reason:
        return None, f"{safe_name(name)}: not added ({reason})"
    if len(data) > MAX_UPLOAD:
        raise ValueError(f"{safe_name(name)} is larger than {MAX_UPLOAD // 1024 // 1024} MB")
    digest = hashlib.sha256(data).hexdigest()
    known = next((e for e in store.all("evidence") if e.sha256 == digest), None)
    if known is not None:
        return None, f"{safe_name(name)} is already in the case as {known.evidence_id} ({known.file}); not added again"
    root = uploads_dir(store)
    root.mkdir(parents=True, exist_ok=True)
    root = root.resolve()
    base = Path(safe_name(name))
    stem, suffix = base.stem or "file", base.suffix
    for n in range(1, 500):
        target = root / (base.name if n == 1 else f"{stem} ({n}){suffix}")
        if target.resolve().parent != root:                # never outside the case's uploads folder
            raise ValueError(f"{base.name} is not a usable file name")
        try:
            with open(target, "xb") as f:                 # exclusive: two uploads never write one file
                f.write(data)
            # who added it: the Report's file list names the officer (uv, 22 Dec: the IO's transparency)
            log.record(store.case_id, store.revision(), "intake", "officer_added_file",
                       f"{by.strip() or 'The officer (name not given)'} added {target.name} (sha256 {digest}) "
                       "from this computer.", counts=(1, 1, 0, 0), actor="officer", runs_dir=store.runs_dir)
            return target, "saved"
        except FileExistsError:
            if target.read_bytes() == data:
                return target, f"{target.name} was added already and waits to be read"
    raise ValueError(f"too many files named {base.name}")


def read_new(store: Store) -> tuple[int, int]:
    """Read only what is new (U2-09), then work the trail and split out again. Returns (new, unchanged)."""
    files, todo = all_files(store), pending(store)
    if not todo:
        return 0, len(files)
    new, _ = pipeline.read_new(store, todo)
    if new:
        pipeline.recompute(store)
    return new, len(files) - len(todo)


@dataclass
class StepState:
    key: str
    name: str
    word: str
    hover: str
    blocked_by: str | None = None          # what to finish first, in words (K-3)
    go: str | None = None                  # the step where that is done


@dataclass
class View:
    meta: CaseMeta
    store: Store
    revision: int
    evidence: list
    removed: set
    statements: list
    observations: list
    transfers: list
    entities: dict
    victims: list
    checks: list
    splits: dict
    shares: dict
    notices: dict
    screens: list
    review: review.Status
    payments: list
    rule: Rule | None
    holds: list
    actions: dict
    log: list
    decisions: list
    pending: list
    drafts: list = field(default_factory=list)

    @cached_property
    def paper_extra(self) -> list[str]:
        """What the app knows makes the papers provisional besides the engine's reasons: files not read yet."""
        return [f"{plural(len(self.pending), 'new file')} in the case folder not read yet"] if self.pending else []

    @cached_property
    def papers(self) -> list:
        """The papers as they would be saved now (drafts.compose), worked out only when a screen asks."""
        return drafts.compose(self.store, self.meta, self.paper_extra)

    @cached_property
    def papers_outdated(self) -> bool | None:
        """None before any save; True when the papers would now read differently from the ones saved."""
        return drafts.outdated(self.store, self.meta, self.paper_extra, papers=self.papers) if self.drafts else None

    @property
    def serious(self) -> list:
        return [k for k in self.checks if k.severity == Severity.serious]

    @property
    def provisional(self) -> bool:
        return bool(self.serious)

    def ev(self, evidence_id: str):
        return next((e for e in self.evidence if e.evidence_id == evidence_id), None)

    def checks_for(self, evidence_id: str) -> list:
        return [k for k in self.checks if any(s.evidence_id == evidence_id for s in k.sources)]

    def file_word(self, e) -> str:
        """Removed; Not read (a problem, or a statement, report or picture that gave nothing); Unsure (sorting
        could not tell what it is: empty, damaged, a scan no OCR read, a layout the tool does not know; until the
        officer sets what it is); Read (it gave rows, a statement or a picture's reading); Kept (in the case with
        its hash; this kind is not read)."""
        if e.evidence_id in self.removed:
            return "Removed"
        # a file refused inside a ZIP or email (a video) is its own check; the container itself was opened
        codes = {k.code for k in self.checks_for(e.evidence_id) if not k.check_id.startswith(intake.INSIDE)}
        if e.status != EvidenceStatus.ok or codes & set(FILE_PROBLEMS):
            return "Not read"
        if CheckCode.FILE_KIND_UNSURE in codes:          # never quiet: an unsorted file looked like a kept KYC sheet
            return "Unsure"
        gave = (any(o.source.evidence_id == e.evidence_id for o in self.observations)
                or any(s.evidence_id == e.evidence_id for s in self.statements)
                or any(x.evidence_id == e.evidence_id for x in self.screens))
        if gave:
            return "Read"
        return "Not read" if e.kind in READ_KINDS else "Kept"

    def entity_name(self, entity_id: str) -> str:
        """Bank and account ending, or the holder or place: what an account is called in prose."""
        e = self.entities.get(entity_id)
        if entity_id.startswith("unknown:"):           # a row that names no other party (interest, a charge, cash):
            if e is not None and e.party_class.value == "victim" and e.names:
                return e.names[0]                      # unless the officer named its sender a victim (whois)
            return "No other party named"              # never the end of the row id (review B2)
        if e is None:
            return entity_id
        if e.party_class.value == "victim":
            return e.names[0] if e.names else entity_id
        if e.party_class.value == "cashout_point":
            return e.names[0].replace(" / ", ", ") if e.names else entity_id
        if e.accounts:                                   # a number: bank and its last four digits (full on hover)
            acct = e.accounts[0]
            return f"{e.bank or 'Bank not known'} …{acct[-4:]}" if len(acct) > 6 else f"{e.bank or ''} {acct}".strip()
        if e.upi_ids:                                    # a UPI ID is a name: shown whole
            return e.upi_ids[0]
        # no number at all (a report row with an empty account cell): a plain name, never an internal id (A11)
        if e.names:
            return f"{e.names[0]} (number not given)"
        return f"{e.bank} account, number not given" if e.bank else "Account, number not given"

    def statement_for(self, entity_id: str):
        e = self.entities.get(entity_id)
        accts = set(e.accounts) if e else {entity_id}
        return next((s for s in self.statements if s.owner_acct in accts), None)


def load(store: Store, meta: CaseMeta) -> View:
    splits = {r.value: store.all("account_splits", group=r.value) for r in Rule}
    notices = {r.value: store.all("next_notices", group=r.value) for r in Rule}
    transfers = store.all("transfers")
    entities = store.all("entities")
    rule = approve.chosen_rule(store)
    return View(
        meta=meta, store=store, revision=store.revision(), evidence=store.all("evidence"),
        removed=review.removed(store), statements=review.statements_in_use(store),
        observations=store.all("observations"),
        transfers=transfers, entities={e.entity_id: e for e in entities}, victims=store.all("victims"),
        checks=store.all("checks"), splits=splits,
        shares={r.value: store.all("victim_shares", group=r.value) for r in Rule}, notices=notices,
        screens=store.all("screen_readings"), review=review.status(store), payments=approve.victim_payments(store),
        rule=rule, holds=approve.hold_candidates(store),
        actions={r.value: act.rank(splits[r.value], notices[r.value], transfers, entities) for r in Rule},
        log=log.read(store.case_id, store.runs_dir), decisions=store.decisions(), pending=pending(store),
        drafts=store.all("drafts"))


def steps(v: View) -> list[StepState]:
    """Each step's status word, its meaning on hover, and what must be finished first (K-3)."""
    out = []
    live = [e for e in v.evidence if e.evidence_id not in v.removed]
    bad = [e for e in live if v.file_word(e) == "Not read"]
    unsure = [e for e in live if v.file_word(e) == "Unsure"]
    if not live:
        out.append(StepState("files", "Files", "To do", "Add the case files and read them."))
    elif v.pending:
        out.append(StepState("files", "Files", "To do", f"{plural(len(v.pending), 'new file')} waiting to be read."))
    elif bad or unsure:
        out.append(StepState("files", "Files", "Needs review", " ".join(
            ([f"{plural(len(bad), 'file')} gave no rows; see the checks."] if bad else [])
            + ([f"{plural(len(unsure), 'file')} could not be sorted; open each and set what it is."] if unsure
               else []))))
    else:
        out.append(StepState("files", "Files", "Done", f"{plural(len(live), 'file')} read."))

    files_first = None if live else ("1 Files: add and read the case files", "files")
    left = v.review.open
    if files_first:
        out.append(StepState("readings", "Readings", "Waiting", WORDS_WAIT, *files_first))
    elif left:
        out.append(StepState("readings", "Readings", "To do",
                             f"{plural(left, 'reading')} to check before the trail is used."))
    else:
        out.append(StepState("readings", "Readings", "Done", "Every reading is checked."))

    readings_first = files_first or (
        (f"2 Readings: {plural(left, 'reading')} still to check", "readings") if left else None)
    trail_serious = [k for k in v.serious if k.stage.value in ("reading", "trail")]
    if readings_first:
        out.append(StepState("trail", "Money trail", "Waiting", WORDS_WAIT, *readings_first))
    elif not v.transfers:
        out.append(StepState("trail", "Money trail", "To do", "No payment was found in the files read so far: add "
                                                              "a statement or the trail report."))
    elif trail_serious:
        out.append(StepState("trail", "Money trail", "Needs review",
                             f"{plural(len(trail_serious), 'serious check')} on the files or the trail."))
    else:
        out.append(StepState("trail", "Money trail", "Done", f"{plural(len(v.transfers), 'payment')} in the trail."))

    # 4 Approve: the victims' payments, then the holds. Holds need no rule: the amount is the same under both (uv,
    # 22 Dec), and sharing the money among victims is for the court, so the split is the last step, a recommendation.
    proposed = [p for p in v.payments if p.state in ("proposed", "changed")]
    readings_first = readings_first or (None if v.transfers else ("1 Files: a statement or the trail report",
                                                                  "files"))
    stale = [h for h in v.holds if h.status == HoldCandidateStatus.stale]
    open_ = [h for h in v.holds if h.status == HoldCandidateStatus.proposed]
    if readings_first:
        out.append(StepState("approve", "Approve", "Waiting", WORDS_WAIT, *readings_first))
    elif proposed:
        out.append(StepState("approve", "Approve", "To do", f"{plural(len(proposed), 'victim payment')} to confirm, "
                                                            "then the holds."))
    elif stale:
        out.append(StepState("approve", "Approve", "Needs review", f"{plural(len(stale), 'approval')} went stale."))
    elif open_:
        out.append(StepState("approve", "Approve", "To do", f"{plural(len(open_), 'hold')} to approve or reject."))
    else:
        out.append(StepState("approve", "Approve", "Done", "Every payment and hold is decided."))

    # 5 Report: always open (the files, hashes and log are there from the start); its papers need approved holds.
    approved = [h for h in v.holds if h.status == HoldCandidateStatus.approved]
    if not v.evidence:
        out.append(StepState("papers", "Report", "Waiting", WORDS_WAIT, "1 Files: add and read the case files",
                             "files"))
    elif not approved:
        out.append(StepState("papers", "Report", "To do", "The files and the log are ready; the report for the court "
                                                          "is drafted once a hold is approved in step 4."))
    elif not v.drafts:
        out.append(StepState("papers", "Report", "To do", "Read the report and the papers, then save them."))
    elif v.papers_outdated:
        out.append(StepState("papers", "Report", "Needs review", "The case changed after the papers were saved: "
                                                                 "save them again."))
    elif any(d.status == DraftStatus.provisional for d in v.drafts):
        out.append(StepState("papers", "Report", "Needs review", "The papers saved are provisional: the Report step "
                                                                 "says why."))
    else:
        out.append(StepState("papers", "Report", "Done", f"{plural(len(v.drafts), 'paper')} saved, as the case "
                                                         "stands now."))

    # 6 Recommendation: how the held money could be shared among the victims, for the court to decide.
    payments_first = (f"4 Approve: {plural(len(proposed), 'victim payment')} to confirm or exclude",
                      "approve") if proposed else None
    if readings_first or payments_first:
        out.append(StepState("split", "Recommendation", "Waiting", WORDS_WAIT, *(readings_first or payments_first)))
    elif v.rule is None:
        out.append(StepState("split", "Recommendation", "To do", "Optional: recommend how the held money is shared "
                                                                  "among the victims. The court decides."))
    else:
        out.append(StepState("split", "Recommendation", "Done", f"The {rule_name(v.rule)} rule is recommended to "
                                                                "the court."))
    return out


WORDS_WAIT = "An earlier step must be finished first."


def rule_name(rule) -> str:
    return {"sequence": "sequence", "pro_rata": "pro-rata"}[Rule(rule).value]


KIND_NAMES = {EvidenceKind.statement: "Statement", EvidenceKind.trail_report: "Trail report",
              EvidenceKind.screenshot: "Screenshot", EvidenceKind.ncrp_complaint: "NCRP complaint",
              EvidenceKind.chat: "Chat", EvidenceKind.kyc: "KYC", EvidenceKind.cdr: "Call records",
              EvidenceKind.ip_log: "IP log", EvidenceKind.other: "Other"}
