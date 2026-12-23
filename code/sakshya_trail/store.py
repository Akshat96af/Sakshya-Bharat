"""Per-case store: one SQLite file per case, code/data/runs/<case_id>.sqlite (gitignored; CONTRACTS).

Minimal by design (leader's session, phase 3): every record is kept as its contract JSON, one table row per
record, so the shapes stay exactly those of contracts.py. Every record is validated again when written and
when read back. Stages are recomputed in full on every change (D-22), so their outputs are replaced as a
whole; decisions are append-only (latest per target wins). The case workspace folder
code/data/runs/<case_id>/ holds the evidence copies and the process log.
"""

import re
import sqlite3
from pathlib import Path

from sakshya_trail.contracts import (
    AccountSplit,
    CaseMeta,
    Check,
    Contract,
    Decision,
    Draft,
    Entity,
    Evidence,
    HoldCandidate,
    NextNotice,
    Observation,
    ScreenReading,
    Statement,
    Transfer,
    Victim,
    VictimShare,
)

RUNS_DIR = Path(__file__).resolve().parents[1] / "data" / "runs"
_CASE_ID = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9_.-]{0,62}[A-Za-z0-9_-])?")
_DEVICE_NAMES = re.compile(r"(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?", re.I)


def case_dir(case_id: str, runs_dir: Path | str | None = None) -> Path:
    """The case's own folder inside the runs folder. A case id is a plain name (letters, digits, '_', '-', '.'),
    so it can never point outside the runs folder or at a device; anything else is refused (ValueError)."""
    if (not isinstance(case_id, str) or not _CASE_ID.fullmatch(case_id) or ".." in case_id
            or _DEVICE_NAMES.fullmatch(case_id)):
        raise ValueError(f"case id {case_id!r} is not allowed: use letters, digits, '_', '-' and '.' only "
                         "(up to 64 characters, not ending in '.')")
    runs = (Path(runs_dir) if runs_dir is not None else RUNS_DIR).resolve()
    folder = (runs / case_id).resolve()
    if folder.parent != runs:
        raise ValueError(f"case id {case_id!r} does not name a folder inside {runs}")
    return folder

KINDS: dict[str, type[Contract]] = {
    "case_meta": CaseMeta, "evidence": Evidence, "statements": Statement, "observations": Observation,
    "entities": Entity, "transfers": Transfer, "victims": Victim, "checks": Check,
    "account_splits": AccountSplit, "victim_shares": VictimShare, "next_notices": NextNotice,
    "screen_readings": ScreenReading, "hold_candidates": HoldCandidate, "drafts": Draft,      # v2.3
}


class Store:
    """The SQLite file of one case. Use as a context manager or call close()."""

    def __init__(self, case_id: str, runs_dir: Path | str | None = None):
        case_dir(case_id, runs_dir)                   # a plain name only: never a path out of the runs folder
        self.case_id = case_id
        self.runs_dir = Path(runs_dir) if runs_dir is not None else RUNS_DIR
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.path = self.runs_dir / f"{case_id}.sqlite"
        self.con = sqlite3.connect(self.path)
        with self.con:
            self.con.execute("CREATE TABLE IF NOT EXISTS cases (case_id TEXT PRIMARY KEY, revision INTEGER NOT NULL)")
            self.con.execute("CREATE TABLE IF NOT EXISTS records (kind TEXT NOT NULL, grp TEXT NOT NULL, "
                             "record_id TEXT NOT NULL, json TEXT NOT NULL, PRIMARY KEY (kind, record_id))")
            self.con.execute("CREATE TABLE IF NOT EXISTS decisions (seq INTEGER PRIMARY KEY, json TEXT NOT NULL)")
            self.con.execute("INSERT OR IGNORE INTO cases VALUES (?, 0)", (case_id,))

    @property
    def workspace(self) -> Path:
        return self.runs_dir / self.case_id

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self) -> None:
        self.con.close()

    # ------------------------------------------------------------ revision (+1 on every new file or correction)

    def revision(self) -> int:
        return self.con.execute("SELECT revision FROM cases WHERE case_id = ?", (self.case_id,)).fetchone()[0]

    def bump(self) -> int:
        with self.con:
            self.con.execute("UPDATE cases SET revision = revision + 1 WHERE case_id = ?", (self.case_id,))
        return self.revision()

    # ------------------------------------------------------------ records

    @staticmethod
    def _json(kind: str, record: Contract) -> str:
        cls = KINDS[kind]
        return cls.model_validate(record).model_dump_json()          # validated again before it is written

    def put(self, kind: str, record_id: str, record: Contract, group: str = "") -> None:
        """Add a record, or update it in place (it keeps its position in the order)."""
        with self.con:
            self.con.execute("INSERT INTO records VALUES (?, ?, ?, ?) ON CONFLICT (kind, record_id) "
                             "DO UPDATE SET grp = excluded.grp, json = excluded.json",
                             (kind, group, record_id, self._json(kind, record)))

    def put_many(self, kind: str, records: list[tuple[str, Contract]], group: str = "") -> None:
        """put() for many records in one transaction: a statement of thousands of rows is written in one commit,
        not one commit (and one wait on the disk) per row."""
        rows = [(kind, group, rid, self._json(kind, r)) for rid, r in records]
        with self.con:
            self.con.executemany("INSERT INTO records VALUES (?, ?, ?, ?) ON CONFLICT (kind, record_id) "
                                 "DO UPDATE SET grp = excluded.grp, json = excluded.json", rows)

    def delete(self, kind: str, record_id: str) -> None:
        with self.con:
            self.con.execute("DELETE FROM records WHERE kind = ? AND record_id = ?", (kind, record_id))

    def replace(self, kind: str, records: list[tuple[str, Contract]], group: str = "") -> None:
        """Replace every record of `kind` in `group` (a recomputed stage output) by `records`, in order."""
        rows = [(kind, group, rid, self._json(kind, r)) for rid, r in records]
        with self.con:
            self.con.execute("DELETE FROM records WHERE kind = ? AND grp = ?", (kind, group))
            self.con.executemany("INSERT INTO records VALUES (?, ?, ?, ?)", rows)

    def all(self, kind: str, group: str | None = None) -> list:
        """Records of a kind (in one group, or every group), in the order they were written."""
        cls = KINDS[kind]
        if group is None:
            rows = self.con.execute("SELECT json FROM records WHERE kind = ? ORDER BY rowid", (kind,))
        else:
            rows = self.con.execute("SELECT json FROM records WHERE kind = ? AND grp = ? ORDER BY rowid",
                                    (kind, group))
        return [cls.model_validate_json(j) for (j,) in rows]

    def get(self, kind: str, record_id: str):
        row = self.con.execute("SELECT json FROM records WHERE kind = ? AND record_id = ?",
                               (kind, record_id)).fetchone()
        return KINDS[kind].model_validate_json(row[0]) if row else None

    # ------------------------------------------------------------ decisions (append-only)

    def add_decision(self, decision: Decision) -> None:
        with self.con:
            self.con.execute("INSERT INTO decisions (json) VALUES (?)",
                             (Decision.model_validate(decision).model_dump_json(),))

    def decisions(self) -> list[Decision]:
        return [Decision.model_validate_json(j)
                for (j,) in self.con.execute("SELECT json FROM decisions ORDER BY seq")]

    def latest_decisions(self) -> dict[tuple[str, str], Decision]:
        """Latest decision per (target_type, target_id): the one that counts."""
        out: dict[tuple[str, str], Decision] = {}
        for d in self.decisions():
            out[(d.target_type.value, d.target_id)] = d
        return out
