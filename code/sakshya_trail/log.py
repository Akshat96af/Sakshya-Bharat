"""Process log: append-only, one JSON line per step, code/data/runs/<case_id>/process_log.jsonl (CONTRACTS).

The PC clock is used here only (never for money order). prev_hash is the optional hash chain; it is filled
from the previous line so the log is tamper-evident from the start. The number of lines and the hash of the
last line are also kept in the case's SQLite file (table log_anchor), so a changed last line or lines cut from
the end show as well. Before each new line is written the log is checked against that copy; a cut or change
found then is kept in the case file (table log_break), so writing more lines never makes a broken log look
intact again. The process report (report: a print-ready HTML page) is built from this log only.
"""

import hashlib
import html
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from pydantic import ValidationError

from sakshya_trail.contracts import IST, Counts, FileRef, ProcessLogEntry, Provenance, ProvenanceMethod
from sakshya_trail.store import case_dir


def _path(case_id: str, runs_dir: Path | str | None) -> Path:
    return case_dir(case_id, runs_dir) / "process_log.jsonl"


def _anchor_db(case_id: str, runs_dir: Path | str | None) -> Path:
    folder = case_dir(case_id, runs_dir)
    return folder.parent / f"{case_id}.sqlite"


def _sha(line: str) -> str:
    return hashlib.sha256(line.encode("utf-8")).hexdigest()


def _set_anchor(case_id: str, runs_dir, lines: int, last_hash: str) -> None:
    with closing(sqlite3.connect(_anchor_db(case_id, runs_dir))) as con, con:
        con.execute("CREATE TABLE IF NOT EXISTS log_anchor (id INTEGER PRIMARY KEY CHECK (id = 1), "
                    "lines INTEGER NOT NULL, last_hash TEXT NOT NULL)")
        con.execute("INSERT INTO log_anchor VALUES (1, ?, ?) ON CONFLICT (id) DO UPDATE SET lines = excluded.lines, "
                    "last_hash = excluded.last_hash", (lines, last_hash))


def _anchor(case_id: str, runs_dir) -> tuple[int, str] | None:
    db = _anchor_db(case_id, runs_dir)
    if not db.exists():
        return None
    with closing(sqlite3.connect(db)) as con:
        try:
            row = con.execute("SELECT lines, last_hash FROM log_anchor WHERE id = 1").fetchone()
        except sqlite3.OperationalError:              # no anchor table: nothing was logged with this file
            return None
    return (row[0], row[1]) if row else None


def _breaks(case_id: str, runs_dir) -> list[tuple[int, int | None, int]]:
    """Each break found before a line was written: (line about to be written, lines the case file had recorded,
    lines found in the log)."""
    db = _anchor_db(case_id, runs_dir)
    if not db.exists():
        return []
    with closing(sqlite3.connect(db)) as con:
        try:
            return con.execute("SELECT at_line, kept_lines, found_lines FROM log_break ORDER BY rowid").fetchall()
        except sqlite3.OperationalError:              # no break table: no break was ever found
            return []


def _keep_break(case_id: str, runs_dir, at_line: int, kept_lines: int | None, found_lines: int) -> None:
    with closing(sqlite3.connect(_anchor_db(case_id, runs_dir))) as con, con:
        con.execute("CREATE TABLE IF NOT EXISTS log_break (at_line INTEGER NOT NULL, kept_lines INTEGER, "
                    "found_lines INTEGER NOT NULL)")
        con.execute("INSERT INTO log_break VALUES (?, ?, ?)", (at_line, kept_lines, found_lines))


def read(case_id: str, runs_dir: Path | str | None = None) -> list[ProcessLogEntry]:
    p = _path(case_id, runs_dir)
    if not p.exists():
        return []
    return [ProcessLogEntry.model_validate_json(line) for line in p.read_text(encoding="utf-8").splitlines() if line]


def write(entry: ProcessLogEntry, runs_dir: Path | str | None = None) -> ProcessLogEntry:
    """Append one entry. seq and prev_hash are set here from the lines already written. If those lines no longer
    match the count and last hash kept in the case file (lines cut, changed or added outside the tool), the break
    is kept in the case file first, so the log stays reported as broken after this line is added."""
    p = _path(entry.case_id, runs_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    lines = p.read_bytes().decode("utf-8", errors="replace").splitlines() if p.exists() else []
    anchor = _anchor(entry.case_id, runs_dir)
    if anchor != ((len(lines), _sha(lines[-1])) if lines else None):
        _keep_break(entry.case_id, runs_dir, len(lines), anchor[0] if anchor else None, len(lines))
    prev = _sha(lines[-1]) if lines else None
    entry = entry.model_copy(update={"seq": len(lines), "prev_hash": prev})
    text = ProcessLogEntry.model_validate(entry).model_dump_json()
    with p.open("a", encoding="utf-8", newline="\n") as f:
        f.write(text + "\n")
    _set_anchor(entry.case_id, runs_dir, len(lines) + 1, _sha(text))
    return entry


def record(case_id: str, revision: int, step: str, action: str, plain_en: str, *, counts=(0, 0, 0, 0),
           files: list[tuple[str, str]] = (), duration_ms: int = 0, warnings: list[str] = (),
           actor: str = "system", provenance: Provenance | None = None,
           runs_dir: Path | str | None = None) -> ProcessLogEntry:
    """Build and append an entry. counts = (in, kept, dropped, unsure); files = [(evidence_id, sha256)]."""
    n_in, kept, dropped, unsure = counts
    entry = ProcessLogEntry(
        seq=0, ts=datetime.now(IST).replace(microsecond=0), case_id=case_id, revision=revision, step=step,
        actor=actor, action=action,
        counts=Counts.model_validate({"in": n_in, "kept": kept, "dropped": dropped, "unsure": unsure}),
        files=[FileRef(evidence_id=e, sha256=s) for e, s in files], duration_ms=duration_ms,
        warnings=list(warnings), plain_en=plain_en,
        provenance=provenance or Provenance(method=ProvenanceMethod.parser))
    return write(entry, runs_dir)


def chain_ok(case_id: str, runs_dir: Path | str | None = None) -> bool:
    """True when every line is a valid entry of this case numbered in order, each line's prev_hash is the
    sha256 of the line before it, and the line count and last line's hash are the ones kept in the case's
    SQLite file. A missing, cut, changed or unreadable log is False, and so is one found broken before a later
    line was written; a case that never logged is True."""
    if _breaks(case_id, runs_dir):
        return False
    p = _path(case_id, runs_dir)
    anchor = _anchor(case_id, runs_dir)
    if not p.exists():
        return anchor is None
    try:
        lines = p.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return False
    for i, line in enumerate(lines):
        try:
            entry = ProcessLogEntry.model_validate_json(line)
        except ValidationError:
            return False
        if entry.seq != i or entry.case_id != case_id or entry.prev_hash != (_sha(lines[i - 1]) if i else None):
            return False
    return anchor == (len(lines), _sha(lines[-1])) if lines else anchor is None


# ---------------------------------------------------------------- the process report

_CSS = """
@page { size: A4; margin: 16mm 15mm; }
* { box-sizing: border-box; }
html { background: #F5F4F0; }
body { margin: 0; color: #111827; font: 11pt/1.45 "Times New Roman", Times, serif; }
.sheet { background: #FFFFFF; width: 210mm; min-height: 297mm; margin: 14px auto; padding: 16mm 15mm;
         border: 1px solid #DDDAD2; }
h1 { font-size: 14pt; margin: 0 0 6pt; }
h2 { font-size: 12pt; margin: 16pt 0 6pt; }
p { margin: 0 0 8pt; }
.small { font-size: 9.5pt; }
.muted { color: #4B5563; }
.kicker { font-size: 8.5pt; letter-spacing: 0.08em; text-transform: uppercase; color: #374151; margin-bottom: 10pt; }
.chain { border-left: 3pt solid #1F2A44; padding: 2pt 0 2pt 9pt; margin: 8pt 0 12pt; font-size: 10pt; }
.chain.broken { border-left-color: #9B1C1C; }
.chain b { letter-spacing: 0.06em; text-transform: uppercase; font-size: 9pt; }
.chain.broken b { color: #9B1C1C; }
table { border-collapse: collapse; width: 100%; margin: 4pt 0 10pt; }
th, td { border: 0.6pt solid #9CA3AF; padding: 3pt 5pt; text-align: left; vertical-align: top; }
th { background: #F5F4F0; font-weight: bold; font-size: 9.5pt; }
td.n { text-align: right; white-space: nowrap; width: 2.2em; }
td.when { white-space: nowrap; width: 9.5em; }
.hash { font-family: Consolas, "Courier New", monospace; font-size: 8pt; word-break: break-all; color: #374151; }
.what { margin-top: 2pt; }
.warn { color: #8F5A00; }
thead { display: table-header-group; }
tr { page-break-inside: avoid; }
footer { margin-top: 16pt; padding-top: 6pt; border-top: 0.6pt solid #9CA3AF; font-size: 8.5pt; color: #374151; }
@media print {
  html { background: #FFFFFF; }
  .sheet { width: auto; min-height: 0; margin: 0; padding: 0; border: none; }
}
"""


def _when(ts: datetime) -> str:
    return ts.strftime("%d %b %Y, %H:%M:%S IST")


def _break_detail(case_id: str, runs_dir, lines_now: int) -> str:
    """What the case file says about the break, in words."""
    out = []
    anchor = _anchor(case_id, runs_dir)
    if anchor and anchor[0] != lines_now:
        out.append(f"The case file records {anchor[0]} line(s); the log has {lines_now} that can be read.")
    for at_line, kept, found in _breaks(case_id, runs_dir):
        if kept == found:
            out.append(f"Before line #{at_line} was written, the log's last line was not the one the case file "
                       "recorded.")
        else:
            out.append(f"Before line #{at_line} was written, the log had {found} line(s) where the case file "
                       f"recorded {kept if kept is not None else 'none'}.")
    return "".join(f"<br>{html.escape(x)}" for x in out)


def report(case_id: str, runs_dir: Path | str | None = None) -> str:
    """The process report: a print-ready HTML page built from this case's process log only. It shows whether the
    log's chain is intact, every file the log names with its sha256, what the officer decided, and every step in
    order (what happened, counts, warnings, files, how it was done) with each line's own sha256, so the chain can
    be checked by hand. Nothing in it comes from the clock: the same log gives the same page."""
    esc = html.escape
    p = _path(case_id, runs_dir)
    try:
        raw = p.read_text(encoding="utf-8").splitlines() if p.exists() else []
    except (OSError, UnicodeDecodeError):
        raw = []
    entries: list[tuple[ProcessLogEntry | None, str]] = []
    for line in (x for x in raw if x):
        try:
            entries.append((ProcessLogEntry.model_validate_json(line), _sha(line)))
        except ValidationError:
            entries.append((None, _sha(line)))
    good = [e for e, _ in entries if e is not None]
    title = f"Process report: {case_id}"
    head = (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{esc(title)}</title>'
            f"<style>{_CSS}</style></head><body><div class=\"sheet\">"
            '<div class="kicker">Built from the case\'s process log only</div>'
            f"<h1>{esc(title)}</h1>")
    intact = chain_ok(case_id, runs_dir)
    if not entries and intact:
        return head + "<p>No step of this case has been logged yet.</p></div></body></html>"
    by_officer = [e for e in good if e.actor.value == "officer"]
    parts = [head, f'<p class="small muted">{len(entries)} entries'
             + (f", from {esc(_when(good[0].ts))} to {esc(_when(good[-1].ts))}" if good else "")
             + f": {len(good) - len(by_officer)} by the tool, {len(by_officer)} by the officer. Each line of the log "
             "carries the sha256 of the line before it; the number of lines and the last line's sha256 are also kept "
             "in the case file.</p>"]
    if intact:
        parts.append('<p class="chain"><b>Chain intact</b><br>Every line is chained to the one before it, and the '
                     "line count and last line match the copy kept in the case file: nothing was changed or cut. Last "
                     f'line sha256 <span class="hash">{entries[-1][1]}</span></p>')
    else:
        parts.append('<p class="chain broken"><b>Chain broken</b><br>The log was changed, cut or added to outside '
                     "the tool after it was written. The entries are shown as they stand; do not rely on them without "
                     "the case file's own copy." + _break_detail(case_id, runs_dir, len(entries)) + "</p>")
    first_seen: dict[tuple[str, str], ProcessLogEntry] = {}
    for e in good:
        for f in e.files:
            first_seen.setdefault((f.evidence_id, f.sha256), e)
    parts.append("<h2>Files</h2>")
    if first_seen:
        parts.append('<table class="small"><thead><tr><th>File</th><th>sha256</th><th>First logged</th></tr></thead>'
                     "<tbody>")
        for (eid, sha), e in first_seen.items():
            parts.append(f"<tr><td>{esc(eid)}</td><td class=\"hash\">{esc(sha)}</td>"
                         f"<td class=\"when\">#{e.seq}, {esc(e.step)}<br>{esc(_when(e.ts))}</td></tr>")
        parts.append("</tbody></table>")
    else:
        parts.append('<p class="small">The log names no file.</p>')
    parts.append("<h2>What the officer decided</h2>")
    if by_officer:
        parts.append('<table><thead><tr><th>#</th><th>When</th><th>Decision</th></tr></thead><tbody>')
        for e in by_officer:
            parts.append(f'<tr><td class="n">{e.seq}</td><td class="when">{esc(_when(e.ts))}</td>'
                         f"<td>{esc(e.plain_en)}</td></tr>")
        parts.append("</tbody></table>")
    else:
        parts.append('<p class="small">The officer has not decided anything yet.</p>')
    parts.append('<h2>Every step, in order</h2><table class="small"><thead><tr><th>#</th><th>When</th><th>By</th>'
                 "<th>What happened</th></tr></thead><tbody>")
    for n, (e, line_hash) in enumerate(entries):
        if e is None:
            parts.append(f'<tr><td class="n">{n}</td><td class="when"></td><td></td><td>A line that is not a valid '
                         f'log entry.<div class="hash">line sha256 {line_hash}</div></td></tr>')
            continue
        c = e.counts
        how = e.provenance.method.value + (f", {e.provenance.model}" if e.provenance.model else "")
        detail = (f"{esc(e.step)}, {esc(e.action)}: in {c.in_}, kept {c.kept}, dropped {c.dropped}, unsure "
                  f"{c.unsure}; {e.duration_ms} ms; {esc(how)}")
        files = ", ".join(f"{esc(f.evidence_id)} {esc(f.sha256[:12])}" for f in e.files)
        parts.append(f'<tr><td class="n">{e.seq}</td><td class="when">{esc(_when(e.ts))}</td>'
                     f"<td>{'Officer' if e.actor.value == 'officer' else 'Tool'}</td><td>{esc(e.plain_en)}"
                     + "".join(f'<div class="warn">{esc(w)}</div>' for w in e.warnings)
                     + f'<div class="what muted">{detail}</div>'
                     + (f'<div class="muted">Files: {files}</div>' if files else "")
                     + f'<div class="hash">line sha256 {line_hash}</div></td></tr>')
    parts.append("</tbody></table>")
    last = good[-1] if good else None
    parts.append(f"<footer>Sakshya-Trail process report for case {esc(case_id)}, built from its process log "
                 + (f"as it stood at entry #{last.seq} ({esc(_when(last.ts))})" if last else "as it stands")
                 + ". The same log gives the same report.</footer></div></body></html>")
    return "".join(parts)
