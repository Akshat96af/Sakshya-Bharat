"""Sakshya-Trail website: the officer app as plain HTML, CSS and JavaScript (web/static/) over a small JSON API.

    python -m web.server                 from code/: http://localhost:8510 (only this PC can open it)
    python -m web.server --port 8511     another port
    python -m web.server --keep          keep each case's work from before (by default every case starts fresh)

Start-up (fresh_start): every case is read once in a scratch folder, so the reading cache (OCR, second reader) is warm,
and each case's earlier work is set aside in runs/_earlier/. That run writes nothing to any case's own log: every case
opens as Not started, and the log holds only what is done in the browser, timed by this PC's clock.
The officer signs in (web/auth.py); every decision is recorded under the signed-in officer's name.

The same engine as the Streamlit app, called the same way: every figure comes from the engine (app/case.py loads the
case; the step modules' pure helpers word it), every decision goes through review/approve/drafts with the officer's
name, every file is copied and hashed by intake, every step is written to the hash-chained process log. The site only
shows it. Python's own http.server is enough for one officer on one PC, so nothing new is installed.

Safety: it listens on 127.0.0.1 only and answers only requests addressed to this PC by name (a page on another site
cannot reach it through a renamed address); a write must come from this site's own page. Requests are handled one at a
time (one lock), as the Streamlit app did, so two clicks never write the case at once.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import mimetypes
import re
import shutil
import sys
import tempfile
import threading
import traceback
import urllib.parse
from contextlib import nullcontext
from datetime import date, datetime
from enum import Enum
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CODE = Path(__file__).resolve().parents[1]
if str(CODE) not in sys.path:
    sys.path.insert(0, str(CODE))

from app import case as cs  # noqa: E402
from app import errors, frame, look  # noqa: E402
from app import graph as gr  # noqa: E402
from app import report as rp  # noqa: E402
from app.look import REPORT_KIND, day, prose, rs, short, txn_type, when  # noqa: E402
from app.steps import approve as ap  # noqa: E402
from app.steps import papers as pp  # noqa: E402
from app.steps import readings as rd  # noqa: E402
from app.steps import split as sp  # noqa: E402
from app.steps import trail as tr  # noqa: E402
from sakshya_trail import (  # noqa: E402
    anyfile,
    approve,
    archives,
    behaviour,
    claims,
    crosscase,
    drafts,
    formats,
    intake,
    log,
    pdfread,
    pipeline,
    read,
    review,
    tables,
    whois,
)
from sakshya_trail.common import plural  # noqa: E402
from sakshya_trail.contracts import (  # noqa: E402
    CheckCode,
    EvidenceKind,
    HoldCandidateStatus,
    ObservationKind,
    PaperType,
    Rule,
    Severity,
    Source,
)
from sakshya_trail.store import Store  # noqa: E402
from web import auth, check_place, incoming, jobs  # noqa: E402

STATIC = Path(__file__).resolve().parent / "static"
FONTS = CODE / "app" / "static" / "fonts"
LOCK = threading.RLock()
PORT = 8510
STEP_ORDER = ("files", "readings", "trail", "approve", "papers", "split")


class Refused(Exception):
    """A request the site refuses with a plain reason (400), never a traceback."""


# ------------------------------------------------------------------ small words

def W(label: str, hover: str | None = None, tone: str | None = None) -> dict:  # noqa: N802 - a status word
    """A status word as the page draws it: the label, its tone (quiet, strong, warn, serious) and its meaning."""
    return {"w": label, "tone": tone or look.TONE.get(label, "quiet"), "hover": hover or look.WORDS.get(label, "")}


def sources(items, limit: int | None = None) -> list[dict]:
    """Each place a value was read, once (two boxes on one picture are two places), in the officer's words."""
    seen, out = set(), []
    for s in items or []:
        key = frame._where(s)
        if key in seen:
            continue
        seen.add(key)
        out.append({"place": frame.place(s) + (" (box)" if s.bbox else ""), "src": s.model_dump(mode="json")})
    return out[:limit] if limit else out


def _json(o):
    if isinstance(o, (datetime, date)):
        return o.isoformat()
    if isinstance(o, Enum):
        return o.value
    if isinstance(o, (Path, set)):
        return str(o) if isinstance(o, Path) else sorted(o)
    raise TypeError(f"{type(o).__name__} is not JSON")


# ------------------------------------------------------------------ the case

def find_meta(case_id: str):
    cases, _ = cs.scan_cases()
    meta = next((m for m in cases if m.case_id == case_id), None)
    if meta is None:
        raise Refused(f"There is no case {case_id} in {cs.cases_dir()}.")
    return meta


class Open:
    """The case's store and its view for one request; closed when the request ends."""

    def __init__(self, case_id: str):
        self.meta = find_meta(case_id)
        self.store = cs.open_store(case_id)
        self.v = cs.load(self.store, self.meta)

    def reload(self):
        self.v = cs.load(self.store, self.meta)
        return self.v

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.store.close()


def head(v) -> dict:
    """What every page shows: the case, its facts, the steps with their words, the checks count."""
    m = v.meta
    legal, legal_help = frame.LEGAL.get(m.legal_basis.value, (m.legal_basis.value, ""))
    facts = [
        {"label": f"FIR {m.fir_no}/{m.fir_year}", "about": "The First Information Report. Every paper quotes its "
                                                           "number and date.",
         "rows": [["FIR", f"{m.fir_no}/{m.fir_year}"], ["Date", str(m.fir_date)]]
         + ([["Zero FIR", f"transferred from {m.zero_fir.transferring_ps} ({m.zero_fir.original_no})"]]
            if m.zero_fir and m.zero_fir.is_zero_fir else []) + ([["CNR", m.cnr]] if m.cnr else [])},
        {"label": f"{m.police_station}, {m.district}", "about": "Where the case is registered.",
         "rows": [["Police station", m.police_station], ["District", m.district], ["State", m.state]]},
        {"label": f"IO {m.io_rank} {m.io_name}", "about": "The Investigating Officer named in the case file. "
                                                          "Decisions record the officer who signed in.", "rows": []},
        {"label": ", ".join(m.offence_sections) or "Sections", "about": "The offence sections in the FIR, as written "
                                                                       "there.",
         "rows": [[s, ""] for s in m.offence_sections]},
        {"label": legal, "about": legal_help, "rows": []},
        {"label": f"NCRP: {plural(len(m.ncrp_ack_nos), 'complaint')}",
         "about": "Acknowledgement numbers of the complaints on the National Cybercrime Reporting Portal, one per "
                  "victim." + (" A number marked placeholder was filled in because none was given when the case was "
                               "added; it is not a portal number." if incoming.filled_in(m.case_id) else ""),
         "rows": [[a, "placeholder, filled in" if a in incoming.filled_in(m.case_id) else ""] for a in m.ncrp_ack_nos],
         "mono": True},
    ]
    states = cs.steps(v)
    groups = _groups(v)
    return {
        "case_id": m.case_id, "title": cs.title(m), "picker": cs.picker_name(m), "revision": v.revision,
        "provisional": v.provisional, "facts": facts, "io_default": f"{m.io_rank} {m.io_name}".strip(),
        "steps": [{"key": s.key, "name": s.name, "word": W(s.word, s.hover), "hover": s.hover,
                   "blocked_by": s.blocked_by, "go": s.go} for s in states],
        "checks": {"count": len(groups), "serious": len(v.serious)},
        "victims": len(v.victims) or len(m.ncrp_ack_nos), "lost": rs(sum(x.loss_gross_paise for x in v.victims)),
    }


NOT_STARTED = ("Not started", "Not opened since the website started.")


def case_row(m) -> dict:
    """One case on the Your cases page: FIR, name, victims, files, date; once opened in the browser also where the
    work stands (the six steps), the money, the next thing to do, the last change, the officer's decisions and the
    statements still to get. A case not opened since the website started is Not started, with nothing worked out."""
    full = cs.picker_name(m).split(" · ", 1)
    row = {"id": m.case_id, "fir": f"{m.fir_no}/{m.fir_year}", "name": (full[1] if len(full) > 1 else full[0])
           .split(":")[0].strip(), "victims": len(m.ncrp_ack_nos),
           "files": len(pipeline.case_files(cs.cases_dir() / m.case_id)), "registered": day(m.fir_date),
           "title": cs.title(m), "picker": cs.picker_name(m), "io": f"{m.io_rank} {m.io_name}".strip(),
           "started": False, "status": W(*NOT_STARTED)}
    try:
        with Store(m.case_id, cs.runs_dir()) as st:
            if not st.all("evidence"):
                return row
            v = cs.load(st, m)
            return {**row, **case_progress(v)}
    except Exception:  # noqa: BLE001 - the case page itself shows the error when opened
        return row


def case_progress(v) -> dict:
    steps = cs.steps(v)
    todo = next(((i, x) for i, x in enumerate(steps) if x.word != "Done"), None)
    nodes = trail_graph(v)["nodes"]
    mules = [n for n in nodes if n["cls"] == "mule"]
    serious = checks_body(v)["serious"]
    if serious:
        flag, text = "serious", serious[0]["message"]
    elif todo and todo[1].word == "Needs review":
        flag, text = "review", todo[1].hover
    elif todo:
        flag, text = "turn", todo[1].hover
    else:
        flag, text = "done", "Every step is done."
    last = v.log[-1] if v.log else None
    officer = [e for e in v.log if e.actor.value == "officer"]
    return {
        "started": True,
        "status": W(f"{todo[1].name}: {todo[1].word.lower()}", todo[1].hover,
                    "serious" if serious else "strong") if todo else W("Done", "Every step is done."),
        "step_no": (todo[0] + 1) if todo else len(steps), "steps": len(steps),
        "marks": ["d" if x.word == "Done" else "r" if x.word == "Needs review" else "t" if x.word == "To do" else ""
                  for x in steps],
        "step_label": f"{todo[1].name}: {todo[1].word.lower()}" if todo else "Every step is done",
        "step_key": todo[1].key if todo else None,
        "accounts": len(mules), "cash_outs": sum(n["cls"] == "cashout_point" for n in nodes),
        "lost": rs(sum(x.loss_gross_paise for x in v.victims)),
        "held": rs(sum(h.amount_paise for h in v.holds if h.status == HoldCandidateStatus.approved)),
        "held_paise": sum(h.amount_paise for h in v.holds if h.status == HoldCandidateStatus.approved),
        "lost_paise": sum(x.loss_gross_paise for x in v.victims),
        "readings_left": v.review.open, "checks": len(_groups(v)), "serious": len(serious),
        "next": {"flag": flag, "text": text},
        "last": {"when": when(last.ts), "by": "you" if last.actor.value == "officer" else "the tool"} if last else None,
        "decisions": [{"ts": e.ts.isoformat(), "when": when(e.ts), "text": prose(e.plain_en)} for e in officer[-6:]],
        "to_get": [{"name": n["name"], "where": (n["lines"] or [""])[0].split(",")[0]} for n in mules
                   if any("no statement" in x for x in n["lines"])],
    }


def case_status(m) -> dict:
    """Not started until the case is opened in the browser; then the first step that is not done, and its word."""
    return case_row(m)["status"]


def state_of(v, key: str):
    return next(s for s in cs.steps(v) if s.key == key)


# ------------------------------------------------------------------ step 1: files

def files_body(v) -> dict:
    live = [e for e in v.evidence if e.evidence_id not in v.removed]
    gone = [e for e in v.evidence if e.evidence_id in v.removed]
    rows = []
    for e in live + gone:
        rows.append({"id": e.evidence_id, "file": e.file, "kind": cs.KIND_NAMES.get(e.kind, "Not sorted"),
                     "kind_value": e.kind.value if e.kind else None,
                     "kind_by_officer": bool(e.kind_by and e.kind_by.value == "officer"),
                     "status": W(v.file_word(e)), "size": _size(e.size_bytes), "added": when(e.added_at),
                     "sha": e.sha256, "removed": e.evidence_id in v.removed,
                     "src": Source(evidence_id=e.evidence_id, file=e.file, sha256=e.sha256).model_dump(mode="json")})
    new = [{"file": p.name, "size": _size(p.stat().st_size), "status": W("New")} for p in v.pending]
    return {"rows": rows, "pending": new, "kinds": [{"value": k.value, "label": cs.KIND_NAMES.get(k, k.value)}
                                                    for k in rd.SETTABLE],
            "max_mb": cs.MAX_UPLOAD // 1024 // 1024}


def formats_body() -> dict:
    """The file types a case takes and the reason each other type is refused (sakshya_trail.formats), so the page
    refuses a file before sending it, with the same words the server uses; the junk a computer makes is skipped."""
    return {"accepted": sorted(formats.ACCEPTED), "refused": dict(sorted(formats.REFUSED.items())),
            "other": formats.refusal("file.{0}"), "untyped": formats.refusal("file"),
            "junk_names": sorted(archives.JUNK_NAMES), "junk_dirs": sorted(archives.JUNK_DIRS),
            "max_mb": cs.MAX_UPLOAD // 1024 // 1024}


def _size(n: int) -> str:
    return f"{n / 1024:,.1f} KB" if n < 1024 * 1024 else f"{n / 1024 / 1024:,.1f} MB"


# ------------------------------------------------------------------ step 2: readings

def readings_body(v) -> dict:
    files = [e for e in v.evidence if e.evidence_id not in v.removed]
    total, left = sum(i.picture for i in v.review.items), v.review.open
    first = next((i.evidence_id for i in v.review.items if i.is_open), files[0].evidence_id if files else None)
    return {"total": total, "left": left, "first": first, "counted": rd.checked_words(v.review.items),
            "files": [{"id": e.evidence_id, "file": Path(e.file).name, "path": e.file,
                       "kind": cs.KIND_NAMES.get(e.kind, "File"), "state": W(rd.file_state(v, e)),
                       "open": any(i.is_open for i in v.review.items if i.evidence_id == e.evidence_id)}
                      for e in files]}


def check_json(k, rules=frozenset(), srcs=None) -> dict:
    tag = "" if not rules or len(rules) == 2 else f" (under the {cs.rule_name(next(iter(rules)))} rule)"
    out = {"word": W(frame.SEVERITY_WORD[k.severity]), "serious": k.severity == Severity.serious,
           "message": prose(k.message) + tag, "cause": prose(k.likely_cause), "todo": prose(k.what_to_do),
           "sources": sources(srcs if srcs is not None else k.sources)}
    left = (k.observed or {}).get("not_taken")
    if left and isinstance(left, list):              # files a ZIP or email held that were not taken: one line each
        box = (k.sources[0].file if k.sources else "") or k.message.split(":", 1)[0]
        out["message"] = f"{plural(len(left), 'file')} inside {box} {'was' if len(left) == 1 else 'were'} not taken."
        out["items"] = [{"name": x.get("path", ""), "why": prose(x.get("reason", ""))} for x in left]
    return out


def _checks_here(v, e, codes=None) -> list[dict]:
    return [check_json(k) for k in check_place.for_file(v, e.evidence_id) if codes is None or k.code in codes]


def reading_panel(store, v, evidence_id: str) -> dict:
    e = v.ev(evidence_id)
    if e is None or e.evidence_id in v.removed:
        raise Refused("That file is not in the case any more.")
    base = {"id": e.evidence_id, "file": e.file, "kind": cs.KIND_NAMES.get(e.kind, "File"),
            "state": W(rd.file_state(v, e)), "src": Source(evidence_id=e.evidence_id, file=e.file, sha256=e.sha256,
                                                          page=1 if e.stored_path.lower().endswith(".pdf") else None
                                                          ).model_dump(mode="json")}
    if e.kind == EvidenceKind.statement:
        return {**base, **_statement(store, v, e)}
    if e.kind == EvidenceKind.trail_report:
        rows = [o for o in v.observations if o.kind == ObservationKind.trail_report
                and o.source.evidence_id == e.evidence_id]
        layers = sorted({o.report_layer for o in rows if o.report_layer})
        return {**base, "type": "report", "state": W("Read" if v.file_word(e) == "Read" else v.file_word(e)),
                "lead": f"{len(rows)} rows in {plural(len(layers), 'layer')}.",
                "about": "The trail report is the banks' account of where the money went; the app checks each row "
                         "against the statements.",
                "checks": [c for c, k in zip(_checks_here(v, e), check_place.for_file(v, e.evidence_id), strict=True)
                           if k.severity.value != "info"],
                "table": _rows(store, v, e, rows, report=True)}
    if e.kind == EvidenceKind.screenshot:
        return {**base, **_screenshot(store, v, e)}
    if e.kind == EvidenceKind.ncrp_complaint:
        return {**base, **_complaint(store, v, e)}
    return {**base, "type": "other", "state": W(v.file_word(e)),
            "lead": f"{cs.KIND_NAMES.get(e.kind, 'This file')}: nothing is read from this type of file. It stays in "
                    "the case with its hash. If it is a statement, a complaint or a screenshot, say so and the app "
                    "reads it.",
            "checks": _checks_here(v, e), "kind_value": e.kind.value,
            "kinds": [{"value": k.value, "label": cs.KIND_NAMES.get(k, k.value)} for k in rd.SETTABLE]}


def _statement(store, v, e) -> dict:
    statements = [s for s in v.statements if s.evidence_id == e.evidence_id]
    if not statements:
        return {"type": "statement", "empty": True, "checks": _checks_here(v, e),
                "pdf": e.stored_path.lower().endswith(".pdf"), "columns": rd.FORM_COLUMNS}
    printed = read.printed_details(e.stored_path)
    out = []
    for s in statements:
        d = next((x for x in printed if str(x.get("account") or "") == s.owner_acct), {})
        item = next((i for i in v.review.items if i.target_id == s.statement_id), None)
        breaks = [c for c, k in zip(_checks_here(v, e), check_place.for_file(v, e.evidence_id), strict=True)
                  if k.code in rd.BALANCE_CODES]
        decided = None
        if item and item.decision and item.state not in ("to_check", "changed"):
            verb = "Typed from the file" if s.layout == read.TYPED_LAYOUT else "Confirmed"
            decided = f"{verb} by {item.decision.decided_by}, {when(item.decision.decided_at)}."
        out.append({"id": s.statement_id, "facts": [
            ["Account", s.owner_acct, True], ["Holder", d.get("holder") or "not printed in the file", False],
            ["Bank", s.bank, False], ["Period", f"{day(s.period_start)} to {day(s.period_end)}", False],
            ["Opening balance", rs(s.opening_balance_paise) or "not printed", False],
            ["Closing balance", rs(s.closing_balance_paise) or "not printed", False],
            ["Rows read", str(s.row_count), False]],
            "balance_ok": not breaks, "breaks": breaks, "also": _also(v).get(s.owner_acct, []),
            "can_confirm": bool(item and item.state in ("to_check", "changed")),
            "changed": bool(item and item.state == "changed"), "decided": decided})
    rows = [o for o in v.observations if o.kind == ObservationKind.statement and o.source.evidence_id == e.evidence_id]
    return {"type": "statement", "statements": out,
            "checks": [c for c, k in zip(_checks_here(v, e), check_place.for_file(v, e.evidence_id), strict=True)
                       if k.code in (CheckCode.OCR_LOW_CONFIDENCE, CheckCode.FILE_UNREADABLE)],
            "table": _rows(store, v, e, rows, report=False)}


def _rows(store, v, e, obs: list, report: bool) -> dict:
    """The rows of a statement or the trail report, as read, with the officer's decisions applied."""
    latest = store.latest_decisions()
    used, lapsed = review.rows_as_decided(store)
    used = {x.obs_id: x for x in used}
    lapsed = {x.obs_id for x, _ in lapsed}
    pdf = any(o.source.page for o in obs)
    sheets = len({o.source.sheet for o in obs if o.source.sheet}) > 1
    obs = sorted(obs, key=lambda o: (o.source.sheet or "", o.source.page or 0, o.source.row or o.row_index or 0))
    cols = (["Sheet"] if sheets else []) + (["Page", "Line"] if pdf else ["Row"])
    cols += (["Layer", "Type", "From", "To", "Amount", "UTR", "When", "Disputed"] if report else
             ["When", "Dr/Cr", "Amount", "Balance", "UTR", "Details", "Status"])
    cols += ["Decision", "As read"]
    out = []
    for o in obs:
        d = latest.get(("observation", o.obs_id))
        u = used.get(o.obs_id, o)
        decided, was = "", ""
        if o.obs_id in lapsed:
            decided = "Changed"
        elif d is not None:
            decided = rd.DECISION_WORD.get(d.action.value, "")
            if d.action.value == "correct":
                was = rd.as_read(o, d.new_value_json or {})
        at = ([o.source.sheet or ""] if sheets else []) + (
            [o.source.page, o.source.row or o.row_index] if pdf else [o.source.row])
        if report:
            cells = [str(u.report_layer) if u.report_layer else "",
                     REPORT_KIND.get(u.report_row_kind.value, "") if u.report_row_kind else "",
                     u.claim_payer_acct or u.claim_payer_upi or "",
                     u.counterparty_acct or u.counterparty_upi or u.counterparty_raw or "",
                     rs(u.amount_paise), u.utr or "", when(u.ts), rs(u.report_disputed_paise)]
        else:
            cells = [when(u.ts), "Dr" if u.direction and u.direction.value == "debit" else "Cr", rs(u.amount_paise),
                     rs(u.balance_after_paise), u.utr or "", u.raw.get("narration") or u.counterparty_raw or "",
                     "" if u.status.value == "ok" else u.status.value]
        out.append({"id": o.obs_id, "cells": at + cells, "decision": W(decided) if decided else None, "was": was,
                    "where": rd.where_text(o).capitalize(), "src": o.source.model_dump(mode="json"),
                    "form": {"utr": u.utr or "", "amount": rd._plain(u.amount_paise), "ts": rd.time_text(u.ts)}})
    nums = {"Amount", "Balance", "Disputed"}
    return {"columns": cols, "num": [i for i, c in enumerate(cols) if c in nums], "rows": out}


def _claims_now(store) -> dict:
    return {c.obs_id: c for c in claims.current(store)}


def _screenshot(store, v, e) -> dict:
    screen = next((s for s in v.screens if s.evidence_id == e.evidence_id), None)
    obs = [o for o in v.observations if o.kind == ObservationKind.claim and o.source.evidence_id == e.evidence_id]
    how = None
    if screen:
        # OCR's own time, then the second reader's, or that it gave no answer (rd.how_read, app check 2 bug 12)
        how = f"A {claims.KIND_WORDS.get(screen.layout.value, 'picture')}, {rd.how_read(screen)}."
    chat = bool(screen and screen.layout.value == "chat_instruction")
    now = _claims_now(store)
    unread = _unreadable(store, v, e, screen, now) if screen and screen.extras.get("unreadable") == "yes" else None
    return {"type": "screenshot", "how": how, "unreadable": unread,
            "about": "A picture is a claim: the app checks it against the statements and never uses it as proof by "
                     "itself.",
            "picture": f"/api/case/{v.meta.case_id}/picture/{e.evidence_id}",
            # the unreadable box says what FILE_UNREADABLE says, so the check is not listed twice
            "checks": [c for c, k in zip(_checks_here(v, e), check_place.for_file(v, e.evidence_id), strict=True)
                       if not (unread and k.code == "FILE_UNREADABLE")],
            "claims": [_claim(v, e, o, now, chat=chat) for o in obs],
            "typed": None if obs else _typed_json(store, e), **_signs_view(v, e, screen)}


def _signs_view(v, e, screen) -> dict:
    """The signs of editing on the reading panel (WP2): each boxed sign's reason and box, the picture's size (the
    boxes are drawn over it in ochre, the reason shown on hover) and the Compare (ELA) picture's address."""
    try:
        signs = json.loads((screen.extras.get("edit_signs") if screen else None) or "[]")
    except ValueError:
        signs = []
    boxed = [{"reason": s["reason"], "strength": s["strength"], "bbox": s["bbox"]} for s in signs
             if isinstance(s, dict) and s.get("bbox") and len(s["bbox"]) == 4]
    size = None
    if boxed:
        from PIL import Image

        try:                                           # the size the picture is shown at (/picture draws on it)
            with Image.open(e.stored_path, formats=claims.FORMATS) as im:
                size = list(im.size)
        except Exception:  # noqa: BLE001 - no size, no boxes drawn; the check still lists every reason
            boxed = []
    return {"signs": boxed, "size": size, "ela": f"/api/case/{v.meta.case_id}/ela/{e.evidence_id}",
            "plain": f"/api/case/{v.meta.case_id}/image/{e.evidence_id}"}


SUGGESTED_NOTE = "verified against the case records and typed from the AI suggestion"


def _unreadable(store, v, e, screen, now: dict) -> dict:
    """A picture no reader could read (claims.read_screenshot): what each reader tried, what to ask the victim for,
    and the payment of the case it most likely shows (claims.suggest), marked as a suggestion the officer verifies.
    The suggestion is never a reading: it only fills the form the officer saves under their own name."""
    x = screen.extras

    def found(seen: str) -> str:
        return "found only " + ", ".join(f"'{p}'" for p in seen.split(" | ")) if seen else "found no text"

    tried = [["PaddleOCR (main reader)", found(x.get("seen_ocr") or "")],
             ["Tesseract (fallback reader)", found(x.get("seen_fallback") or "") if x.get("seen_fallback")
              else x.get("fallback_note") or "found no text"],
             ["AI reader (local vision model)", (x.get("ai_note") or "").removeprefix("the AI reader ")]]
    out = {"title": "No reader could read this picture",
           "lead": "The picture has lost its detail (shrunk, forwarded or compressed many times), so no payment was "
                   "taken from it." + (f" Sharp-edge share {float(x['sharpness']):.3f}; a clear screenshot has 0.02 "
                                       "or more." if x.get("sharpness") else ""),
           "tried": tried, "todo": "Ask the victim to send the original screenshot again.", "suggestion": None}
    victims = {eid for eid, ent in v.entities.items() if ent.party_class.value == "victim"}
    sg = claims.suggest(screen, v.transfers, victims)
    if sg is None:
        out["none"] = "No payment in this case's records fits what the readers saw, so there is no suggestion."
        return out
    t = sg["transfer"]
    also = sorted({o.source.file for o in now.values() if o.source.evidence_id != e.evidence_id
                   and o.raw.get("screenshot_kind") and claims.match(o, v.transfers)[0] is t})
    typed = store.latest_decisions().get(("observation", f"{e.evidence_id}:form"))
    used = (f"Verified and typed by {typed.decided_by}, {when(typed.decided_at)}, from this suggestion."
            if typed is not None and SUGGESTED_NOTE in (typed.note or "") else None)
    how = ("matched the AI reader's values and " if sg["by_ai"] else "matched ") + (
        "the scraps of text the readers did see with the payments in this case's records")
    out["suggestion"] = {
        "tag": W("AI suggestion", f"Not read from this picture: the app {how}. Verify it before using it.",
                 tone="warn"),
        # every value is the AI's, never OCR's: OCR failed on this picture
        "fields": [[k, val, W("AI", f"Filled by the app's AI suggestion, not by OCR (OCR could not read this "
                                    f"picture): it {how}. Verify it.", tone="warn")]
                   for k, val in (("UTR", t.utr or ""), ("Amount", rs(t.amount_paise)), ("Date and time", when(t.ts)),
                                  ("Paid from", v.entity_name(t.from_entity)),
                                  ("Paid to", v.entity_name(t.to_entity)))],
        "why": [w[:1].upper() + w[1:] + "." for w in sg["why"]],
        "also": [f"{f} shows the same payment and was read." for f in also],
        "sources": sources(t.sources, 3), "used": used,
        "form": {"utr": t.utr or "", "amount": rd._plain(t.amount_paise), "ts": rd.time_text(t.ts),
                 "payer": t.from_entity if not t.from_entity.startswith(("unknown:", "atm:")) else "",
                 "payee": t.to_entity if not t.to_entity.startswith(("unknown:", "atm:")) else ""}}
    return out


def _complaint(store, v, e) -> dict:
    obs = [o for o in v.observations if o.kind == ObservationKind.claim and o.source.evidence_id == e.evidence_id]
    ack = next((o.raw.get("ack") for o in obs if o.raw.get("ack")), None)
    now = _claims_now(store)
    return {"type": "complaint", "ack": ack,
            "about": "Each payment the complaint lists is a claim: the app checks it against the statements and never "
                     "uses it as proof by itself.",
            "checks": _checks_here(v, e), "claims": [_claim(v, e, o, now, noun="complaint") for o in obs],
            "typed": _typed_json(store, e, add=bool(obs)), "typed_ack": ack}


def _typed_json(store, e, add: bool = False) -> dict:
    latest = None if add else store.latest_decisions().get(("observation", f"{e.evidence_id}:form"))
    done = None
    if latest is not None:
        val = latest.new_value_json or {}
        done = (f"Typed by {latest.decided_by}: UTR {val.get('utr') or 'none'}, {rs(val.get('amount_paise'))}"
                + (f", acknowledgement no. {val['ack']}" if val.get("ack") else "") + ".")
    label = "Add a payment the app did not read" if add else "Type the payment" if latest is None else "Type it again"
    return {"label": label, "add": add, "done": done}


def _claim(v, e, read_as, now: dict, noun: str = "picture", chat: bool = False) -> dict:
    item = next((i for i in v.review.items if i.target_id == read_as.obs_id), None)
    rejected = bool(item and item.state == "rejected")
    o = now.get(read_as.obs_id, read_as)
    shown = [("utr", o.utr), ("amount_paise", rs(o.amount_paise)), ("ts", when(o.ts)),
             ("claim_payer_upi" if o.claim_payer_upi else "claim_payer_acct", o.claim_payer_upi or o.claim_payer_acct),
             ("counterparty_upi" if o.counterparty_upi else "counterparty_acct",
              o.counterparty_upi or o.counterparty_acct)]
    if chat:
        shown = [x for x in shown if x[0].startswith("counterparty")]
    d = item.decision if item else None
    fixed = set(d.new_value_json or {}) if d is not None and d.action.value == "correct" else set()
    # the second reader's part, as the Streamlit app marks it (readings.py): a value it filled is "AI", never "OCR"
    agreed, filled = ({k for k in (o.raw.get(f"second_reader_{x}") or "").split(", ") if k}
                      for x in ("agreed", "filled"))
    fields = []
    for name, value in shown:
        conf = o.fields_conf.get(name)
        if rd.FORM_KEY[name] in fixed:
            mark = W("Corrected")
        elif conf is None:
            mark = None
        elif rd.FORM_KEY[name] in filled:
            mark = W("AI", "Read by the local AI model (second reader) and found in this line of the OCR text: "
                     "compare with the picture", tone="warn")
        elif rd.FORM_KEY[name] in agreed:
            mark = W("OCR+AI", f"OCR and the local AI model (second reader) read the same value "
                     f"(OCR confidence {conf:.2f})")
        elif conf < 0.80:
            mark = W("Warning", f"OCR confidence {conf:.2f}: compare with the picture")
        else:
            mark = W("OCR", f"OCR confidence {conf:.2f}")
        fields.append({"label": "Account or UPI ID" if chat else rd.FIELD_NAMES[name], "value": value or "",
                       "mark": mark, "low": bool(conf is not None and (conf < 0.80 or rd.FORM_KEY[name] in filled)
                                    and rd.FORM_KEY[name] not in fixed)})
    was = rd.as_read(read_as, d.new_value_json or {}) if d is not None and d.action.value == "correct" else ""
    match = None
    if chat and not rejected:
        eid = rd.named_account(v, o)
        named = o.counterparty_acct or o.counterparty_upi
        if eid:
            ent = v.entities[eid]
            match = {"tone": "ok", "text": f"Named account: {v.entity_name(eid)}"
                     + (f", layer {ent.layer}" if ent.layer else "") + ", in the trail. The message ties the "
                     "fraudster's instruction to this account."}
        elif named:
            match = {"tone": "lead", "text": f"Named account: {named}, not in the trail. A lead to ask the bank about."}
    elif rejected:
        match = {"tone": "quiet", "text": "Rejected: this reading is not compared with the trail."}
    else:
        t, how = claims.match(o, v.transfers) if o.status.value == "ok" else (None, "")
        if t is not None and how == "utr_other_amount":
            match = {"tone": "warn", "text": f"The trail has a payment with this UTR but another amount: "
                     f"{rs(t.amount_paise)} in the trail ({v.entity_name(t.from_entity)} to "
                     f"{v.entity_name(t.to_entity)}, {when(t.ts)}), {rs(o.amount_paise)} in the {noun}.",
                     "sources": sources(t.sources, 3)}
        elif t is not None:
            said = {"utr": "the same UTR and amount",
                    "amount_time": "the same amount within 10 minutes; the UTR was not compared"}
            match = {"tone": "ok", "text": f"Agrees with a payment in the trail ({v.entity_name(t.from_entity)} to "
                     f"{v.entity_name(t.to_entity)}, {rs(t.amount_paise)}, {when(t.ts)}): {said.get(how, how)}.",
                     "sources": sources(t.sources, 3)}
        elif how == "ambiguous":
            match = {"tone": "quiet",
                     "text": f"More than one payment in the trail fits this {noun}; it is not matched."}
        elif o.status.value == "ok":
            match = {"tone": "quiet", "text": f"No payment in the trail fits this {noun} yet."}
    state = item.state if item else "to_check"
    decided = None
    if item and item.decision and state not in ("to_check", "changed"):
        dd = item.decision
        decided = f"{rd.STATE_WORD[state]} by {dd.decided_by}, {when(dd.decided_at)}" + (
            f": {dd.note}" if dd.note else "") + "."
    payee_now = o.counterparty_upi or o.counterparty_acct or ""
    payer_now = o.claim_payer_upi or o.claim_payer_acct or ""
    return {"id": read_as.obs_id, "chat": chat, "noun": noun,
            "head": "Account named" if chat else "Payment shown" if noun == "picture" else "Payment listed",
            "state": W(rd.STATE_WORD.get(state, "To check")), "open": state in ("to_check", "changed"),
            "changed": state == "changed", "rejected": rejected, "decided": decided, "fields": fields,
            "status": "" if o.status.value == "ok" else f"The {noun} shows the payment as {o.status.value}.",
            "was": was, "match": match,
            "own": sources([o.source]) if noun == "complaint" and o.source.page else [],
            "form": {"utr": o.utr or "", "amount": rd._plain(o.amount_paise), "ts": rd.time_text(o.ts),
                     "payer": payer_now, "payee": payee_now}}


# ------------------------------------------------------------------ step 3: money trail

def trail_body(v, victim: str | None) -> dict:
    serious = [check_json(k) for k in check_place.shown(v, v.serious) if k.stage.value in ("reading", "trail")]
    known = gr.victim_known(v)
    large = known and gr.too_large(v)
    names = [{"id": x.victim_id, "name": x.name_label} for x in v.victims] if known else []
    if known:
        victim = None if victim and victim.startswith("file:") else victim   # a file picked before a victim was named
        graph = trail_graph(v, victim=victim, fold=large and victim is not None)
    else:                                              # no victim known: the money around each statement account,
        files = gr.file_trails(v)                      # one trail per file to pick (uv, 23 Dec)
        names = [{"id": f["id"], "name": f["name"], "full": f["full"]} for f in files]
        pick = next((f for f in files if f["id"] == victim), None)
        victim = pick["id"] if pick else None
        graph = {**gr.grouped(v, holders=pick["holders"] if pick else None),
                 "rule": cs.rule_name(v.rule.value if v.rule else "sequence")}
    support = claims.supports(v.store, v.transfers)
    shots = {o.obs_id: o.source.file for o in v.observations if o.kind.value == "claim"}
    seen = tr.seen_in_files(v, support)                  # a complaint is named as a complaint (app check 2 bug 4)
    pays = []
    for t in sorted(v.transfers, key=lambda x: x.order_key):
        pics = [shots.get(oid, oid) for oid in support.get(t.transfer_id, [])]
        pays.append({"id": t.transfer_id, "when": when(t.ts), "from": v.entity_name(t.from_entity),
                     "to": v.entity_name(t.to_entity), "from_id": t.from_entity, "to_id": t.to_entity,
                     "amount": rs(t.amount_paise), "type": txn_type(t.txn_type.value), "utr": t.utr or "",
                     "ocr": bool(seen.get(t.transfer_id, {}).get("screenshot")),
                     "seen_words": tr.seen_words(seen.get(t.transfer_id, {})), "seen": gr_seen(t.seen_in.value),
                     "status": "" if t.status.value == "ok" else t.status.value, "pics": pics,
                     "sources": sources(t.sources)})
    return {"serious": serious, "too_large": large, "victims": names, "victim": victim, "graph": graph,
            "no_victim": None if known else whois.situation(v.store)["words"], "of": "victim" if known else "file",
            "payments": pays,
            "rule": cs.rule_name(v.rule) if v.rule else None, "behaviour": behaviour_panels(v)}


WHOIS_PAGE = 25


def whois_body(store, v, q: dict) -> dict:
    """Who is the victim (whois.py): the situation in words, the victims already in the case, and one page of the
    search. The guesses (the suggested payments with their reasons, side in or out, and the statement accounts'
    facts) are worked out only when the officer asks for them (guess=1, the "Guess for me" button; uv, 23 Dec)."""
    rows = whois.rows(store)
    side = q.get("side") if q.get("side") in ("in", "out") else None
    found = whois.search(rows, q.get("q", ""), side)
    start = max(0, int(q.get("from") or 0))
    names = {x.victim_id: x.name_label for x in v.victims}

    def money(text: str) -> str:
        return re.sub(r"\bRs (?=\d)", "\u20b9", text)

    def row(r) -> dict:
        state = (f"{names.get(r.victim_id, r.victim_id)}'s payment" + (", proposed" if r.state == "proposed" else "")
                 if r.state in ("confirmed", "proposed", "changed") else "")
        return {"id": r.transfer_id, "when": when(r.ts), "side": r.side,
                "account": v.entity_name(r.holder) if r.holder else "", "other": r.other,
                "amount": rs(r.amount_paise), "utr": r.utr or "",
                "balance": rs(r.balance_after_paise) if r.balance_after_paise is not None else "",
                "status": "" if r.status == "ok" else r.status, "state": state, "confirmed": r.state == "confirmed",
                "sources": sources(r.sources, 3)}

    guess = q.get("guess") == "1"
    return {"situation": whois.situation(store, rows), "guessed": guess,
            "suggest": [{**row(s.row), "reasons": [money(w) for w in s.reasons]}
                        for s in whois.suggest(rows, side or "in")] if guess else [],
            "holders": [{**h, "account": v.entity_name(h["holder"]), "facts": [money(f) for f in h["facts"]]}
                        for h in whois.holder_facts(rows)] if guess else [],
            "rows": [row(r) for r in found[start:start + WHOIS_PAGE]], "total": len(found), "from": start,
            "page": WHOIS_PAGE}


def behaviour_panels(v) -> list[dict]:
    """How each account that received victim money behaved: facts with their rows first, then the rules that fired
    and the pattern line (a summary, never a verdict), then the paragraph for the case diary (behaviour.py)."""
    def r(text: str) -> str:                       # the site writes amounts with the rupee sign (papers keep "Rs")
        return re.sub(r"\bRs (?=\d)", "\u20b9", text)

    out = []
    for b in behaviour.run(v.transfers, list(v.entities.values()), v.victims, v.statements, v.observations):
        out.append({"entity_id": b.entity_id, "account": v.entity_name(b.entity_id), "full": b.entity_id,
                    "layer": b.layer, "has_statement": b.has_statement,
                    "pattern": {"key": b.pattern.value, "words": b.pattern_words, "help": b.pattern_help},
                    "facts": [{"key": f.key, "direction": f.direction, "text": r(f.text),
                               "sources": sources(f.sources, 6)} for f in b.facts],
                    "flags": [{"key": f.key, "direction": f.direction, "words": f.words} for f in b.flags],
                    "paragraph": r(b.paragraph), "caution": b.caution})
    return out


def _also(v) -> dict:
    """entity_id -> the other cases it is also in (crosscase checks): the "Also in case" mark."""
    return crosscase.also_in(v.checks)


def gr_seen(value: str) -> str:
    return {"both": "", "report_only": "report only", "statement_only": "statement only"}.get(value, "")


def trail_graph(v, victim: str | None = None, fold: bool = False) -> dict:
    """The trail as boxes and arrows (the same content as app/graph.dot): the page lays them out in columns."""
    rule = v.rule.value if v.rule else "sequence"
    holds = {a.entity_id: a for a in v.splits.get(rule, [])}
    serious_t = {t for k in v.serious for t in k.transfer_ids}
    serious_e = {e for k in v.serious for e in k.entity_ids}
    shown = gr._shown(v, victim, fold)
    used = {t.from_entity for t in shown} | {t.to_entity for t in shown}
    victim_of = gr._victims_by_account(v)
    nodes = []
    for eid in sorted(used):
        e = v.entities.get(eid)
        cls = e.party_class.value if e else "unknown"
        node = {"id": eid, "name": v.entity_name(eid), "cls": cls, "lines": [], "hold": None, "dashed": False,
                "serious": eid in serious_e, "full": ", ".join((e.accounts + e.upi_ids) if e else []) or eid,
                "also": _also(v).get(eid, [])}
        if cls == "victim":
            x = victim_of.get(eid)
            if x:
                node["lines"].append(f"loss {rs(x.loss_net_paise)}")
                node["victim"] = x.victim_id
            node["col"] = 0
        elif cls == "cashout_point":
            node["lines"].append("cash out, not recoverable")
            node["col"] = 99
        else:
            st_ = v.statement_for(eid)
            if e and e.layer:
                node["lines"].append(f"layer {e.layer}" + ("" if st_ else ", no statement yet"))
            node["dashed"] = not st_
            a = holds.get(eid)
            if a is not None and a.hold_paise:
                node["hold"] = ("hold " if a.hold_kind.value == "exact" else "hold up to ") + rs(a.hold_paise)
            node["col"] = e.layer if e and e.layer else 50
        nodes.append(node)
    edges = []
    for t in sorted(shown, key=lambda x: x.order_key):
        edges.append({"id": t.transfer_id, "from": t.from_entity, "to": t.to_entity, "amount": rs(t.amount_paise),
                      "time": gr._hm(t.ts) if t.ts else "", "ok": t.status.value == "ok",
                      "status": t.status.value, "dashed": t.status.value == "ok" and t.seen_in.value == "report_only",
                      "serious": t.transfer_id in serious_t})
    return {"nodes": nodes, "edges": edges, "rule": cs.rule_name(rule)}


# ------------------------------------------------------------------ the bank's own holds (holdcheck, WP1)

BANK_HOLD_TAIL = {"over": "Above it", "above_ceiling": "Above it", "under": "Not held"}


def bank_hold_lines(v) -> dict[str, dict]:
    """entity id -> the line the Approve and Split steps show under the account, when the trail report says the bank
    holds money in it: "Bank holds ₹45,000 · Victim money ₹8,000 · Above it ₹37,000", with the hold rows."""
    from sakshya_trail import holdcheck  # here, so the import block is left as it is
    out = {}
    for h in holdcheck.for_case(v.store):
        if not h.entity_id or h.victim_paise is None:
            continue                                   # not in the trail: the check on the trail report says so
        held = rs(h.bank_holds_paise) if h.bank_holds_paise is not None else "an amount not printed"
        victim = ("Victim money at most " if h.hold_kind == "ceiling" else "Victim money ") + rs(h.victim_paise)
        diff = h.difference_paise
        tail = (f"{BANK_HOLD_TAIL[h.situation]} {rs(abs(diff))}" if h.situation in BANK_HOLD_TAIL
                else "The same" if h.situation == "equal" else "Within it" if h.situation == "within_ceiling"
                else "Not compared")
        out[h.entity_id] = {"text": f"Bank holds {held} · {victim} · {tail}", "situation": h.situation,
                            "tone": "quiet" if h.situation in ("equal", "within_ceiling") else "warn",
                            "sources": sources(h.sources)}
    return out


def _with_bank_holds(items: list[dict], v, key: str) -> None:
    """Adds each account's bank hold line (or None) to the items the page draws, by the entity id under `key`."""
    lines = bank_hold_lines(v)
    for x in items:
        x["bank_hold"] = lines.get(x[key])


# ------------------------------------------------------------------ step 4: approve

def approve_body(v) -> dict:
    latest = v.store.latest_decisions()
    pays = []
    for p in v.payments:
        d = p.decision
        pays.append({"id": p.transfer_id, "victim_id": p.victim_id, "victim": sp._victim(v, p.victim_id),
                     "amount": rs(p.amount_paise), "utr": p.utr or "none", "from": v.entity_name(p.from_entity),
                     "to": v.entity_name(p.to_entity), "hover": f"{p.from_entity} to {p.to_entity}",
                     "when": when(p.ts), "ack": p.ack or "not known", "state": W(sp.PAY_WORD[p.state]),
                     "raw_state": p.state,
                     "decided": (f"{d.decided_by}, {when(d.decided_at)}" + (f": {d.note}" if d.note else ""))
                     if d else None, "sources": sources(p.sources)})
    unsettled = [p for p in v.payments if p.state in ("proposed", "changed")]
    by_id = {t.transfer_id: t for t in v.transfers}
    holds = []
    for h in v.holds:
        d = latest.get(("hold", h.hc_id))
        split = next((a for a in v.splits.get(h.rule.value, []) if a.entity_id == h.entity_id), None)
        srcs = list(split.sources if split else []) + [x for tid in h.supporting_transfers
                                                       for x in (by_id[tid].sources if tid in by_id else [])]
        holds.append({"id": h.hc_id, "rule": h.rule.value, "entity_id": h.entity_id,
                      "name": v.entity_name(h.entity_id), "full": h.entity_id, "amount": rs(h.amount_paise),
                      "paise": h.amount_paise, "kind": W("Exact") if h.hold_kind.value == "exact" else W("Up to"),
                      "hold_kind": h.hold_kind.value, "status": W(ap.HOLD_WORD[h.status]), "raw": h.status.value,
                      "came_in": ap.payments_into(v, h.supporting_transfers),
                      "stale": ap.stale_words(h.stale_reason) if h.stale_reason else None,
                      "decided": (f"{d.decided_by}, {when(d.decided_at)}" + (f": {d.note}" if d.note else ""))
                      if d else None, "sources": sources(srcs, 12),
                      "can_approve": h.status != HoldCandidateStatus.approved and bool(h.amount_paise),
                      "approve_label": "Approve" if h.status == HoldCandidateStatus.proposed else "Approve again",
                      "can_reject": h.status != HoldCandidateStatus.rejected})
    total = sum(h.amount_paise for h in v.holds if h.status == HoldCandidateStatus.approved)
    _with_bank_holds(holds, v, "entity_id")
    return {"payments": pays, "unsettled": len(unsettled), "holds": holds,
            "approved_total": rs(total), "approved": sum(h.status == HoldCandidateStatus.approved for h in v.holds)}


# ------------------------------------------------------------------ step 6: recommendation

def split_body(v) -> dict:
    unconfirmed = [p for p in v.payments if p.state in ("proposed", "changed")]
    note = None
    if not any(p.state == "confirmed" for p in v.payments):
        note = ("Every victim payment is excluded, so no money is traced to a victim. Confirm one again in step 4, "
                "Approve." if v.payments else "No payment from a victim was found in the trail, so no money is traced "
                "to a victim yet. The victims' payments come from the complaints' UTRs in the trail report.")
    rules = []
    for rule in ("sequence", "pro_rata"):
        name, help_ = sp.RULES[rule]
        splits = [a for a in v.splits.get(rule, []) if a.hold_paise or a.composition]
        exact = sum(a.hold_paise for a in splits if a.hold_kind.value == "exact")
        ceiling = sum(a.hold_paise for a in splits if a.hold_kind.value == "ceiling")
        rows = []
        for a in sorted(splits, key=lambda x: -x.hold_paise):
            if not a.hold_paise:
                continue
            parts = [{"text": f"{sp._victim(v, c.source)} {rs(c.amount_paise)}", "quiet": False}
                     for c in a.composition if c.source not in ("genuine", "other")]
            parts += [{"text": f"{'not the victims’' if c.source == 'genuine' else 'other senders'} "
                               f"{rs(c.amount_paise)}", "quiet": True}
                      for c in a.composition if c.source in ("genuine", "other")]
            rows.append({"account": v.entity_name(a.entity_id), "full": a.entity_id, "hold": rs(a.hold_paise),
                         "kind": W("Exact") if a.hold_kind.value == "exact" else W("Up to"), "parts": parts,
                         "assumed": ", ".join(v.entity_name(x) for x in a.assumed_via) if a.assumed_via else None,
                         "sources": sources(a.sources, 12)})
        shares = [{"victim": sp._victim(v, s.victim_id), "share": rs(s.total_paise),
                   "cashed": rs(s.cashed_out_paise), "ceiling": rs(s.ceiling_paise)} for s in v.shares.get(rule, [])]
        rules.append({"key": rule, "name": name, "about": help_, "in_use": bool(v.rule and v.rule.value == rule),
                      "exact": rs(exact), "ceiling": rs(ceiling) if ceiling else None, "rows": rows, "shares": shares})
    _with_bank_holds([row for r in rules for row in r["rows"]], v, "full")
    shown = v.rule.value if v.rule else "sequence"
    working = [{"title": f"{v.entity_name(a.entity_id)}: hold {rs(a.hold_paise)}"
                + (" (up to)" if a.hold_kind.value == "ceiling" else ""),
                "lines": [prose(w) for w in a.working], "sources": sources(a.sources, 4)}
               for a in v.splits.get(shown, []) if a.working]
    return {"unconfirmed": len(unconfirmed), "note": note, "rules": rules, "chosen": v.rule.value if v.rule else None,
            "working_rule": cs.rule_name(shown), "working": working}


# ------------------------------------------------------------------ step 5: report

def track_hashes(o: Open) -> None:
    """Every case copy is hashed again when the Report opens (as in the app): a copy that changed or went missing and
    is not yet known gets the serious HASH_CHANGED check and a line in the process log."""
    v = o.v
    changed = rp.hash_changes(v)
    known = {s.evidence_id for k in v.checks if k.code == CheckCode.HASH_CHANGED for s in k.sources}
    new = {eid: now for eid, now in changed.items() if eid not in known}
    if not new:
        return
    intake.verify_copies(o.store)
    names = ", ".join(v.ev(eid).file for eid in new)
    log.record(v.meta.case_id, o.store.revision(), "integrity", "hash_changed",
               f"Hashed again when the report opened: {names} no longer hash(es) as when added; the papers are "
               "provisional until the file is added again.", counts=(len(new), 0, len(new), 0),
               runs_dir=o.store.runs_dir)
    o.reload()


def report_body(v) -> dict:
    papers = None
    if any(h.status.value == "approved" for h in v.holds):
        ps = v.papers
        entry = next((e for e in reversed(v.log) if e.action == "draft_papers"), None)
        save_id = v.drafts[0].draft_id.split("-")[0] if v.drafts else ""
        reasons = [prose(r) for r in (ps[0].provisional if ps else [])]
        if not v.drafts:
            saved = {"word": None, "text": "Not saved yet."}
        elif v.papers_outdated:
            saved = {"word": W("Changed", "The case changed after the papers were saved: what the papers would say now "
                                          "is different from the saved files."),
                     "text": f"Saved as {save_id}" + (f" at {when(entry.ts)}" if entry else "")
                     + "; the case changed since. Save them again."}
        else:
            saved = {"word": W("Saved"), "text": f"As {save_id}" + (f" at {when(entry.ts)}" if entry else "")
                     + (", provisional" if reasons else "") + ", in the case folder papers/."}
        rows = []
        for n, p in enumerate(ps):
            if p.paper_type == PaperType.s63_part_a:
                frm = "Every file of the case, with its full SHA-256 hash"
            else:
                names = [v.entity_name(hc.split(":", 1)[1]) for hc in p.from_approved]
                frm = "From the approved " + ("hold on " if len(names) == 1 else "holds on ") + ", ".join(names)
            rows.append({"n": n, "title": pp.screen_money(prose(p.title)), "from": frm,
                         "marks": f"{plural(len(p.verify_marks), 'legal phrase')} to verify, "
                                  f"{plural(len(p.gaps), 'fact')} to fill in by hand",
                         "file": pp.word_file(v.meta.case_id, n, p)[0]})
        papers = {"reasons": reasons, "saved": saved, "save_main": not v.drafts or bool(v.papers_outdated),
                  "rows": rows}
    last = next((e for e in reversed(v.log) if e.action == "hash_check"), None)
    changed = rp.hash_changes(v)
    return {"court": rp.court(v), "integrity": rp.integrity(v), "papers": papers,
            "hashes": {"files": len(v.evidence), "changed": len(changed),
                       "last_check": when(last.ts) if last else None},
            "chain_ok": log.chain_ok(v.meta.case_id, v.store.runs_dir)}


# ------------------------------------------------------------------ checks and the log

def _groups(v) -> list[dict]:
    """The checks as the officer reads them (frame.group_checks), only those the website shows (check_place)."""
    hide = check_place.waiting(v)
    return [g for g in frame.group_checks(v) if check_place.is_shown(g["check"], hide)]


def checks_body(v) -> dict:
    """The checks shown, by severity: the cases list uses the serious ones (there is no separate checks page)."""
    groups = _groups(v)
    out = {"serious": [], "warn": [], "note": []}
    for g in groups:
        sev = {Severity.serious: "serious", Severity.warn: "warn", Severity.info: "note"}[g["check"].severity]
        out[sev].append(check_json(g["check"], g["rules"], g.get("sources")))
    return out


def log_body(v) -> dict:
    rows = []
    for e in reversed(v.log):
        rows.append({"when": when(e.ts), "by": W("Officer" if e.actor.value == "officer" else "Tool",
                                                 "Who did this step", "strong" if e.actor.value == "officer" else None),
                     "text": prose(e.plain_en), "files": ", ".join(f"{f.evidence_id} {short(f.sha256)}"
                                                                   for f in e.files)})
    return {"chain_ok": log.chain_ok(v.meta.case_id, v.store.runs_dir), "rows": rows}


def words_body() -> list:
    return [W(w) for w in look.WORDS]


# ------------------------------------------------------------------ source viewer

def _verified(e) -> bytes | None:
    """The case copy's bytes, only when they still hash as when the file was added (never show changed bytes)."""
    try:
        data = Path(e.stored_path).read_bytes()
    except OSError:
        return None
    return data if hashlib.sha256(data).hexdigest() == e.sha256 else None


def source_body(v, s: Source) -> dict:
    ev = v.ev(s.evidence_id)
    if ev is None:
        return {"place": frame.place(s), "missing": f"{s.file} is not in this case any more."}
    base = {"place": frame.place(s), "evidence_id": ev.evidence_id, "kind": cs.KIND_NAMES.get(ev.kind, "file"),
            "sha": ev.sha256, "added": when(ev.added_at), "file": ev.file,
            "download": f"/api/case/{v.meta.case_id}/original/{ev.evidence_id}"}
    data = _verified(ev)
    if data is None:
        exists = Path(ev.stored_path).is_file()
        return {**base, "changed": "The case copy of this file " + (
            "changed after it was added (its sha256 differs)" if exists else "is missing")
            + ", so it is not shown. See the checks (HASH_CHANGED); add the file as received again."}
    suffix = Path(ev.stored_path).suffix.lower()
    box = ",".join(str(int(x)) for x in s.bbox) if s.bbox else ""
    if suffix in tables.TABLE_SUFFIXES:
        try:
            sheets = tables.load_bytes(data, suffix)
        except Exception as exc:  # noqa: BLE001 - shown only
            return {**base, "view": {"type": "none", "text": f"The file cannot be shown ({type(exc).__name__})."}}
        sheet = next((x for x in sheets if x[0] == s.sheet), sheets[0] if sheets else None)
        if sheet is None:
            return {**base, "view": {"type": "none", "text": "The file has no rows."}}
        rows = sheet[1]
        near = [r for r in rows if abs(r[0] - s.row) <= 6] if s.row else rows[:16]
        hit = next((cells for n, cells in near if n == s.row), None) if s.row else None
        width = max((len(c) for _, c in near), default=0)
        return {**base, "view": {"type": "table", "sheet": sheet[0], "hit_row": s.row,
                                 "hit": [frame._cell(c) for c in hit if c not in (None, "")] if hit else None,
                                 "rows": [[n, [frame._cell(c) for c in cells] + [""] * (width - len(cells))]
                                          for n, cells in near]}}
    if suffix in intake.IMAGE_SUFFIXES:
        return {**base, "view": {"type": "picture", "url": f"/api/case/{v.meta.case_id}/image/{ev.evidence_id}"
                                                          + (f"?box={box}" if box else ""), "boxed": bool(box)}}
    if suffix == ".pdf":
        try:
            import pdfplumber
            with pdfplumber.open(io.BytesIO(data)) as pdf:
                count = len(pdf.pages)
        except Exception as exc:  # noqa: BLE001 - shown only
            return {**base, "view": {"type": "none", "text": f"The page cannot be shown ({type(exc).__name__})."}}
        return {**base, "view": {"type": "pdf", "pages": count, "page": min(max(1, s.page or 1), count),
                                 "src_page": s.page, "box": box,
                                 "url": f"/api/case/{v.meta.case_id}/page/{ev.evidence_id}"}}
    return {**base, "view": {"type": "none", "text": "No preview for this type of file. The copy in the case is the "
                                                     "file as received (its sha256 is above)."}}


def picture_png(e, boxes: list, width: int = 3, page: int = 1) -> bytes:
    """The screenshot with a box round each value read. A PDF kept as a screenshot is its page drawn (the boxes in
    PDF points, as read.screenshot keeps them); an iPhone HEIC photo is shown upright as PNG, as it was read."""
    from PIL import Image, ImageDraw

    suffix = Path(e.stored_path).suffix.lower()
    if suffix == ".pdf":
        return page_png(e, page, boxes)
    data = _verified(e)
    if data is None:
        raise Refused("The case copy changed or is missing; it is not shown.")
    if suffix in intake.HEIF_SUFFIXES:
        try:
            data = anyfile.picture_png(data)
        except Exception as exc:  # noqa: BLE001 - shown only; reading said why it could not be read
            raise Refused(f"The picture cannot be opened ({type(exc).__name__}).") from exc
    problem, _ = claims.picture_problem(data)
    if problem:
        raise Refused(f"The picture {problem['message']}.")
    im = Image.open(io.BytesIO(data), formats=claims.FORMATS)
    im.seek(0)
    im = im.convert("RGB")
    draw = ImageDraw.Draw(im)
    for x0, y0, x1, y1 in boxes:
        draw.rectangle((x0 - 4, y0 - 4, x1 + 4, y1 + 4), outline=(230, 160, 0), width=width + 1)
        draw.rectangle((x0 - 2, y0 - 2, x1 + 2, y1 + 2), outline=(20, 24, 27), width=1)
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


def ela_png(e) -> bytes:
    """authentic.ela_picture() of a case picture as PNG, only from bytes that still hash as when it was added."""
    from sakshya_trail import authentic

    data = _verified(e)
    if data is None:
        raise Refused("The case copy changed or is missing; it is not shown.")
    problem, _ = claims.picture_problem(data)
    if problem:
        raise Refused(f"The picture {problem['message']}.")
    out = io.BytesIO()
    authentic.ela_picture(data).save(out, "PNG")
    return out.getvalue()


def page_png(e, page: int, boxes: list) -> bytes:
    import pdfplumber

    data = _verified(e)
    if data is None:
        raise Refused("The case copy changed or is missing; it is not shown.")
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        page = min(max(1, page), len(pdf.pages))
        pg = pdf.pages[page - 1]
        img = pg.to_image(resolution=pdfread.fit_dpi(pg.width, pg.height, 110, pdfread.PREVIEW_PIXELS))
        for x0, top, x1, bottom in boxes:
            img.draw_rect((max(0, x0 - 3), max(0, top - 2), x1 + 3, bottom + 2), stroke=(230, 160, 0),
                          stroke_width=3, fill=None)
        out = io.BytesIO()
        img.annotated.save(out, "PNG")
        return out.getvalue()


# ------------------------------------------------------------------ officer actions

def act(o: Open, body: dict) -> dict:
    """One officer action, through the engine, with the officer's name; the trail and split are worked out again
    when numbers may change (as frame.Ctx.do). An action the engine refuses says why and changes nothing."""
    by = str(body.get("by") or "").strip()
    name = body.get("action")
    if not by and name != "read_new":                 # reading new files records no decision (as in the app)
        raise Refused("Nothing recorded: enter your name at the top (Officer) first.")
    s, v = o.store, o.v
    reason = str(body.get("reason") or "").strip()
    recompute, advance = True, None

    def need_reason():
        if not reason:
            raise Refused("Nothing recorded: give a reason.")

    if name == "read_new":
        new, unchanged = cs.read_new(s)
        return {"message": f"{plural(new, 'new file')} read" + (f"; {plural(unchanged, 'file')} unchanged."
                                                                    if unchanged else ".")}
    if name == "remove_file":
        need_reason()
        e = v.ev(body["evidence_id"])
        review.remove_file(s, e.evidence_id, by, reason)
        message = f"{e.file} was taken out of the case; its copy is kept on record."
    elif name == "set_kind":
        e = v.ev(body["evidence_id"])
        kind = EvidenceKind(body["kind"])
        money = e.kind in read.READ_KINDS or kind in read.READ_KINDS   # a statement, report, complaint or picture
        review.set_kind(s, e.evidence_id, kind.value, by)
        if money:
            pipeline.reread(s, only={e.evidence_id})    # that file alone: the others keep their readings
            message = f"{e.file} is now a {cs.KIND_NAMES.get(kind, 'file').lower()}; that file was read again."
        else:                                           # KYC, call records, a log, a chat, other: kept, never read,
            recompute = False                           # so no reading and no money changes
            message = f"{e.file} is now a {cs.KIND_NAMES.get(kind, 'file').lower()}; nothing in the trail changes."
        advance = e.evidence_id
    elif name == "confirm_statement":
        e = v.ev(body["evidence_id"])
        review.confirm_statements(s, by, [body["statement_id"]])
        message, recompute, advance = f"{e.file}: confirmed as read.", False, e.evidence_id
    elif name == "correct_row":
        need_reason()
        e = v.ev(body["evidence_id"])
        used = {x.obs_id: x for x in review.rows_as_decided(s)[0]}
        row = used.get(body["obs_id"]) or s.get("observations", body["obs_id"])
        values, problem = rd.row_values(row, body.get("utr", ""), body.get("amount", ""), body.get("ts", ""),
                                        need=True)
        if problem:
            raise Refused(problem[:1].upper() + problem[1:] + ".")
        if not values:
            raise Refused("Nothing was changed.")
        review.correct_row(s, row.obs_id, values, by, reason)
        message = (f"{rd.where_text(row).capitalize()} of {e.file} corrected "
                   f"({', '.join(rd.FIELD_NAMES.get(k, k) for k in values)}).")
        advance = e.evidence_id
    elif name == "reject_row":
        need_reason()
        e = v.ev(body["evidence_id"])
        row = s.get("observations", body["obs_id"])
        review.reject_row(s, row.obs_id, by, reason)
        message, advance = f"{rd.where_text(row).capitalize()} of {e.file} is left out of the trail.", e.evidence_id
    elif name in ("confirm_claim", "reject_claim"):
        e = v.ev(body["evidence_id"])
        if name == "reject_claim":
            need_reason()
        review.decide_claim(s, body["obs_id"], "confirm" if name == "confirm_claim" else "reject", by,
                            note=reason if name == "reject_claim" else "")
        message = (f"{e.file}: the reading is rejected." if name == "reject_claim"
                   else f"{e.file}: the {'account named' if body.get('chat') else 'payment shown'} is confirmed as "
                        "read.")
        advance = e.evidence_id
    elif name == "correct_claim":
        need_reason()
        e = v.ev(body["evidence_id"])
        read_as = s.get("observations", body["obs_id"])
        if body.get("chat"):
            vals = (read_as.utr or "", rd._plain(read_as.amount_paise), rd.time_text(read_as.ts),
                    read_as.claim_payer_upi or read_as.claim_payer_acct or "", body.get("payee", ""))
        else:
            vals = tuple(body.get(k, "") for k in ("utr", "amount", "ts", "payer", "payee"))
        value, problem = rd.claim_values(read_as, *vals)
        if problem:
            raise Refused(problem[:1].upper() + problem[1:] + ".")
        if not value:
            raise Refused("These are the values as read. To keep them, use Confirm as read.")
        review.decide_claim(s, read_as.obs_id, "correct", by, value=value, note=reason)
        message = f"{e.file}: the {'account named' if body.get('chat') else 'payment shown'} is corrected."
        advance = e.evidence_id
    elif name == "type_payment":
        e = v.ev(body["evidence_id"])
        paise, p1 = rd.parse_amount(body.get("amount", ""))
        iso, p2 = rd.parse_time(body.get("ts", ""))
        ack = str(body.get("ack") or "").strip()
        problem = p1 or p2
        if ack and not (ack.isdigit() and len(ack) == 14):
            problem = problem or f"'{ack}' is not a 14-digit acknowledgement number"
        value = {k: x for k, x in {"utr": str(body.get("utr") or "").strip() or None, "amount_paise": paise,
                                   "ts": iso, "payer": str(body.get("payer") or "").strip() or None,
                                   "payee": str(body.get("payee") or "").strip() or None,
                                   "ack": ack or None}.items() if x is not None}
        if problem:
            raise Refused(problem[:1].upper() + problem[1:] + ".")
        if not set(value) - {"ack"}:
            raise Refused("Type at least the UTR or the amount.")
        review.type_payment(s, e.evidence_id, value, by, add=bool(body.get("add")),
                            note=SUGGESTED_NOTE if body.get("from_suggestion") else "")
        message = f"{e.file}: the payment was typed from the {'complaint' if body.get('complaint') else 'picture'}."
        advance = e.evidence_id
    elif name == "type_statement":
        e = v.ev(body["evidence_id"])
        value, problem = rd.statement_value(body.get("account", ""), body.get("bank", ""), body.get("holder", ""),
                                            body.get("opening", ""), body.get("rows") or [])
        if problem:
            raise Refused(problem[:1].upper() + problem[1:] + ".")
        review.type_statement(s, e.evidence_id, value, by)
        pipeline.reread(s, only={e.evidence_id})
        message = f"{e.file}: the statement you typed is read ({len(value['rows'])} rows)."
        advance = e.evidence_id
    elif name == "confirm_payment":
        p = next(p for p in v.payments if p.transfer_id == body["transfer_id"])
        approve.confirm_payment(s, p.transfer_id, p.victim_id, by, ack=p.ack)
        message = f"{sp._victim(v, p.victim_id)}'s payment of {rs(p.amount_paise)} is confirmed."
    elif name == "name_victim":                     # whois: a payment read from the files is a victim's
        t = next((t for t in v.transfers if t.transfer_id == body.get("transfer_id")), None)
        if t is None:
            raise Refused("That payment is not in the case.")
        vid = str(body.get("victim_id") or "").strip() or None
        try:
            approve.name_victim_payment(s, t.transfer_id, by, victim_id=vid, label=str(body.get("label") or ""))
        except ValueError as e:
            raise Refused(f"Not recorded: {e}.") from None
        who = sp._victim(v, vid) if vid else (str(body.get("label") or "").strip() or "a new victim")
        message = f"The payment of {rs(t.amount_paise)} is named as {who}'s payment; the trail and holds follow it."
    elif name == "confirm_all_payments":
        todo = [p for p in v.payments if p.state in ("proposed", "changed")]
        for p in todo:
            approve.confirm_payment(s, p.transfer_id, p.victim_id, by, ack=p.ack)
        message = f"{plural(len(todo), 'victim payment')} confirmed; the holds are worked out again."
    elif name == "exclude_payment":
        need_reason()
        p = next(p for p in v.payments if p.transfer_id == body["transfer_id"])
        approve.withdraw_payment(s, p.transfer_id, by, reason)
        message = f"{sp._victim(v, p.victim_id)}'s payment of {rs(p.amount_paise)} is excluded from the holds."
    elif name == "approve_hold":
        h = next(h for h in v.holds if h.hc_id == body["hc_id"])
        approve.approve_hold(s, h.rule, h.entity_id, by, seen={"amount_paise": h.amount_paise,
                                                               "hold_kind": h.hold_kind.value})
        message, recompute = f"Hold of {rs(h.amount_paise)} on {v.entity_name(h.entity_id)} approved.", False
    elif name == "reject_hold":
        need_reason()
        h = next(h for h in v.holds if h.hc_id == body["hc_id"])
        approve.reject_hold(s, h.rule, h.entity_id, by, reason)
        message, recompute = f"Hold on {v.entity_name(h.entity_id)} not approved.", False
    elif name == "choose_rule":
        rule = Rule(body["rule"])
        approve.choose_rule(s, rule.value, by)
        message, recompute = f"The {cs.rule_name(rule)} rule is recommended to the court.", False
    elif name == "save_papers":
        drafts.save(s, by, v.meta, v.paper_extra)
        message, recompute = f"{plural(len(v.papers), 'paper')} saved in the case folder.", False
    elif name == "hash_check":
        rp._sha_at.cache_clear()
        changed = rp.hash_changes(v)
        message = (f"{by} hashed all {len(v.evidence)} case files again: "
                   + ("every file is the same as when it was added." if not changed else
                      f"{len(changed)} changed or missing: " + ", ".join(v.ev(x).file for x in changed) + "."))
        log.record(v.meta.case_id, s.revision(), "integrity", "hash_check", message,
                   counts=(len(v.evidence), len(v.evidence) - len(changed), len(changed), 0), actor="officer",
                   runs_dir=s.runs_dir)
        if changed:
            intake.verify_copies(s)
        return {"message": message}
    else:
        raise Refused(f"Unknown action {name!r}.")
    if recompute:
        pipeline.recompute(s)
    out = {"message": message}
    if advance:
        v2 = o.reload()
        ids = [e.evidence_id for e in v2.evidence if e.evidence_id not in v2.removed]
        out["next"] = rd.next_to_check(v2, ids, advance)
        out["all_checked"] = out["next"] is None
    return out


# ------------------------------------------------------------------ HTTP

JOB_KINDS = {"read_new": "read_new", "set_kind": "reread", "type_statement": "reread"}   # actions that read files
ROUTES = re.compile(r"^/api/case/(?P<case>[A-Za-z0-9_-]+)(?P<rest>/.*)?$")


class Handler(BaseHTTPRequestHandler):
    server_version = "SakshyaTrail"
    sys_version = ""

    def log_message(self, fmt, *args):            # one quiet line per request
        sys.stderr.write(f"{self.command} {self.path.split('?')[0]}\n")

    # -------------------------------------------------- guards
    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").lower()
        port = self.server.server_address[1]
        return host in (f"localhost:{port}", f"127.0.0.1:{port}")

    def _cookie_name(self) -> str:
        return f"sakshya_session_{self.server.server_address[1]}"

    def _token(self) -> str | None:
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, val = part.strip().partition("=")
            if k == self._cookie_name():
                return val
        return None

    def _officer(self) -> dict | None:
        return auth.who(self._token())

    def _origin_ok(self) -> bool:
        origin = self.headers.get("Origin")
        port = self.server.server_address[1]
        return origin in (None, f"http://localhost:{port}", f"http://127.0.0.1:{port}")

    # -------------------------------------------------- replies
    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None):
        try:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            for k, val in (extra or {}).items():
                self.send_header(k, val)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True              # the page was closed or reloaded: not an error to report

    def _json(self, obj, code: int = 200):
        self._send(code, json.dumps(obj, default=_json, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _file(self, data: bytes, name: str, ctype: str):
        quoted = urllib.parse.quote(name)
        self._send(200, data, ctype, {"Content-Disposition": f"attachment; filename*=UTF-8''{quoted}"})

    def _error(self, exc: BaseException, step: str, case_id: str):
        token, job_case = self.headers.get("X-Job"), case_id or jobs.SITE    # the loading bar's job, if any
        if isinstance(exc, Refused):
            jobs.attach_error(job_case, token, {"refused": str(exc)}, "refused")
            self._json({"refused": str(exc)}, 400)
            return
        if isinstance(exc, ValueError):           # the engine refuses an action: it says why, nothing changes
            first = "Nothing recorded" if self.command == "POST" else "Not shown"
            jobs.attach_error(job_case, token, {"refused": f"{first}: {exc}."}, "refused")
            self._json({"refused": f"{first}: {exc}."}, 400)
            return
        d = errors.diagnose(exc, step=step, case_id=case_id)  # built once: one report file, one error_id
        err = {"kind": d.kind, "what": d.what, "where": d.where, "likely": d.likely, "todo": d.todo,
               "error_id": d.error_id, "report": d.report}
        jobs.attach_error(job_case, token, err)
        self._json({"error": err}, 500)

    # -------------------------------------------------- GET
    def do_GET(self):  # noqa: N802
        if not self._host_ok():
            self._send(421, b"Open the site at http://localhost", "text/plain")
            return
        url = urllib.parse.urlsplit(self.path)
        q = dict(urllib.parse.parse_qsl(url.query))
        path = url.path
        if not path.startswith("/api/"):
            self._static(path)
            return
        case_id, step = "", "opening"
        officer = self._officer()
        if path == "/api/me":
            self._json({"officer": officer} if officer else {"signin": True, "refused": "Sign in first."},
                       200 if officer else 401)
            return
        if officer is None:
            self._json({"signin": True, "refused": "Sign in first."}, 401)
            return
        try:
            if path == "/api/cases":
                with LOCK:
                    cases, skipped = cs.scan_cases()
                    rows = [case_row(m) for m in cases]
                self._json({"cases": rows, "skipped": [{"folder": a, "why": b} for a, b in skipped],
                            "words": words_body(), "cases_dir": str(cs.cases_dir())})
                return
            if path == "/api/formats":                 # the file types a case takes, for both uploads (one list)
                self._json(formats_body())
                return
            if path == "/api/incoming/look":           # Open a new case: what arrived of the picked folder
                try:
                    with LOCK:
                        self._json({**incoming.look(q.get("folder", "")), "defaults": incoming.defaults()})
                except incoming.Refused as exc:
                    self._json({"refused": str(exc)}, 400)
                return
            if path == "/api/progress":                # every running job (a reloaded page); never takes LOCK
                self._json({"jobs": jobs.running()})
                return
            m = ROUTES.match(path)
            if not m:
                raise Refused("No such page.")
            case_id, rest = m.group("case"), m.group("rest") or "/"
            if rest == "/opening":
                meta = find_meta(case_id)
                first, pictures = cs.first_open(case_id)
                # only "Loading" and the FIR while a case opens (uv, 23 Dec), not what is being copied and read
                self._json({"first": first, "pictures": pictures,
                            "message": f"Loading FIR {meta.fir_no}/{meta.fir_year}…"})
                return
            if rest == "/progress":                    # the loading bar: in memory, never takes LOCK or a store
                self._json(jobs.snapshot(case_id, q.get("job")))
                return
            with LOCK:
                # a first open reads the case folder: its job shows once the engine plans the reading
                with jobs.track(case_id, "first_open", self.headers.get("X-Job"), lazy=True):
                    o = Open(case_id)
                with o:
                    self._get(o, rest, q)
        except Exception as exc:  # noqa: BLE001 - every error is a plain diagnosis
            self._error(exc, step, case_id)

    def _get(self, o: Open, rest: str, q: dict):
        v = o.v
        parts = [p for p in rest.split("/") if p]
        what = parts[0] if parts else "head"
        if what == "head":
            self._json({"head": head(v)})
        elif what == "step":
            key = parts[1] if len(parts) > 1 else "files"
            if key not in STEP_ORDER:
                raise Refused("No such step.")
            if key == "papers":
                track_hashes(o)
                v = o.v
            body = {"files": lambda: files_body(v), "readings": lambda: readings_body(v),
                    "trail": lambda: trail_body(v, q.get("victim") or None), "approve": lambda: approve_body(v),
                    "papers": lambda: report_body(v), "split": lambda: split_body(v)}[key]()
            self._json({"head": head(v), "body": body})
        elif what == "reading":
            self._json(reading_panel(o.store, v, parts[1]))
        elif what == "whois":                          # who is the victim: search, suggestions, the situation
            self._json(whois_body(o.store, v, q))
        elif what == "log":
            self._json(log_body(v))
        elif what == "developer":
            self._json(developer_body(v))
        elif what == "source":
            s = Source.model_validate(json.loads(q.get("s", "{}")))
            self._json(source_body(v, s))
        elif what == "picture":                        # the reading panel: every box read on the picture
            e = v.ev(parts[1])
            obs = [x for x in v.observations
                   if x.kind == ObservationKind.claim and x.source.evidence_id == e.evidence_id]
            srcs = [s for x in obs for s in x.field_sources.values() if s.bbox]
            page = min((s.page for s in srcs if s.page), default=1)       # a PDF screenshot: the page read
            boxes = [s.bbox for s in srcs if (s.page or 1) == page]
            self._send(200, picture_png(e, boxes, 2, page=page), "image/png")
        elif what == "image":
            e = v.ev(parts[1])
            box = [int(float(x)) for x in q["box"].split(",")] if q.get("box") else None
            self._send(200, picture_png(e, [box] if box else []), "image/png")
        elif what == "ela":                            # Compare (ELA): a picture for the officer, never a score
            if not self._origin_ok():
                self._send(403, b"Refused: not from this site", "text/plain")
                return
            e = v.ev(parts[1]) if len(parts) > 1 else None
            if (e is None or e.evidence_id in v.removed
                    or Path(e.stored_path).suffix.lower() not in intake.IMAGE_SUFFIXES):
                self._json({"refused": "No picture with that id in this case."}, 404)
                return
            self._send(200, ela_png(e), "image/png")
        elif what == "page":
            e = v.ev(parts[1])
            box = [float(x) for x in q["box"].split(",")] if q.get("box") else None
            page = int(q.get("n", "1"))
            show_box = box if box and page == int(q.get("src_page") or page) else None
            self._send(200, page_png(e, page, [show_box] if show_box else []), "image/png")
        elif what == "original":
            e = v.ev(parts[1])
            data = _verified(e)
            if data is None:
                raise Refused("The case copy changed or is missing; it cannot be downloaded as the file received.")
            self._file(data, Path(e.file).name, "application/octet-stream")
        elif what == "report.html":
            self._file(rp.document(v).encode("utf-8"), f"{v.meta.case_id}_case_report.html", "text/html")
        elif what == "process.html":
            self._file(log.report(v.meta.case_id, v.store.runs_dir).encode("utf-8"),
                       f"{v.meta.case_id}_process_report.html", "text/html")
        elif what == "paper":
            n = int(parts[1])
            papers = v.papers
            if not 0 <= n < len(papers):
                raise Refused("This paper is not drafted any more: the case changed.")
            p = papers[n]
            if len(parts) > 2 and parts[2] == "word":
                fname, mime, make = pp.word_file(v.meta.case_id, n, p)
                self._file(make(), fname, mime)
            else:                                      # read on screen, inside a sandboxed frame
                self._send(200, p.html.encode("utf-8"), "text/html; charset=utf-8",
                           {"Content-Security-Policy": "sandbox; default-src 'none'; style-src 'unsafe-inline'; "
                                                       "img-src data:; font-src data:"})
        else:
            raise Refused("No such page.")

    # -------------------------------------------------- POST
    def do_POST(self):  # noqa: N802
        if not self._host_ok() or not self._origin_ok():
            self._send(403, b"Refused: not from this site", "text/plain")
            return
        url = urllib.parse.urlsplit(self.path)
        q = dict(urllib.parse.parse_qsl(url.query))
        if url.path in ("/api/signin", "/api/signout"):
            self._sign(url.path)
            return
        officer = self._officer()
        if officer is None:                            # read what was sent, so the reply is not cut off
            self.rfile.read(min(int(self.headers.get("Content-Length") or 0), cs.MAX_UPLOAD + 1024))
            self._json({"signin": True, "refused": "Nothing recorded: sign in first."}, 401)
            return
        if url.path == "/api/reset":                   # Developer panel: every case back to Not started
            self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 4096))
            try:
                with LOCK:
                    with jobs.track(jobs.SITE, "reset", self.headers.get("X-Job"), engine=False) as job:
                        where = reset_cases(step=job.count)
                    jobs.clear_cases()
                self._json({"reset": True, "message": "Every case is back to Not started." + (
                    f" The earlier work is kept in {where}." if where else ""),
                    "note": RESET_NOTE})
            except Exception as exc:  # noqa: BLE001 - every error is a plain diagnosis
                self._error(exc, "reset", "")
            return
        if url.path == "/api/remove_case":             # Cases page: take a case off it (moved, never deleted)
            size = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(min(size, 16384)).decode("utf-8") or "{}") if size else {}
                case_id = str(body.get("case_id") or "")
                with LOCK:
                    try:
                        where = cs.remove_case(case_id, officer["name"], str(body.get("reason") or ""))
                    except ValueError as e:
                        raise Refused(f"Not removed: {e}.") from None
                    jobs.clear_cases()
                self._json({"removed": case_id, "message": f"Case {case_id} is removed from the Cases page. Its folder "
                            f"and work are kept in the removed cases folder as {where.name} (nothing was deleted).",
                            "kept_in": str(where)})
            except Exception as exc:  # noqa: BLE001 - every error is a plain diagnosis
                self._error(exc, "remove_case", "")
            return
        if url.path in ("/api/incoming/start", "/api/incoming/file", "/api/incoming/add"):
            # Open a new case: a folder picked in the browser arrives file by file, then becomes a case
            size = int(self.headers.get("Content-Length") or 0)
            try:
                if size > cs.MAX_UPLOAD + 1024:
                    self.rfile.read(cs.MAX_UPLOAD + 1024)
                    raise incoming.Refused(f"{q.get('path', 'A file')} is larger than "
                                           f"{cs.MAX_UPLOAD // 1024 // 1024} MB.")
                data = self.rfile.read(size) if size else b""
                folder = q.get("folder", "")
                with LOCK:
                    if url.path == "/api/incoming/start":
                        self._json({"started": incoming.start(folder)})   # no name: CASE_<date>_<n>
                        return
                    if url.path == "/api/incoming/file":
                        self._json({"saved": q.get("path", ""),
                                    "sha256": incoming.receive(folder, q.get("path", ""), data)})
                        return
                    body = json.loads(data.decode("utf-8") or "{}") if data else {}
                    meta = incoming.add(str(body.get("folder", "")), body, officer["name"])
                self._json({"added": meta.case_id, "message": f"Case {meta.case_id} (FIR {meta.fir_no}/"
                            f"{meta.fir_year}) is added. Open it to read its files."})
            except incoming.Refused as exc:
                self._json({"refused": str(exc)}, 400)
            except Exception as exc:  # noqa: BLE001 - every error is a plain diagnosis
                self._error(exc, "add case", "")
            return
        m = ROUTES.match(url.path)
        case_id = m.group("case") if m else ""
        try:
            if not m:
                raise Refused("No such action.")
            rest = m.group("rest") or ""
            size = int(self.headers.get("Content-Length") or 0)
            if size > cs.MAX_UPLOAD + 1024:
                raise Refused(f"The file is larger than {cs.MAX_UPLOAD // 1024 // 1024} MB.")
            data = self.rfile.read(size) if size else b""
            with LOCK, Open(case_id) as o:
                if rest == "/upload":
                    name, by = q.get("name", ""), officer["name"]
                    _, what = cs.save_upload(o.store, name, data, by)
                    self._json({"saved": what == "saved", "message": what if what != "saved" else
                                f"{cs.safe_name(name)} added; read it with Read new files."})
                elif rest == "/act":
                    if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                        raise Refused("An action is sent as JSON.")
                    body = json.loads(data.decode("utf-8") or "{}")
                    body["by"] = officer["name"]           # the signed-in officer, never a name the page sends
                    kind = JOB_KINDS.get(body.get("action"))  # a reading: the loading bar follows it
                    with jobs.track(case_id, kind, self.headers.get("X-Job")) if kind else nullcontext():
                        out = act(o, body)
                    self._json(out)
                else:
                    raise Refused("No such action.")
        except Exception as exc:  # noqa: BLE001 - every error is a plain diagnosis
            self._error(exc, "action", case_id)

    def _sign(self, path: str):
        """Sign in (officer ID and password, as JSON) or out; the session lives in an HttpOnly cookie."""
        cookie = self._cookie_name()
        if path == "/api/signout":
            auth.end(self._token())
            self._send(200, b'{"signed_out": true}', "application/json",
                       {"Set-Cookie": f"{cookie}=; Max-Age=0; Path=/; HttpOnly; SameSite=Strict"})
            return
        try:
            size = min(int(self.headers.get("Content-Length") or 0), 4096)
            body = json.loads(self.rfile.read(size).decode("utf-8") or "{}") if size else {}
            officer = auth.check(str(body.get("id", "")), str(body.get("password", "")))
        except ValueError as exc:
            self._json({"refused": f"Not signed in: {exc}."}, 429)
            return
        if officer is None:
            self._json({"refused": "The officer ID or the password is wrong."}, 401)
            return
        token = auth.start(officer)
        self._send(200, json.dumps({"officer": officer}, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8",
                   {"Set-Cookie": f"{cookie}={token}; Path=/; HttpOnly; SameSite=Strict"})

    # -------------------------------------------------- static files
    def _static(self, path: str):
        if path in ("", "/"):
            path = "/index.html"
        if path.startswith("/fonts/"):
            root, rel = FONTS, path[len("/fonts/"):]
        else:
            root, rel = STATIC, path.lstrip("/")
        target = (root / urllib.parse.unquote(rel)).resolve()
        if root.resolve() not in target.parents or not target.is_file():
            self._send(404, b"Not found", "text/plain")
            return
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "image/svg+xml", "application/json"):
            ctype += "; charset=utf-8"
        extra = {}
        if target.name == "index.html":
            extra["Content-Security-Policy"] = ("default-src 'self'; img-src 'self' data: blob:; "
                                                "style-src 'self' 'unsafe-inline'; "
                                                "script-src 'self'; frame-src 'self'; object-src 'none'; "
                                                "base-uri 'none'; form-action 'none'")
        self._send(200, target.read_bytes(), ctype, extra)


def developer_body(v) -> dict:
    """For the team only (the app's Developer panel): expected holds against computed, OCR timings, counts."""
    truth = frame.TRUTH / f"{v.meta.case_id}.json"
    rows = []
    if truth.is_file():
        want = json.loads(truth.read_text(encoding="utf-8"))["splits"]
        for rule in ("sequence", "pro_rata"):
            got = {a.entity_id: a for a in v.splits.get(rule, [])}
            for h in want[rule]["holds"]:
                a = got.get(h["account_or_upi"])
                same = a is not None and a.hold_paise == h["hold_paise"] and a.hold_kind.value == h["hold_kind"]
                rows.append([cs.rule_name(rule), h["account_or_upi"], rs(h["hold_paise"]),
                             rs(a.hold_paise) if a else "-", "same" if same else "differs"])
    return {"truth": rows, "reset_note": RESET_NOTE,
            "ocr": [f"{s.evidence_id}: {s.engine or 'no engine'} {(s.engine_model or '')[:60]}, {s.seconds:.1f} s"
                    + (" (cache)" if s.from_cache else "") for s in v.screens],
            "counts": f"{len(v.evidence)} files, {len(v.observations)} rows read, {len(v.transfers)} payments, "
                      f"{len(v.entities)} accounts, {len(v.checks)} checks, {len(v.decisions)} decisions, "
                      f"{len(v.log)} log lines."}


KEEP_EARLIER = 5                          # how many earlier start-ups' case work stays in runs/_earlier


def fresh_start(say=print) -> None:
    """Before the website opens: read every case once in a scratch folder (fills the reading cache; that run's log
    is thrown away with the folder), then set each case's earlier work aside in runs/_earlier/<time>/ so every case
    opens as Not started, with an empty log. Nothing is deleted except the oldest set-aside folders."""
    n = index_every_case(say)
    earlier = set_aside()
    say(f"  {n} cases ready, each Not started" + (f"; earlier work kept in {earlier}" if earlier else ""),
        flush=True)


def index_every_case(say=None, step=None) -> int:
    """Read every case once in a scratch folder (warms the reading cache; that run's stores and log go with the
    folder) and build the real cross-case index (runs/index.sqlite) from those reads, so a case shows its links
    to the other cases the first time it is opened. Returns how many cases were read. say: the console count at
    start-up; step(i, n): case i of n is starting (Reset's loading bar). Neither writes to any log."""
    cases, _ = cs.scan_cases()
    with tempfile.TemporaryDirectory(prefix="sakshya_warm_", ignore_cleanup_errors=True) as tmp:
        for i, m in enumerate(cases, 1):
            if say:
                say(f"  Getting the cases ready: {i} of {len(cases)}", flush=True)
            if step:
                step(i, len(cases))
            store, _ = pipeline.run_folder(cs.cases_dir() / m.case_id, runs_dir=Path(tmp))
            store.close()
        crosscase.rebuild(cs.runs_dir(), from_dir=Path(tmp))
    return len(cases)


def reset_cases(step=None) -> Path | None:
    """The Developer panel's Reset: every case's work set aside (set_aside), the reading cache set aside too (so every
    picture is read again), the cases added on the website (Open a new case) set aside too, so their folders can be
    picked and added again; then the cross-case index built again from the cases in the case folder, so no link to
    work that was set aside or a case that is gone stays. Start-up (fresh_start) keeps the cache."""
    where = set_aside()
    cache = claims.CACHE_DIR                          # only a cache inside the runs folder being reset (the default)
    if cache.parent.resolve() == cs.runs_dir().resolve() and cache.is_dir() and any(cache.iterdir()):
        where = where or cs.runs_dir() / "_earlier" / datetime.now().strftime("%Y%m%d-%H%M%S")
        where.mkdir(parents=True, exist_ok=True)
        try:
            shutil.move(str(cache), str(where / "ocr_cache"))
        except OSError:                               # a file still open (Windows): clear what can be cleared
            shutil.rmtree(cache, ignore_errors=True)
    added = incoming.added_cases()
    if added:
        where = where or cs.runs_dir() / "_earlier" / datetime.now().strftime("%Y%m%d-%H%M%S")
        for d in added:
            (where / "added_cases").mkdir(parents=True, exist_ok=True)
            shutil.move(str(d), str(where / "added_cases" / d.name))
    index_every_case(step=step)
    return where


RESET_NOTE = ("Reset also sets the reading cache aside (code/data/runs/ocr_cache), so every picture is read again: "
              "the reset takes about as long as the first start of the website.")


def set_aside() -> Path | None:
    """Every case back to Not started: each case's work (its copies, readings, decisions and log) is moved to
    runs/_earlier/<time>/, never deleted; the reading cache stays. Used at start-up (fresh_start) and by the
    Developer panel's Reset (POST /api/reset). Only the oldest set-aside folders beyond KEEP_EARLIER are removed.
    Returns the folder the work went to, or None when there was none."""
    cases, _ = cs.scan_cases()
    runs = cs.runs_dir()
    earlier = runs / "_earlier" / datetime.now().strftime("%Y%m%d-%H%M%S")
    moved = False
    for m in cases:
        for p in [runs / m.case_id, *runs.glob(f"{m.case_id}.sqlite*")]:
            if p.exists():
                earlier.mkdir(parents=True, exist_ok=True)
                shutil.move(str(p), str(earlier / p.name))
                moved = True
    old = sorted((runs / "_earlier").glob("*")) if (runs / "_earlier").is_dir() else []
    for p in old[:-KEEP_EARLIER]:
        shutil.rmtree(p, ignore_errors=True)
    return earlier if moved else None


def main(argv=None) -> None:
    ap_ = argparse.ArgumentParser(description="Sakshya-Trail website on this PC")
    ap_.add_argument("--port", type=int, default=PORT)
    ap_.add_argument("--keep", action="store_true", help="keep each case's work from before (default: start fresh)")
    args = ap_.parse_args(argv)
    if not args.keep:
        print("Getting the cases ready (fresh start) ...", flush=True)
        fresh_start()
    mimetypes.add_type("application/javascript", ".js")
    mimetypes.add_type("font/woff", ".woff")
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"Sakshya-Trail website: http://localhost:{args.port}  (Ctrl+C to stop)", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001 - shown once, plainly
        traceback.print_exc()
        sys.exit(1)
