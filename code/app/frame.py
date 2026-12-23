"""Shared words for every step of the website: severity words, the legal basis lines, where a value was read
(place), checks grouped as the officer reads them, and a table cell as text."""

from __future__ import annotations

from app import case as cs
from app.look import esc
from sakshya_trail.contracts import Severity

SEVERITY_WORD = {Severity.serious: "Serious", Severity.warn: "Warning", Severity.info: "Note"}
LEGAL = {"s106_seizure": ("Seizure, s.106 BNSS",
                          ("The money is held as a seizure under section 106 of the BNSS: a notice to each bank "
                          "(s.106(1)) and a report to the Magistrate (s.106(3)). The papers are drafts for the "
                          "officer to check.")),
         "s107_attachment": ("Attachment, s.107 BNSS",
                             ("The money is to be attached under section 107 of the BNSS, on an order of the "
                             "Magistrate. The papers are drafts for the officer to check."))}
TRUTH = cs.CODE / "data" / "truth"


# ------------------------------------------------------------------ places and sources

def place(src) -> str:
    """Where a value was read, in the officer's words: "file, sheet X, row 9"; "file, page 2, line 14" (a PDF);
    "file, page 1, lines 12-13" (a complaint's row over two lines)."""
    parts = [src.file]
    if src.page:
        parts.append(f"page {src.page}")
    if src.sheet:
        parts.append(f"sheet {src.sheet}")
    if src.row:
        parts.append(f"line {src.row}" if src.page else f"row {src.row}")
    elif src.line_start:
        parts.append(f"lines {src.line_start}-{src.line_end}" if src.line_end and src.line_end != src.line_start
                     else f"line {src.line_start}")
    return ", ".join(parts)


def _where(s) -> tuple:
    return (s.evidence_id, s.page, s.sheet, s.row, s.line_start, tuple(s.bbox) if s.bbox else None)


# ------------------------------------------------------------------ checks

def group_checks(v) -> list[dict]:
    """Checks as the officer reads them: one per finding (a split check found under both rules is one item)."""
    out: dict = {}
    for k in v.checks:
        rule = next((r for r in ("sequence", "pro_rata") if k.check_id.startswith(f"split-{r}-")), None)
        key = (k.code, k.message)
        if key in out:
            if rule:
                out[key]["rules"].add(rule)
            out[key]["sources"] += k.sources
            continue
        out[key] = {"check": k, "rules": {rule} if rule else set(), "sources": list(k.sources)}
    order = {Severity.serious: 0, Severity.warn: 1, Severity.info: 2}
    return sorted(out.values(), key=lambda g: order[g["check"].severity])


def _cell(c) -> str:
    if c is None:
        return ""
    if hasattr(c, "strftime"):
        return c.strftime("%d-%m-%Y %H:%M:%S") if getattr(c, "hour", 0) or getattr(c, "minute", 0) else \
            c.strftime("%d-%m-%Y")
    return str(c)


def info(text: str, about: str = "About this") -> str:
    """An (i) mark with text that is the same for every case (what a rule means, how a list is ordered): shown on
    hover, keyboard focus or tap, and read out by a screen reader as the mark's name. Never for anything the officer
    must know to act: that stays on the page (feedback B3)."""
    return (f'<span class="info" tabindex="0" role="img" aria-label="{esc(about)}: {esc(text)}">'
            f'<span class="tip" aria-hidden="true">{esc(text)}</span></span>')
