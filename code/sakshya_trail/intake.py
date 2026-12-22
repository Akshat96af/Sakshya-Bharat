"""Intake: copy each file into the case workspace, hash it, and register it as evidence.

    intake.add(case_id, paths, db) -> list[Evidence]      (one Evidence per path, in the order given)

- The file is hashed 1 MiB at a time (a big file never sits in memory), then copied while hashing again, so
  the sha256 kept is that of exactly the bytes kept. The copy goes to <workspace>/evidence/<E01>_<name>; the
  original is never changed.
- `file` is the path inside the case folder (the folder holding case_meta.json), else the file name.
- Pictures keep their EXIF tags (exif_json, tag names as keys); other files have exif_json null.
- A file whose bytes are already in the case is registered once: the existing evidence is returned and a
  DUPLICATE_FILE check says so. If that evidence's case copy is missing or changed, it is restored from the
  file added again (same sha256); a changed copy is kept aside for inquiry and a HASH_CHANGED check says so.
- A file that cannot be read or copied is a FILE_UNREADABLE check; it takes no evidence id (ids go on from the
  highest one in the case, so there is never a gap or a reused id).
- One process-log entry per call; the case revision goes up by one when at least one new file came in.

    intake.verify_copies(db) -> {evidence_id: sha256 now, or None}   (old R4, before every reading and split)

hashes every case copy again; each copy that is not the file as received gets one serious HASH_CHANGED check
(group "integrity", replaced on every call, so a restored copy clears its check).
"""

import hashlib
import math
from pathlib import Path
from time import perf_counter

from PIL import ExifTags, Image

from sakshya_trail import log
from sakshya_trail.common import make_check, now_ist, source_of
from sakshya_trail.contracts import Check, CheckCode, CheckStage, Evidence, EvidenceStatus, Severity

CHUNK = 1 << 20
IMAGE_SUFFIXES = frozenset({".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp", ".gif"})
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


def _duplicate(first: Evidence, p: Path, case_id: str, db) -> None:
    check_id = f"intake-dup-{first.evidence_id}-{case_relative(p)}"
    db.put("checks", check_id, make_check(
        check_id, case_id, db.revision(), CheckStage.reading, CheckCode.DUPLICATE_FILE, Severity.info,
        f"{case_relative(p)} has the same bytes as {first.file} ({first.evidence_id}); it is kept once.",
        "the same file was added twice, perhaps under another name", "Nothing to do.",
        expected={"evidence_id": first.evidence_id}, observed={"file": case_relative(p)},
        sources=[source_of(first)]), group="intake")


def add(case_id: str, paths, db) -> list[Evidence]:
    started = perf_counter()
    every = db.all("evidence")
    known = {e.sha256: e for e in every}
    number = max((int(e.evidence_id[1:]) for e in every if e.evidence_id[1:].isdigit()), default=0)
    out: list[Evidence] = []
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
                      status=EvidenceStatus.ok, exif_json=read_exif(stored))
        db.put("evidence", eid, ev)
        known[sha] = ev
        out.append(ev)
        new += 1
        new_bytes += size
    for name in unreadable:
        db.put("checks", f"intake-unreadable-{name}", make_check(
            f"intake-unreadable-{name}", case_id, db.revision(), CheckStage.reading, CheckCode.FILE_UNREADABLE,
            Severity.serious, f"{name} could not be opened or copied; it is not in the case.",
            "the file is open in another program, missing, or not allowed to be read",
            "Close the file or copy it again, then add it once more."), group="intake")
    if new:
        db.bump()
    names = ", ".join(f"{e.file} ({e.evidence_id}, sha256 {e.sha256[:12]})" for e in out)
    text = (f"Copied and hashed {new} new file(s) ({new_bytes / 1024:,.1f} KB) into the case folder: {names}."
            + (f" {dropped} file(s) were already in the case." if dropped else "")
            + (f" {len(unreadable)} could not be opened or copied." if unreadable else ""))
    log.record(case_id, db.revision(), "intake", "add_files", text, counts=(len(out) + len(unreadable), new, dropped,
                                                                          len(unreadable)),
               files=[(e.evidence_id, e.sha256) for e in out], duration_ms=int((perf_counter() - started) * 1000),
               warnings=unreadable, runs_dir=db.runs_dir)
    return out
