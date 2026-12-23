"""Open a new case from a folder of files: the website's "Open a new case" (uv, 23 Dec).

The officer clicks Open a new case and the browser's own folder picker opens. They pick the case's folder (complaints,
statements, trail reports, screenshots, other papers; code/data/incoming/ holds the demo ones), wherever it is. The page
sends its files one at a time into a holding folder under the runs folder (start(), receive()), shows what arrived
(look(): the files by kind and the NCRP acknowledgement numbers found in the complaints), and the officer types the FIR
details. add() checks them against the CaseMeta contract, copies the held files into code/data/cases/<case id>/ with
case_meta.json, records who added it and each file's sha256 in the case's process log, and empties the holding folder.
The case then shows as Not started; opening it reads it like any other case (intake, sort, read, trail, split).

Every file type a case uses is taken (sakshya_trail.formats.ACCEPTED: pictures incl. iPhone HEIC, PDF, sheets, Word
and text, emails, ZIP and 7Z); any other is refused with formats.refusal's reason (a video, a RAR, an old .doc), and
the page shows it. ZIP files and emails are copied as they are and taken apart when the case is read (intake), the
same as a ZIP added later with Add files.

Single files can be picked too (23 Dec): the case then gets an automatic name (CASE_<date>_<n>, new_name()). A file
that is not inside a kind's folder (complaints/, statements/, ...) is sorted by what it holds (sort.kind_of, the
same rule the case's own sorting uses) and copied into that kind's folder; anything else (a ZIP, an email, an
unknown file) stays where it came, to be taken apart or sorted when the case is read. When the officer gives no NCRP
acknowledgement number and none is in the complaints' or trail reports' names or first lines, one placeholder is
filled in (placeholder_ack(): 0000 then 10 digits from the case id) so the case can be read; the case folder's
ADDED_MARK and the process log say it was filled in, and the officer can correct case_meta.json later.

The picked folder itself is only read by the browser, never changed. No other case folder is touched: a name that is
on the Cases page already is refused. A case added here carries ADDED_MARK in its folder, so the Developer panel's Reset
can set it aside (never deleted) and it can be added again.

    python -m web.incoming          what is held, waiting for its FIR details
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from datetime import date, datetime
from pathlib import Path

from app import case as cs
from sakshya_trail import formats, log, pipeline, sort
from sakshya_trail.contracts import CaseMeta, EvidenceKind

ADDED_MARK = ".added_from_incoming.json"      # in a case folder: added on the website, so Reset may set it aside
CASE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
ACK = re.compile(r"(?<!\d)\d{14}(?!\d)")       # an NCRP acknowledgement number
SUFFIXES = formats.ACCEPTED
KIND_BY_FOLDER = {"complaints": "complaint", "statements": "statement", "trail_report": "trail report",
                  "screenshots": "screenshot", "other": "other"}
FOLDER_BY_KIND = {EvidenceKind.ncrp_complaint: "complaints", EvidenceKind.statement: "statements",
                  EvidenceKind.trail_report: "trail_report", EvidenceKind.screenshot: "screenshots"}
MAX_FILES = 500
PLACEHOLDER = "0000"                          # a placeholder acknowledgement number starts so; the portal's never do


class Refused(ValueError):
    """A plain reason the folder cannot be added; shown in the form, never a traceback."""


def holding_dir() -> Path:
    """Where a picked folder's files wait for their FIR details: in the runs folder, never in data/."""
    return cs.runs_dir() / "_picked"


def _held(case_id: str) -> Path:
    if not CASE_ID.match(str(case_id or "")):
        raise Refused("The folder's name must start with a letter or digit and use only letters, digits, - and _.")
    return holding_dir() / case_id


def _files(folder: Path) -> list[Path]:
    return [p for p in pipeline.case_files(folder) if p.suffix.lower() in SUFFIXES]


def new_name(day: date | None = None) -> str:
    """CASE_<date>_<n>: the first n not on the Cases page and not held, for files picked without a folder."""
    day = day or date.today()
    n = 1
    while (cs.cases_dir() / f"CASE_{day.isoformat()}_{n}").exists() or (holding_dir() / f"CASE_{day.isoformat()}_{n}"
                                                                         ).exists():
        n += 1
    return f"CASE_{day.isoformat()}_{n}"


def placeholder_ack(case_id: str) -> str:
    """A 14-digit stand-in for a missing NCRP acknowledgement number: 0000 and 10 digits from the case id, so it is
    the same each time for one case and differs between cases (cross-case links do not join two placeholders)."""
    return PLACEHOLDER + str(int(hashlib.sha256(case_id.encode("utf-8")).hexdigest(), 16))[-10:]


def start(case_id: str) -> str:
    """A folder was picked: refuse a name already on the Cases page, else empty its holding folder. No name (single
    files were picked) gets new_name(). Returns the name used."""
    case_id = str(case_id or "").strip() or new_name()
    held = _held(case_id)
    if (cs.cases_dir() / case_id).exists():
        raise Refused(f"A case named {case_id} is already on the Cases page. "
                      "Rename the folder to add it as a new case.")
    shutil.rmtree(held, ignore_errors=True)
    held.mkdir(parents=True)
    return case_id


def receive(case_id: str, rel: str, data: bytes) -> str:
    """One file of the picked folder, at its place inside the folder (complaints/V1.pdf). Returns its sha256."""
    held = _held(case_id)
    if not held.is_dir():
        raise Refused("Pick the case folder again.")
    parts = [p for p in str(rel or "").replace("\\", "/").split("/")]
    if (not parts or len(parts) > 4 or any(not p or p in (".", "..") or p.startswith((".", "~$")) or ":" in p
                                           for p in parts)):
        raise Refused(f"{rel} is not a plain file name inside the folder.")
    if parts == ["case_meta.json"]:
        raise Refused("case_meta.json is written from the FIR details you type, not taken from the folder.")
    reason = formats.refusal(parts[-1])
    if reason:
        raise Refused(f"{rel}: not added ({reason})")
    if len(data) > cs.MAX_UPLOAD:
        raise Refused(f"{rel} is larger than {cs.MAX_UPLOAD // 1024 // 1024} MB.")
    if sum(1 for p in held.rglob("*") if p.is_file()) >= MAX_FILES:
        raise Refused(f"More than {MAX_FILES} files: pick the folder of one case.")
    target = held.joinpath(*parts)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def kind_folder(folder: Path, p: Path) -> str:
    """The kind's folder a held file belongs in: the folder it came in (complaints/, statements/, ...), else what it
    holds by sort.kind_of (the case's own sorting rule), else other. Kept beside the files, so look() and add() sort
    each file once."""
    rel = p.relative_to(folder).parts
    if len(rel) > 1 and rel[0].lower() in KIND_BY_FOLDER:
        return rel[0].lower()
    seen_file = folder / ".kinds.json"
    seen = json.loads(seen_file.read_text(encoding="utf-8")) if seen_file.is_file() else {}
    key = p.relative_to(folder).as_posix()
    if key not in seen:
        try:
            kind = sort.kind_of(p)[0]
        except Exception:  # noqa: BLE001 - a file that cannot be opened is sorted again, with its check, when read
            kind = EvidenceKind.other
        seen[key] = FOLDER_BY_KIND.get(kind, "other")
        seen_file.write_text(json.dumps(seen, indent=1) + "\n", encoding="utf-8")
    return seen[key]


def _trail_ack(p: Path) -> list[str]:
    """The acknowledgement line of a trail report (the reader's own rule: a row starting "Acknowledgement No")."""
    from sakshya_trail import read, tables
    from sakshya_trail.common import norm
    try:
        for _, rows in tables.load(p):
            for _, cells in rows[:read.HEADER_SCAN_ROWS]:
                values = [c for c in cells if c is not None]
                if len(values) >= 2 and norm(values[0]).startswith("acknowledgement no"):
                    return ACK.findall(str(values[1]))
    except Exception:  # noqa: BLE001 - a report that cannot be opened is read later, with its own check
        pass
    return []


def acks(folder: Path) -> list[str]:
    """The NCRP acknowledgement numbers of the folder's complaints and trail reports: from the files' names, else
    from the first page of a complaint PDF or the acknowledgement line of a trail report. The officer checks them in
    the form."""
    found: list[str] = []
    for p in _files(folder):
        kind = kind_folder(folder, p)
        if kind not in ("complaints", "trail_report"):
            continue
        hits = ACK.findall(p.stem)
        if not hits and kind == "complaints" and p.suffix.lower() == ".pdf":
            try:
                import pdfplumber
                with pdfplumber.open(p) as pdf:
                    hits = ACK.findall(pdf.pages[0].extract_text() or "") if pdf.pages else []
            except Exception:  # noqa: BLE001 - a complaint that cannot be opened is read later, with its own check
                hits = []
        if not hits and kind == "trail_report":
            hits = _trail_ack(p)
        found += [h for h in hits[:1] if h not in found]
    return found


def defaults() -> dict:
    """What the form starts with: the station, district, state, IO and sections of the latest case on this PC (one
    station's officer adds its cases), today's date, the next FIR number. The officer changes any of them."""
    cases, _ = cs.scan_cases()
    last = max(cases, key=lambda m: (m.fir_date, m.fir_no), default=None)
    nos = [int(m.fir_no) for m in cases if str(m.fir_no).isdigit() and m.fir_year == date.today().year]
    return {"fir_no": f"{(max(nos) + 1) if nos else 1:04d}", "fir_year": date.today().year,
            "fir_date": date.today().isoformat(),
            **({"police_station": last.police_station, "district": last.district, "state": last.state,
                "io_name": last.io_name, "io_rank": last.io_rank, "offence_sections": ", ".join(last.offence_sections)}
               if last else {})}


def look(case_id: str) -> dict:
    """What arrived of the picked folder: its files by kind and the acknowledgement numbers found."""
    held = _held(case_id)
    if not held.is_dir():
        raise Refused("Pick the case folder again.")
    files = _files(held)
    kinds: dict[str, int] = {}
    for p in files:
        k = KIND_BY_FOLDER[kind_folder(held, p)]
        kinds[k] = kinds.get(k, 0) + 1
    return {"folder": case_id, "files": len(files), "kinds": kinds, "acks": acks(held)}


def _sections(v) -> list[str]:
    items = v if isinstance(v, list) else re.split(r"[,;\n]", str(v or ""))
    return [s.strip() for s in items if s and s.strip()]


def add(folder: str, form: dict, by: str) -> CaseMeta:
    """Copy the picked folder's held files into the case folder as a new case, with the officer's FIR details.
    Refused (with the reason) when a field does not pass the CaseMeta contract, the case is there already, or no
    case file arrived."""
    src = _held(folder)
    case_id = src.name
    if not src.is_dir():
        raise Refused("Pick the case folder again.")
    target = cs.cases_dir() / case_id
    if target.exists():
        raise Refused(f"A case named {case_id} is already on the Cases page.")
    files = _files(src)
    if not files:
        raise Refused(f"{case_id} has no case files (complaints, statements, trail reports, screenshots).")
    fir_no = str(form.get("fir_no", "")).strip()
    try:
        year = int(str(form.get("fir_year", "")).strip())
    except ValueError:
        raise Refused("Give the FIR year as four digits, for example 2026.") from None
    ack_nos = [a for a in re.split(r"[\s,;]+", str(form.get("ncrp_ack_nos", ""))) if a] or acks(src)
    filled = [] if ack_nos else [placeholder_ack(case_id)]
    ack_nos = ack_nos or filled
    name = str(form.get("display_name", "")).strip() or case_id.replace("_", " ")
    fields = {"case_id": case_id, "fir_no": fir_no, "fir_year": year, "fir_date": str(form.get("fir_date", "")).strip(),
              "ncrp_ack_nos": ack_nos, "e_zero_fir": False, "revision": 0,
              "display_name": name if f"FIR {fir_no}" in name else f"{name}, FIR {fir_no}/{year}",
              **{k: str(form.get(k, "")).strip() for k in ("police_station", "district", "state", "io_name",
                                                          "io_rank")},
              "offence_sections": _sections(form.get("offence_sections"))}
    try:
        meta = CaseMeta.model_validate(fields)
    except ValueError as e:
        bad = sorted({str(x.get("loc", ["?"])[0]) for x in getattr(e, "errors", lambda: [])()} or {"a field"})
        raise Refused("Check " + ", ".join(b.replace("_", " ") for b in bad) + ": "
                      + str(e).splitlines()[-1].strip()[:160]) from None
    meta_text = json.dumps(meta.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n"
    tmp = cs.cases_dir() / f".adding_{case_id}"
    shutil.rmtree(tmp, ignore_errors=True)
    hashes = []
    try:
        for p in files:
            rel = p.relative_to(src)
            if ((len(rel.parts) == 1 or rel.parts[0].lower() not in KIND_BY_FOLDER)  # a loose file of a known kind:
                    and kind_folder(src, p) != "other"):                         # to its kind's folder; a ZIP, an
                rel = Path(kind_folder(src, p), *(rel.parts if len(rel.parts) == 1 else rel.parts[1:]))  # email stay
            if (tmp / rel).exists():
                rel = rel.with_name(f"{rel.stem}_{len(hashes) + 1}{rel.suffix}")
            (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, tmp / rel)
            hashes.append((rel.as_posix(), hashlib.sha256((tmp / rel).read_bytes()).hexdigest()))
        (tmp / "case_meta.json").write_text(meta_text, encoding="utf-8")
        mark = {"from": "a folder picked on the website", "by": by, "at": datetime.now().isoformat(timespec="seconds"),
                "files": dict(hashes), "ncrp_ack_nos_filled_in": filled}
        (tmp / ADDED_MARK).write_text(json.dumps(mark, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        tmp.rename(target)                         # the case appears whole, never half copied
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    shutil.rmtree(src, ignore_errors=True)
    log.record(case_id, 0, "intake", "officer_added_case",
               f"{by.strip() or 'The officer (name not given)'} added case {case_id} (FIR {fir_no}/{year}) from a "
               f"folder picked on the website: {len(hashes)} file(s), copied as they were. "
               + "; ".join(f"{r} sha256 {h}" for r, h in hashes) + "."
               + (f" No NCRP acknowledgement number was given or found, so {filled[0]} was filled in as a placeholder "
                  "(not a portal number): correct it in case_meta.json when the complaint's number is known."
                  if filled else ""),
               counts=(len(hashes), len(hashes), 0, 0), actor="officer", runs_dir=cs.runs_dir())
    return meta


def filled_in(case_id: str) -> list[str]:
    """The placeholder acknowledgement numbers filled in when this case was added (none for other cases)."""
    f = cs.cases_dir() / case_id / ADDED_MARK
    try:
        return list(json.loads(f.read_text(encoding="utf-8")).get("ncrp_ack_nos_filled_in") or [])
    except (OSError, ValueError):
        return []


def added_cases() -> list[Path]:
    """Case folders that were added on the website (they carry ADDED_MARK)."""
    root = cs.cases_dir()
    return sorted(d for d in root.iterdir() if d.is_dir() and (d / ADDED_MARK).is_file()) if root.is_dir() else []


if __name__ == "__main__":
    root = holding_dir()
    held = sorted(d.name for d in root.iterdir() if d.is_dir()) if root.is_dir() else []
    for f in (look(n) for n in held):
        print(f"{f['folder']}: {f['files']} files {f['kinds']}, acks {', '.join(f['acks']) or 'none found'}")
    print("Held, waiting for FIR details:", len(held))
