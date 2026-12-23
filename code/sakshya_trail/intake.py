"""Intake: copy each file into the case workspace, hash it, and register it as evidence.

    intake.add(case_id, paths, db) -> list[Evidence]      (one Evidence per path, in the order given, then the
                                                           files taken out of the containers among them)

- The file is hashed 1 MiB at a time (a big file never sits in memory), then copied while hashing again, so
  the sha256 kept is that of exactly the bytes kept. The copy goes to <workspace>/evidence/<E01>_<name>; the
  original is never changed.
- `file` is the path inside the case folder (the folder holding case_meta.json), else the file name.
- Pictures keep their EXIF tags (exif_json, tag names as keys); other files have exif_json null.
- Pictures keep their fingerprint (dhash, common.dhash: 16 hex characters, CONTRACTS v2.4), worked out from the
  case copy; other files, and a picture that cannot be decoded, have dhash null.
- A file whose bytes are already in the case is registered once: the existing evidence is returned and a
  DUPLICATE_FILE check says so. If that evidence's case copy is missing or changed, it is restored from the
  file added again (same sha256); a changed copy is kept aside for inquiry and a HASH_CHANGED check says so.
- A file that cannot be read or copied is a FILE_UNREADABLE check; it takes no evidence id (ids go on from the
  highest one in the case, so there is never a gap or a reused id).
- One process-log entry per call; the case revision goes up by one when at least one new file came in.
- A container (ZIP, 7Z, an .eml or Outlook .msg email; formats.ARCHIVES and EMAILS) is kept as a case file itself,
  hashed, its kind "other" by its structure (sorting leaves it alone), and its files are taken out (archives.unpack)
  and added as case files named "<container file>/<inner path>" (bundle.zip/statements/M1.pdf: the sub-folder still
  gives the category), each copied and hashed like any file. The returned list then goes on with them, after the
  one Evidence per path. One process-log entry per container names its sha256 and the sha256 of every file taken
  out; a file inside that is not taken (a video, a RAR, a path leaving the container) is listed with its reason in
  one FILE_UNREADABLE check (warn) on the container; files the packing computer made (__MACOSX, Thumbs.db) are
  listed in the log only. A container that cannot be opened keeps status password_pending (locked) or unreadable,
  with a PASSWORD_PENDING or FILE_UNREADABLE check saying why. A container already in the case is not taken apart
  again, and a file inside that is already in the case under the same name is not flagged again (re-reading is safe).
- iPhone pictures (HEIC/HEIF) are pictures like a JPEG: pillow-heif's opener is registered here, so their EXIF and
  fingerprint are kept.

    intake.verify_copies(db) -> {evidence_id: sha256 now, or None}   (old R4, before every reading and split)

hashes every case copy again; each copy that is not the file as received gets one serious HASH_CHANGED check
(group "integrity", replaced on every call, so a restored copy clears its check).
"""

import hashlib
import io
import math
import re
from pathlib import Path, PurePosixPath
from time import perf_counter

from PIL import ExifTags, Image, ImageOps

from sakshya_trail import archives, formats, log
from sakshya_trail.common import MAX_PIXELS, dhash, make_check, now_ist, source_of
from sakshya_trail.contracts import (
    Check,
    CheckCode,
    CheckStage,
    Evidence,
    EvidenceKind,
    EvidenceStatus,
    KindBy,
    Severity,
)

try:                                                  # iPhone photos (HEIC/HEIF) open like any picture
    from pillow_heif import register_heif_opener
    register_heif_opener()
except ImportError:  # pragma: no cover - listed in requirements.txt; without it a HEIC picture is not decoded
    pass

CHUNK = 1 << 20
IMAGE_SUFFIXES = formats.IMAGES
HEIF_SUFFIXES = frozenset({".heic", ".heif"})
INSIDE = "intake-inside-"                             # check id of the files a container held that were not taken
_EXIF_IFD, _GPS_IFD = 0x8769, 0x8825


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def _copy_and_hash(src: Path, dst: Path) -> tuple[str, int]:
    h, size = hashlib.sha256(), 0
    dst.parent.mkdir(parents=True, exist_ok=True)
    with open(src, "rb") as fin, open(dst, "wb") as fout:
        for block in iter(lambda: fin.read(CHUNK), b""):
            h.update(block)
            fout.write(block)
            size += len(block)
    return h.hexdigest(), size


def case_relative(path: Path) -> str:
    """The path inside the case folder (nearest parent holding case_meta.json), else the file name."""
    for parent in path.parents:
        if (parent / "case_meta.json").is_file():
            return path.relative_to(parent).as_posix()
    return path.name


def _json_safe(value):
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace").replace("\x00", "").strip()
    if isinstance(value, (tuple, list)):
        return [_json_safe(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (bool, int, str)) or value is None:
        return value
    try:
        number = float(value)                         # IFDRational and other number types
    except (TypeError, ValueError, ZeroDivisionError):
        return str(value)
    return number if math.isfinite(number) else str(value)


def read_exif(path: Path) -> dict | None:
    """EXIF tags of a picture by name ({} when it has none); None for files that are not pictures."""
    if path.suffix.lower() not in IMAGE_SUFFIXES:
        return None
    try:
        with Image.open(path) as im:
            exif = im.getexif()
            tags = dict(exif.items())
            tags.update(exif.get_ifd(_EXIF_IFD).items())
            gps = {ExifTags.GPSTAGS.get(k, f"Tag{k}"): v for k, v in exif.get_ifd(_GPS_IFD).items()}
    except Exception:                                 # not readable as a picture: sorting will say so
        return {}
    out = {ExifTags.TAGS.get(k, f"Tag{k}"): _json_safe(v) for k, v in tags.items() if k not in (_EXIF_IFD, _GPS_IFD)}
    if gps:
        out["GPSInfo"] = _json_safe(gps)
    return out


def fingerprint(path: Path) -> str | None:
    """The picture fingerprint of a case copy (common.dhash); None for files that are not pictures or cannot be
    decoded as one (sorting and reading say why). An iPhone picture (HEIC) is turned upright and into PNG in memory
    first, as common.dhash opens only the usual picture formats."""
    if path.suffix.lower() not in IMAGE_SUFFIXES:
        return None
    try:
        data = path.read_bytes()
        if path.suffix.lower() in HEIF_SUFFIXES:
            with Image.open(io.BytesIO(data)) as im:
                if im.size[0] * im.size[1] > MAX_PIXELS:
                    return None
                out = io.BytesIO()
                ImageOps.exif_transpose(im).convert("RGB").save(out, "PNG")
                data = out.getvalue()
        return dhash(data)
    except (OSError, ValueError, SyntaxError):
        return None


def integrity_check(ev: Evidence, observed: str | None, revision: int) -> Check:
    """The serious HASH_CHANGED check for a case copy that is missing (observed None) or not as received."""
    return make_check(
        f"integrity-{ev.evidence_id}", ev.case_id, revision, CheckStage.reading, CheckCode.HASH_CHANGED,
        Severity.serious,
        f"{ev.file}: the case copy " + ("is missing" if observed is None else "changed after it was added")
        + "; it is not used. Papers that use it are blocked.",
        "the copy was edited, replaced or damaged after intake",
        "Add the original file again (the case copy is restored from it); keep the changed copy for inquiry.",
        expected={"sha256": ev.sha256}, observed={"sha256": observed}, sources=[source_of(ev)])


def _sha_or_none(path: Path) -> str | None:
    try:
        return sha256_of(path)
    except OSError:
        return None


def verify_copies(db) -> dict[str, str | None]:
    evidence = {e.evidence_id: e for e in db.all("evidence")}
    bad = {eid: now for eid, e in evidence.items() if (now := _sha_or_none(Path(e.stored_path))) != e.sha256}
    revision = db.revision()
    db.replace("checks", [(f"integrity-{eid}", integrity_check(evidence[eid], now, revision))
                          for eid, now in bad.items()], group="integrity")
    return bad


def _restore(first: Evidence, src: Path, db) -> None:
    """The case copy of `first` must be the file as received: if it is missing or changed, put back the bytes of
    `src` (which hash the same) and keep a changed copy aside, named with its own hash."""
    stored = Path(first.stored_path)
    now = _sha_or_none(stored)
    if now == first.sha256:
        return
    aside = None
    if now is not None:
        aside = stored.with_name(f"{stored.stem}.changed-{now[:12]}{stored.suffix}")
        stored.replace(aside)
    try:
        restored = _copy_and_hash(src, stored)[0] == first.sha256
    except OSError:
        restored = False
    if not restored:                                  # src changed meanwhile: leave no wrong copy in its place
        stored.unlink(missing_ok=True)
        return
    n = sum(k.check_id.startswith(f"intake-restored-{first.evidence_id}-") for k in db.all("checks", "intake")) + 1
    check_id = f"intake-restored-{first.evidence_id}-{n}"
    db.put("checks", check_id, make_check(
        check_id, first.case_id, db.revision(), CheckStage.reading, CheckCode.HASH_CHANGED, Severity.warn,
        f"{first.file} ({first.evidence_id}): the case copy was " + ("missing" if now is None else "changed")
        + f"; it was restored from {case_relative(src)}, which has the same sha256."
        + (f" The changed copy is kept as {aside.name}." if aside else ""),
        "the case copy was deleted, edited or damaged after intake",
        "Find out how the copy changed; the case uses the restored file.",
        expected={"sha256": first.sha256}, observed={"sha256": now}, sources=[source_of(first)]), group="intake")


def _duplicate(first: Evidence, p: Path | str, case_id: str, db) -> None:
    """DUPLICATE_FILE for a file (a path, or the name of a file taken out of a container) whose bytes are in the
    case already."""
    label = case_relative(p) if isinstance(p, Path) else p
    check_id = f"intake-dup-{first.evidence_id}-{label}"
    db.put("checks", check_id, make_check(
        check_id, case_id, db.revision(), CheckStage.reading, CheckCode.DUPLICATE_FILE, Severity.info,
        f"{label} has the same bytes as {first.file} ({first.evidence_id}); it is kept once.",
        "the same file was added twice, perhaps under another name", "Nothing to do.",
        expected={"evidence_id": first.evidence_id}, observed={"file": label},
        sources=[source_of(first)]), group="intake")


def is_container(ev_or_name) -> bool:
    """A ZIP, 7Z or email: a file that holds other files (archives.CONTAINERS)."""
    return archives.is_container(getattr(ev_or_name, "file", ev_or_name))


_UNOPENED = ("locked", "damaged", "deep", "limit")


def _not_opened(box: Evidence, why: archives.NotTaken, db) -> Evidence:
    """A ZIP, 7Z or email whose files could not be taken out: its status (password pending or unreadable) and its
    own check, so its row on the Files step never looks like a file kept on purpose."""
    locked = why.why == "locked"
    box = box.model_copy(update={"status": EvidenceStatus.password_pending if locked else EvidenceStatus.unreadable})
    db.put("evidence", box.evidence_id, box)
    check_id = f"intake-container-{box.evidence_id}"
    db.put("checks", check_id, make_check(
        check_id, box.case_id, db.revision(), CheckStage.reading,
        CheckCode.PASSWORD_PENDING if locked else CheckCode.FILE_UNREADABLE, Severity.warn,
        f"{box.file}: {why.reason}.",
        "victims often send their files packed in a ZIP or attached to an email; this one could not be opened"
        if not locked else "the archive was packed with a password",
        "Ask the victim or the bank for the files again" + (" without a password." if locked else "."),
        observed={"reason": why.reason}, sources=[source_of(box)], confidence=0.0), group="intake")
    return box


def _as_container(ev: Evidence) -> Evidence:
    """A container is told by its structure here (it is opened to take its files out); sorting leaves it alone."""
    return ev.model_copy(update={"kind": EvidenceKind.other, "kind_conf": 1.0, "kind_by": KindBy.structure})


_NOT_IN_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _stored_name(inner_path: str) -> str:
    """The case copy's name for a file taken out of a container: its own name, safe on Windows, short."""
    base = _NOT_IN_NAME.sub("_", PurePosixPath(inner_path).name).strip(" .") or "file"
    if base.split(".")[0].upper() in ("CON", "PRN", "AUX", "NUL", *(f"COM{n}" for n in range(1, 10)),
                                      *(f"LPT{n}" for n in range(1, 10))):
        base = f"file_{base}"
    if len(base) > 120:
        p = PurePosixPath(base)
        base = p.stem[: 120 - len(p.suffix)] + p.suffix
    return base


def _write_and_hash(data: bytes, dst: Path) -> str:
    dst.parent.mkdir(parents=True, exist_ok=True)
    with open(dst, "wb") as f:
        f.write(data)
    return hashlib.sha256(data).hexdigest()


def _unpack(box: Evidence, db, known: dict, number: int, unreadable: list[str]):
    """Take the files out of the container `box` (its case copy, already hashed) and add each as a case file.
    Returns (the files' Evidence, the number now reached, how many were new, a function writing the log entry)."""
    case_id = box.case_id
    try:
        files, left = archives.unpack_path(Path(box.stored_path), box.file)
    except OSError as exc:
        files, left = [], [archives.NotTaken("", f"its case copy could not be opened ({type(exc).__name__})",
                                             "damaged")]
    whole = next((x for x in left if x.path == ""), None)
    if whole is not None:
        box = _not_opened(box, whole, db)
    out: list[Evidence] = []
    new = reused = 0
    for f in files:
        label = f"{box.file}/{f.path}"
        sha = hashlib.sha256(f.data).hexdigest()
        if sha in known:
            if known[sha].file != label:                  # the same file once more, under another name
                _duplicate(known[sha], label, case_id, db)
            reused += 1
            out.append(known[sha])
            continue
        eid = f"E{number + 1:02d}"
        stored = db.workspace / "evidence" / f"{eid}_{_stored_name(f.path)}"
        try:
            sha = _write_and_hash(f.data, stored)
        except OSError as exc:
            stored.unlink(missing_ok=True)
            unreadable.append(f"{label} ({type(exc).__name__})")
            continue
        number += 1
        ev = Evidence(evidence_id=eid, case_id=case_id, file=label, stored_path=str(stored), sha256=sha,
                      size_bytes=len(f.data), added_at=now_ist(), kind=None, kind_conf=None, kind_by=None,
                      status=EvidenceStatus.ok, exif_json=read_exif(stored), dhash=fingerprint(stored))
        if is_container(f.path):
            ev = _as_container(ev)
        db.put("evidence", eid, ev)
        known[sha] = ev
        out.append(ev)
        new += 1
    by_label = {e.file: e for e in out}
    for x in left:                                    # an archive inside that could not be opened (locked,
        inner = by_label.get(f"{box.file}/{x.path}")  # damaged): its own row says so, as a whole one does
        if inner is not None and x.why in _UNOPENED and is_container(inner.file):
            _not_opened(inner, x, db)
    refused = [x for x in left if x.path and x.why != "junk"]
    junk = [x for x in left if x.why == "junk"]
    if refused:
        check_id = f"{INSIDE}{box.evidence_id}"
        db.put("checks", check_id, make_check(
            check_id, case_id, db.revision(), CheckStage.reading, CheckCode.FILE_UNREADABLE, Severity.warn,
            f"{box.file}: {len(refused)} file(s) inside were not taken: "
            + "; ".join(f"{x.path} ({x.reason})" for x in refused) + ".",
            "the archive or email held files of a kind a case does not use, or paths that leave it",
            "Nothing to do if they are not needed; otherwise ask for those files in a type the case takes.",
            observed={"not_taken": [{"path": x.path, "reason": x.reason} for x in refused]},
            sources=[source_of(box)]), group="intake")

    def record(revision: int) -> None:
        names = ", ".join(f"{e.file} ({e.evidence_id}, sha256 {e.sha256})" for e in out)
        text = (f"Took {len(files)} file(s) out of {box.file} ({box.evidence_id}, sha256 {box.sha256})"
                + (f": {names}." if names else ".")
                + (f" {reused} of them were already in the case." if reused else "")
                + (f" Not taken: {whole.reason}." if whole else "")
                + (" Not taken: " + "; ".join(f"{x.path} ({x.reason})" for x in refused) + "." if refused else "")
                + (" Skipped, made by the packing computer: " + ", ".join(x.path for x in junk) + "." if junk
                   else ""))
        log.record(case_id, revision, "intake", "unpack", text,
                   counts=(len(files) + len(refused) + bool(whole), new, reused, len(refused) + bool(whole)),
                   files=[(box.evidence_id, box.sha256)] + [(e.evidence_id, e.sha256) for e in out],
                   warnings=[f"{x.path or box.file}: {x.reason}" for x in ([whole] if whole else []) + refused],
                   runs_dir=db.runs_dir)
    return out, number, new, record


def add(case_id: str, paths, db) -> list[Evidence]:
    started = perf_counter()
    every = db.all("evidence")
    known = {e.sha256: e for e in every}
    number = max((int(e.evidence_id[1:]) for e in every if e.evidence_id[1:].isdigit()), default=0)
    out: list[Evidence] = []
    boxes: list[Evidence] = []
    new = dropped = new_bytes = 0
    unreadable: list[str] = []
    for p in map(Path, paths):
        try:
            sha = sha256_of(p)
        except OSError as exc:
            unreadable.append(f"{p.name} ({type(exc).__name__})")
            continue
        if sha in known:
            _restore(known[sha], p, db)
            _duplicate(known[sha], p, case_id, db)
            dropped += 1
            out.append(known[sha])
            continue
        eid = f"E{number + 1:02d}"
        stored = db.workspace / "evidence" / f"{eid}_{p.name}"
        try:
            sha, size = _copy_and_hash(p, stored)     # the sha256 kept is that of the bytes kept
        except OSError as exc:
            stored.unlink(missing_ok=True)
            unreadable.append(f"{p.name} ({type(exc).__name__})")
            continue
        if sha in known:                              # changed while copied, into a file already in the case
            stored.unlink()
            _duplicate(known[sha], p, case_id, db)
            dropped += 1
            out.append(known[sha])
            continue
        number += 1
        ev = Evidence(evidence_id=eid, case_id=case_id, file=case_relative(p), stored_path=str(stored), sha256=sha,
                      size_bytes=size, added_at=now_ist(), kind=None, kind_conf=None, kind_by=None,
                      status=EvidenceStatus.ok, exif_json=read_exif(stored), dhash=fingerprint(stored))
        if is_container(p.name):
            ev = _as_container(ev)
            boxes.append(ev)
        db.put("evidence", eid, ev)
        known[sha] = ev
        out.append(ev)
        new += 1
        new_bytes += size
    taken_out: list[Evidence] = []
    records = []
    inner_new = 0
    for box in boxes:
        got, number, n, record = _unpack(box, db, known, number, unreadable)
        taken_out += [e for e in got if e not in taken_out and e not in out]
        inner_new += n
        records.append(record)
    for name in unreadable:
        db.put("checks", f"intake-unreadable-{name}", make_check(
            f"intake-unreadable-{name}", case_id, db.revision(), CheckStage.reading, CheckCode.FILE_UNREADABLE,
            Severity.serious, f"{name} could not be opened or copied; it is not in the case.",
            "the file is open in another program, missing, or not allowed to be read",
            "Close the file or copy it again, then add it once more."), group="intake")
    if new or inner_new:
        db.bump()
    names = ", ".join(f"{e.file} ({e.evidence_id}, sha256 {e.sha256[:12]})" for e in out)
    text = (f"Copied and hashed {new} new file(s) ({new_bytes / 1024:,.1f} KB) into the case folder: {names}."
            + (f" {dropped} file(s) were already in the case." if dropped else "")
            + (f" {len(unreadable)} could not be opened or copied." if unreadable else ""))
    log.record(case_id, db.revision(), "intake", "add_files", text, counts=(len(out) + len(unreadable), new, dropped,
                                                                          len(unreadable)),
               files=[(e.evidence_id, e.sha256) for e in out], duration_ms=int((perf_counter() - started) * 1000),
               warnings=unreadable, runs_dir=db.runs_dir)
    for record in records:                            # after the container's own line: what was taken out of it
        record(db.revision())
    return out + taken_out
