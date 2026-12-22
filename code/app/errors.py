"""Errors the officer can act on: what went wrong, what kind of error it is, where it happened, why it may have
happened and what to do, with an error number that points to a saved report. No links to outside services.

    d = errors.diagnose(exc, step="Money trail")      plain facts about one error (no Streamlit needed)
    errors.show(d)                                    the panel in the app
    errors.inline(exc, "The file cannot be shown")    one short line for small places (previews)

Each error is saved in full (time, step, the traceback) to code/data/runs/errors/<error number>.txt, which never
leaves the machine; the panel names that file so the report can be read or handed over.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import traceback
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

CODE = Path(__file__).resolve().parents[1]


@dataclass
class Diagnosis:
    kind: str                      # a short plain name for the kind of error
    what: str                      # what happened, in one line (the error's own message, trimmed)
    where: str                     # the program line it happened at: file:line in function
    step: str                      # the app step that was open
    likely: list[str] = field(default_factory=list)   # why it may have happened, most likely first
    todo: list[str] = field(default_factory=list)     # what the officer can do
    error_id: str = ""
    report: str = ""               # path of the saved report
    technical: str = ""            # the traceback


# kind of error -> (plain name, likely causes, what to do); the first entry whose type matches is used
_KINDS: list[tuple[tuple[type, ...], str, list[str], list[str]]] = [
    ((PermissionError,), "The file or folder could not be opened (permission)",
     ["The file is open in another program, such as Excel, which locks it on Windows.",
      "The folder is read-only, or Windows does not allow this user to write there."],
     ["Close the file in Excel or any other program, then open the step again.",
      "Check that the case folder and code/data/runs can be written to."]),
    ((FileNotFoundError, NotADirectoryError, IsADirectoryError), "A file or folder is missing",
     ["The file was moved, renamed or deleted after the case was opened.",
      "A folder setting (SAKSHYA_CASES or SAKSHYA_RUNS) points somewhere else."],
     ["Put the file back in the case folder, or add it again on the Files step.",
      "Check the folder named in the message exists."]),
    ((sqlite3.OperationalError, sqlite3.DatabaseError), "The case store (database) could not be used",
     ["Another app window, a test run or a second copy of the app is using the same case at the same time.",
      "The disk is full, or the store file was damaged when the PC shut down."],
     ["Close other app windows and test runs, then open the case again.",
      "If it repeats, start the case fresh: run_demo.ps1 -Fresh moves the old run aside (nothing is deleted)."]),
    ((zipfile.BadZipFile,), "A spreadsheet is damaged or is not a real XLSX file",
     ["The file was cut short while copying or downloading.",
      "The file was renamed to .xlsx but is another format (an old .xls, a CSV or an HTML page)."],
     ["Open the file in Excel and save it again as .xlsx, or ask the bank for the file again."]),
    ((UnicodeError,), "The text in a file could not be read (character encoding)",
     ["The file was saved in an encoding the reader does not know.",
      "The file is not text at all (a picture or a PDF with a .csv name)."],
     ["Open the file in Excel and save it as CSV UTF-8, then add it again."]),
    ((MemoryError,), "The computer ran out of memory",
     ["A very large file (many thousand rows or a large scanned PDF) is being read.",
      "Other programs are using most of the memory."],
     ["Close other programs and open the step again.", "Split a very large statement into parts by month."]),
    ((TimeoutError,), "A step took too long and was stopped",
     ["Reading a picture or a scanned page with OCR took longer than its limit.",
      "The computer is busy with other work."],
     ["Open the step again; pictures already read are kept.", "If it repeats, type the payment by hand."]),
    ((ImportError,), "A program library is missing",
     ["The project's Python environment (.venv) is incomplete or was changed."],
     ["Run setup.ps1 again from the project folder, then start the app with run_demo.ps1."]),
    ((OSError,), "The computer could not read or write a file",
     ["The disk is full, the drive was removed, or a network folder went offline.",
      "The file is locked by another program."],
     ["Check the disk and the folder, close other programs, then open the step again."]),
]
_CONTRACT = (["A value read from a file has a shape the next step does not accept (a fault in the program).",
              "The case store was made by an older version of the app."],
             ["Note the error number and report it with the file named in the message.",
              "Starting the case fresh (run_demo.ps1 -Fresh) rebuilds the store from the case folder."])
_BUG = (["The program met an input it was not written for (a fault in the program, not in the officer's work).",
         "A file in the case has an unusual layout that reached a part of the program untested with it."],
        ["Note the error number and report it; the report file holds everything needed to find the fault.",
         "Other steps and other cases still work; nothing in the case folder was changed."])


def _kind(exc: BaseException) -> tuple[str, list[str], list[str]]:
    for types, name, likely, todo in _KINDS:
        if isinstance(exc, types):
            return name, likely, todo
    if type(exc).__name__ == "ValidationError":                  # pydantic: a contract check failed
        return "A value did not pass the data contract", *_CONTRACT
    return f"A fault in the program ({type(exc).__name__})", *_BUG


def _where(exc: BaseException) -> str:
    """The deepest line of this project's own code in the traceback (not Streamlit's or a library's)."""
    best = None
    for fr in traceback.extract_tb(exc.__traceback__):
        p = Path(fr.filename)
        try:
            rel = p.resolve().relative_to(CODE)
        except ValueError:
            continue
        if rel.parts and rel.parts[0] in ("app", "sakshya_trail", "data"):
            best = f"code/{rel.as_posix()}:{fr.lineno} in {fr.name}()"
    if best:
        return best
    tb = traceback.extract_tb(exc.__traceback__)
    return f"{Path(tb[-1].filename).name}:{tb[-1].lineno} (a library)" if tb else "not known"


def errors_dir() -> Path:
    runs = os.environ.get("SAKSHYA_RUNS")
    return (Path(runs) if runs else CODE / "data" / "runs") / "errors"


def diagnose(exc: BaseException, step: str = "", case_id: str = "", save: bool = True) -> Diagnosis:
    name, likely, todo = _kind(exc)
    msg = " ".join(str(exc).split()) or "(no message)"
    if len(msg) > 400:
        msg = msg[:400] + " ..."
    technical = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    now = datetime.now()
    error_id = f"E{now:%Y%m%d-%H%M%S}-{hashlib.sha256(technical.encode()).hexdigest()[:6]}"
    d = Diagnosis(kind=name, what=f"{type(exc).__name__}: {msg}", where=_where(exc), step=step or "not known",
                  likely=list(likely), todo=list(todo), error_id=error_id, technical=technical)
    if save:
        try:
            folder = errors_dir()
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"{error_id}.txt"
            path.write_text(f"Error {error_id}, {now:%d-%m-%Y %H:%M:%S}\nCase: {case_id or 'none'}\nStep: {d.step}\n"
                            f"Kind: {d.kind}\nWhat: {d.what}\nWhere: {d.where}\n\nLikely:\n"
                            + "".join(f"- {x}\n" for x in d.likely) + "\nWhat to do:\n"
                            + "".join(f"- {x}\n" for x in d.todo) + f"\n{technical}", encoding="utf-8")
            d.report = str(path)
        except OSError as e:                     # the report could not be saved: say so, never hide the error
            d.report = f"not saved ({type(e).__name__}: {e})"
    return d


def show(d: Diagnosis) -> None:
    """The error panel: plain facts first, the traceback folded away."""
    import streamlit as st

    from app.look import esc

    st.html(
        '<div class="err-panel" style="border-left:4px solid #A4262C;padding:.6rem 1rem;margin:.5rem 0;'
        'background:light-dark(#FDF3F3,#2A1B1B)">'
        f'<p style="margin:0 0 .3rem;font-weight:600">Something went wrong on the {esc(d.step)} step</p>'
        f'<p style="margin:.15rem 0"><b>Kind of error:</b> {esc(d.kind)}</p>'
        f'<p style="margin:.15rem 0"><b>What happened:</b> {esc(d.what)}</p>'
        f'<p style="margin:.15rem 0"><b>Where:</b> <span class="mono">{esc(d.where)}</span></p>'
        '<p style="margin:.4rem 0 .1rem"><b>Why it may have happened</b> (most likely first):</p><ul>'
        + "".join(f"<li>{esc(x)}</li>" for x in d.likely)
        + '</ul><p style="margin:.2rem 0 .1rem"><b>What to do:</b></p><ul>'
        + "".join(f"<li>{esc(x)}</li>" for x in d.todo) + "</ul>"
        f'<p style="margin:.2rem 0" class="small">Error number <span class="mono">{esc(d.error_id)}</span>; '
        f'full report: <span class="mono">{esc(d.report)}</span>. Nothing in the case folder was changed.</p></div>')
    with st.expander("Technical details (for the person fixing the program)"):
        st.code(d.technical, language="text")


def inline(exc: BaseException, what: str, step: str = "") -> str:
    """One short HTML line: '<what>: <kind> (<message>). Error number E..., report saved.'"""
    from app.look import esc

    d = diagnose(exc, step=step)
    return (f'<p class="small">{esc(what)}: {esc(d.kind)} ({esc(d.what)}). {esc(d.likely[0]) if d.likely else ""} '
            f'Error number <span class="mono">{esc(d.error_id)}</span>, report in {esc(d.report)}.</p>')
