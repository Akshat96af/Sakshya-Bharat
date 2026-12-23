"""Containers a victim sends: ZIP and 7Z archives and emails (.eml, Outlook .msg). Their files are taken out one by
one (uv, 23 Dec: "extract zip files"), so a statement inside a ZIP is read like any other statement.

    archives.unpack(data, name) -> (files, not_taken)
        files      [Inner(path, data)]: every file inside, in order. Paths keep their folders ("statements/M1.pdf"),
                   so the case sub-folder still gives the category (formats.kind_of_folder). A container inside a
                   container is a file too, and is opened in turn up to DEPTH levels ("mail.eml/scan.zip/M1.png").
        not_taken  [NotTaken(path, reason, why)]: each file inside that is not taken, with the plain reason. path ""
                   is the container itself (locked with a password, damaged, over a limit): then files is empty.
                   why is "junk" (a file the packing computer made, not the victim: __MACOSX, .DS_Store, Thumbs.db),
                   "type" (formats.refusal: a video, a RAR, an old .doc), "path" (a path that leaves the container,
                   a link), "deep", "locked", "damaged" or "limit".
    archives.unpack_path(path, name)   the same for a file on disk, refused unread when it is larger than MAX_BYTES.

An email gives its text as message.txt (From, To, Cc, Date and Subject, then the body; an HTML-only body is turned
into text) and, when the body is HTML, message.html as sent; then each attachment under its own name. An email
attached to an email is a container in turn.

Safety, for every container and everything inside it together: at most MAX_FILES files and MAX_BYTES taken out; a
file that unpacks to more than RATIO_FLOOR bytes may not be over MAX_RATIO times its packed size (a zip bomb); no
absolute path, drive letter, '..' or link is followed; a locked (password) archive is refused whole. Nothing is ever
written to disk here: the caller (intake) hashes and keeps what is returned.

    python -m sakshya_trail.archives some.zip      what would be taken out and what not, with the reasons
"""

from __future__ import annotations

import email
import email.policy
import io
import mimetypes
import re
import zipfile
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from typing import NamedTuple

from sakshya_trail import formats

MAX_FILES = 500
MAX_BYTES = 200 * 1024 * 1024
MAX_RATIO = 100
RATIO_FLOOR = 1024 * 1024
DEPTH = 3                                 # a container, one inside it, and one inside that are opened
CONTAINERS = ("archive", "email")         # formats.family of a file that holds other files

JUNK_NAMES = frozenset({".ds_store", "thumbs.db", "ehthumbs.db", "desktop.ini", "icon\r"})
JUNK_DIRS = frozenset({"__macosx"})

JUNK = "a file the computer that packed it made (not the victim's); skipped"
LOCKED = "it is locked with a password, so its files cannot be taken out; ask for it without a password"
DAMAGED = "it is damaged or not what its name says, so its files cannot be taken out; ask for a fresh copy"
DAMAGED_FILE = "it is damaged inside the container and could not be taken out; ask for a fresh copy"
METHOD = "it is packed in a way this PC cannot unpack; ask for it as a plain ZIP"
UNSAFE = "its path leads outside the container (a drive, '..' or a full path), so it is not taken"
LINK = "it is a link to another file, not a file, so it is not taken"
DEEP = f"it is inside {DEPTH} levels of archives or emails; it is kept but not opened; send its files separately"
TOO_MANY = f"it holds more than {MAX_FILES} files; send the files of this case only"
TOO_LARGE = f"its files come to more than {MAX_BYTES // 1024 // 1024} MB when taken out; send them in smaller parts"
BOMB = (f"a file in it would grow more than {MAX_RATIO} times when taken out (a 'zip bomb'), so nothing is taken "
        "out; ask for the files themselves")
ODD_ATTACHMENT = "an attachment of a kind this PC cannot take out (a signed or linked item); ask for it as a file"


class Inner(NamedTuple):
    path: str
    data: bytes


class NotTaken(NamedTuple):
    path: str
    reason: str
    why: str


class _Refuse(Exception):
    """This container cannot be opened (locked, damaged): its own files are not taken, the others are."""

    def __init__(self, reason: str, why: str):
        super().__init__(reason)
        self.reason, self.why = reason, why


class _Limit(_Refuse):
    """A safety limit: nothing of the whole container (the one the caller gave) is taken."""

    def __init__(self, reason: str):
        super().__init__(reason, "limit")


class _Budget:
    """What the container given to unpack() may still give, shared by every container inside it."""

    def __init__(self):
        self.files = 0
        self.bytes = 0

    def plan(self, count: int, size: int) -> None:
        if self.files + count > MAX_FILES:
            raise _Limit(TOO_MANY)
        if self.bytes + size > MAX_BYTES:
            raise _Limit(TOO_LARGE)

    def room(self) -> int:
        return MAX_BYTES - self.bytes

    def take(self, data: bytes, packed: int | None) -> bytes:
        self.files += 1
        self.bytes += len(data)
        if self.files > MAX_FILES:
            raise _Limit(TOO_MANY)
        if self.bytes > MAX_BYTES:
            raise _Limit(TOO_LARGE)
        if packed is not None and len(data) > RATIO_FLOOR and len(data) > MAX_RATIO * max(packed, 1):
            raise _Limit(BOMB)
        return data


def is_container(name: str) -> bool:
    return formats.family(name) in CONTAINERS


def is_junk(rel: str) -> bool:
    """A file the computer made, not the victim: hidden files (.x), Office lock files (~$x), macOS resource forks
    (._x, __MACOSX/), Windows thumbnails (Thumbs.db) and folder settings (desktop.ini)."""
    parts = [p for p in str(rel).replace("\\", "/").split("/") if p]
    if not parts:
        return False
    return (any(p.lower() in JUNK_DIRS or p.startswith(".") for p in parts[:-1])
            or parts[-1].lower() in JUNK_NAMES or parts[-1].startswith((".", "~$")))


def clean_path(raw: str) -> str | None:
    """The inner path with '/' between folders, or None when it would leave the container (a full path, a drive
    letter, '..', or a Windows stream name with ':')."""
    p = str(raw).replace("\\", "/")
    if p.startswith("/") or re.match(r"^[A-Za-z]:", p):
        return None
    parts = [x for x in p.split("/") if x not in ("", ".")]
    if not parts or any(x == ".." or ":" in x for x in parts):
        return None
    return "/".join(re.sub(r"[\x00-\x1f]", "_", x) for x in parts)


def _leaf_name(name: str, fallback: str) -> str:
    """An attachment's own name: its last part only, never a folder or drive."""
    base = re.split(r"[\\/]", str(name or ""))[-1]
    base = re.sub(r'[\x00-\x1f:<>"|?*]', "_", base).strip(" .")
    return base or fallback


def _unique(name: str, used: set[str]) -> str:
    p = PurePosixPath(name)
    out, n = name, 1
    while out.lower() in used:
        n += 1
        out = f"{p.stem} ({n}){p.suffix}"
    used.add(out.lower())
    return out


# ------------------------------------------------------------------ the walk

def unpack(data: bytes, name: str) -> tuple[list[Inner], list[NotTaken]]:
    files: list[Inner] = []
    left: list[NotTaken] = []
    try:
        _open(data, name, "", 1, _Budget(), files, left)
    except _Refuse as stop:                   # the container given: locked, damaged, or a limit anywhere inside
        return [], [NotTaken("", stop.reason, stop.why)]
    return files, left


def unpack_path(path, name: str | None = None) -> tuple[list[Inner], list[NotTaken]]:
    p = Path(path)
    if p.stat().st_size > MAX_BYTES:
        return [], [NotTaken("", TOO_LARGE, "limit")]
    return unpack(p.read_bytes(), name or p.name)


def _open(data: bytes, name: str, at: str, depth: int, budget: _Budget, files: list, left: list) -> None:
    suffix = formats.suffix(name)
    walk = {".zip": _zip, ".7z": _sevenzip, ".eml": _eml, ".msg": _msg}.get(suffix)
    if walk is None:
        raise _Refuse(DAMAGED, "damaged")
    for item in walk(data, budget, left, at):
        full = f"{at}/{item.path}" if at else item.path
        files.append(Inner(full, item.data))
        if not is_container(item.path):
            continue
        if depth >= DEPTH:
            left.append(NotTaken(full, DEEP, "deep"))
            continue
        try:
            _open(item.data, item.path, full, depth + 1, budget, files, left)
        except _Limit:
            raise
        except _Refuse as stop:               # this inner container only: the rest of the outer one is taken
            left.append(NotTaken(full, stop.reason, stop.why))


def _screen(raw: str, at: str, left: list) -> str | None:
    """The clean inner path of an entry, or None after noting why it is not taken (junk, unsafe path, type)."""
    path = clean_path(raw)
    shown = f"{at}/{path or raw}" if at else (path or raw)
    if path is None:
        left.append(NotTaken(shown, UNSAFE, "path"))
        return None
    if is_junk(path):
        left.append(NotTaken(shown, JUNK, "junk"))
        return None
    reason = formats.refusal(path)
    if reason:
        left.append(NotTaken(shown, reason, "type"))
        return None
    return path


# ------------------------------------------------------------------ ZIP

def _zip(data: bytes, budget: _Budget, left: list, at: str):
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
        entries = [i for i in zf.infolist() if not i.is_dir()]
    except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, EOFError, ValueError):
        raise _Refuse(DAMAGED, "damaged") from None
    if any(i.flag_bits & 0x1 for i in entries):
        raise _Refuse(LOCKED, "locked")
    if len(entries) > MAX_FILES:
        raise _Limit(TOO_MANY)
    wanted = []
    for i in entries:
        path = _screen(i.filename, at, left)
        if path is None:
            continue
        if (i.external_attr >> 16) & 0o170000 == 0o120000:
            left.append(NotTaken(f"{at}/{path}" if at else path, LINK, "path"))
            continue
        if i.file_size > RATIO_FLOOR and i.file_size > MAX_RATIO * max(i.compress_size, 1):
            raise _Limit(BOMB)
        wanted.append((i, path))
    budget.plan(len(wanted), sum(i.file_size for i, _ in wanted))
    for i, path in wanted:
        try:
            with zf.open(i) as f:
                blob = f.read(budget.room() + 1)  # never more than may still be taken
        except (zipfile.BadZipFile, EOFError, OSError, ValueError):
            left.append(NotTaken(f"{at}/{path}" if at else path, DAMAGED_FILE, "damaged"))
            continue
        except NotImplementedError:
            left.append(NotTaken(f"{at}/{path}" if at else path, METHOD, "damaged"))
            continue
        except RuntimeError:                  # an entry locked on its own
            left.append(NotTaken(f"{at}/{path}" if at else path, LOCKED, "locked"))
            continue
        yield Inner(path, budget.take(blob, i.compress_size))


# ------------------------------------------------------------------ 7Z

def _sevenzip(data: bytes, budget: _Budget, left: list, at: str):
    import py7zr
    from py7zr import exceptions as x7
    from py7zr.io import Py7zIO, WriterFactory

    class Kept(Py7zIO):
        def __init__(self):
            self.buf = io.BytesIO()

        def write(self, s):
            if self.buf.tell() + len(s) > budget.room():
                raise _Limit(TOO_LARGE)
            return self.buf.write(s)

        def read(self, size=None):
            return self.buf.read(size)

        def seek(self, offset, whence=0):
            return self.buf.seek(offset, whence)

        def flush(self):
            return None

        def size(self):
            return len(self.buf.getbuffer())

    class Memory(WriterFactory):
        def __init__(self):
            self.made: dict[str, Kept] = {}

        def create(self, filename):
            self.made[filename] = Kept()
            return self.made[filename]

    try:
        z = py7zr.SevenZipFile(io.BytesIO(data))
    except x7.PasswordRequired:
        raise _Refuse(LOCKED, "locked") from None
    except (x7.ArchiveError, x7.Bad7zFile, x7.DecompressionError, x7.UnsupportedCompressionMethodError, OSError,
            EOFError, ValueError, KeyError, IndexError, TypeError):
        raise _Refuse(DAMAGED, "damaged") from None
    with z:
        if z.needs_password():
            raise _Refuse(LOCKED, "locked")
        entries = [e for e in z.list() if not e.is_directory]
        if len(entries) > MAX_FILES:
            raise _Limit(TOO_MANY)
        total = sum(e.uncompressed or 0 for e in entries)
        if total > RATIO_FLOOR and total > MAX_RATIO * max(len(data), 1):
            raise _Limit(BOMB)
        wanted = {}
        for e in entries:
            path = _screen(e.filename, at, left)
            if path is None:
                continue
            if e.is_symlink:
                left.append(NotTaken(f"{at}/{path}" if at else path, LINK, "path"))
                continue
            wanted[e.filename] = (path, e)
        if not wanted:
            return
        budget.plan(len(wanted), sum(e.uncompressed or 0 for _, e in wanted.values()))
        memory = Memory()
        try:
            z.extract(targets=list(wanted), factory=memory)
        except _Limit:
            raise
        except x7.UnsupportedCompressionMethodError:
            raise _Refuse(METHOD, "damaged") from None
        except x7.PasswordRequired:
            raise _Refuse(LOCKED, "locked") from None
        except Exception:  # noqa: BLE001 - py7zr raises many kinds on a damaged archive; the officer gets one reason
            raise _Refuse(DAMAGED, "damaged") from None
    packed = len(data) // max(len(wanted), 1)       # a solid 7Z packs files together: the ratio is judged overall
    for raw, (path, _) in wanted.items():
        got = memory.made.get(raw)
        if got is None:
            left.append(NotTaken(f"{at}/{path}" if at else path, DAMAGED_FILE, "damaged"))
            continue
        yield Inner(path, budget.take(got.buf.getvalue(), packed if total > RATIO_FLOOR else None))


# ------------------------------------------------------------------ emails

class _Text(HTMLParser):
    """The words of an HTML body, a line per paragraph, row or break; scripts and styles left out."""
    BREAKS = {"br", "p", "div", "tr", "li", "h1", "h2", "h3", "h4", "table", "section"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        elif tag in self.BREAKS:
            self.out.append("\n")
        elif tag in ("td", "th"):
            self.out.append("\t")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def html_text(html: str) -> str:
    p = _Text()
    p.feed(html)
    p.close()
    lines = (re.sub(r" *\t[\s]*", "\t", re.sub(r"[ \r\f\v]+", " ", x)).strip() for x in "".join(p.out).splitlines())
    return "\n".join(x for x in lines if x)                    # table cells stay apart by a tab


def _email_text(heads: list[tuple[str, str]], body: str) -> bytes:
    top = "\n".join(f"{k}: {v}" for k, v in heads if str(v or "").strip())
    return (top + "\n\n" + body.strip() + "\n").encode("utf-8")


def _header(msg, key: str) -> str:
    try:
        return str(msg.get(key, "") or "")
    except Exception:  # noqa: BLE001 - a malformed header is shown empty, the email is still read
        return ""


def _eml(data: bytes, budget: _Budget, left: list, at: str):
    try:
        msg = email.message_from_bytes(data, policy=email.policy.default)
    except Exception:  # noqa: BLE001 - the stdlib parser is lenient; anything it raises means a damaged file
        raise _Refuse(DAMAGED, "damaged") from None
    if not msg.keys() and not msg.get_payload():
        raise _Refuse(DAMAGED, "damaged")
    try:
        body = msg.get_body(preferencelist=("plain", "html"))
    except Exception:  # noqa: BLE001
        body = None
    text, html = "", None
    if body is not None:
        try:
            content = body.get_content()
        except Exception:  # noqa: BLE001 - an unknown charset: the bytes as Latin-1, never lost
            content = (body.get_payload(decode=True) or b"").decode("latin-1")
        if body.get_content_type() == "text/html":
            html, text = content, html_text(content)
        else:
            text = content
    heads = [(k, _header(msg, k)) for k in ("From", "To", "Cc", "Date", "Subject")]
    parts = [("message.txt", _email_text(heads, text))]
    if html is not None:
        parts.append(("message.html", html.encode("utf-8")))
    used = {n for n, _ in parts}
    stack, n = [msg], 0
    while stack:
        part = stack.pop(0)
        ctype = part.get_content_type()
        if part is not msg and ctype == "message/rfc822":
            n += 1
            inner = part.get_payload()
            inner = inner[0] if isinstance(inner, list) and inner else inner
            try:
                blob = inner.as_bytes(policy=email.policy.default)
            except Exception:  # noqa: BLE001
                blob = bytes(str(inner), "utf-8", "replace")
            subject = _leaf_name(_header(inner, "Subject"), f"attached email {n}")[:80]
            parts.append((_unique(_leaf_name(part.get_filename() or "", subject + ".eml"), used), blob))
            continue
        if part.is_multipart():
            stack[:0] = list(part.iter_parts())
            continue
        if part is body:
            continue
        fname = part.get_filename()
        if ctype in ("text/plain", "text/html") and not fname and part.get_content_disposition() != "attachment":
            continue                                    # the other form of the body (plain beside HTML)
        n += 1
        ext = mimetypes.guess_extension(ctype) or ".bin"
        name = _unique(_leaf_name(fname or "", f"attachment {n}{ext}"), used)
        parts.append((name, part.get_payload(decode=True) or b""))
    budget.plan(len(parts), sum(len(b) for _, b in parts))
    for name, blob in parts:
        path = _screen(name, at, left)
        if path is not None:
            yield Inner(path, budget.take(blob, None))


def _open_msg(data: bytes):
    import extract_msg
    return extract_msg.openMsg(data, delayAttachments=False)


def _msg(data: bytes, budget: _Budget, left: list, at: str):
    try:
        m = _open_msg(data)
    except Exception:  # noqa: BLE001 - not an Outlook file, or a damaged one
        raise _Refuse(DAMAGED, "damaged") from None
    try:
        html = getattr(m, "htmlBody", None)
        html = html.decode("utf-8", "replace") if isinstance(html, bytes) else html
        body = getattr(m, "body", None) or (html_text(html) if html else "")
        heads = [("From", getattr(m, "sender", "")), ("To", getattr(m, "to", "")), ("Cc", getattr(m, "cc", "")),
                 ("Date", getattr(m, "date", "")), ("Subject", getattr(m, "subject", ""))]
        parts = [("message.txt", _email_text([(k, str(v or "")) for k, v in heads], str(body)))]
        if html and not getattr(m, "body", None):
            parts.append(("message.html", html.encode("utf-8")))
        used = {n for n, _ in parts}
        for n, a in enumerate(getattr(m, "attachments", []) or [], 1):
            name = (getattr(a, "longFilename", None) or getattr(a, "shortFilename", None)
                    or getattr(a, "name", None) or "")
            blob = getattr(a, "data", None)
            if not isinstance(blob, bytes) and hasattr(blob, "exportBytes"):   # an Outlook email attached
                subject = _leaf_name(str(getattr(blob, "subject", "") or ""), f"attached email {n}")[:80]
                try:
                    blob = blob.exportBytes()
                except Exception:  # noqa: BLE001
                    blob = None
                name = name if formats.suffix(name or "") == ".msg" else subject + ".msg"
            if not isinstance(blob, bytes):
                left.append(NotTaken(f"{at}/{name or f'attachment {n}'}" if at else name or f"attachment {n}",
                                     ODD_ATTACHMENT, "type"))
                continue
            parts.append((_unique(_leaf_name(name, f"attachment {n}.bin"), used), blob))
    finally:
        close = getattr(m, "close", None)
        if callable(close):
            close()
    budget.plan(len(parts), sum(len(b) for _, b in parts))
    for name, blob in parts:
        path = _screen(name, at, left)
        if path is not None:
            yield Inner(path, budget.take(blob, None))


if __name__ == "__main__":
    import sys

    if len(sys.argv) == 1:                    # the module's own check: a ZIP made here, with a video and a bad path
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as zf:
            for n, d in (("statements/M1.csv", b"Date,Debit\n"), ("clip.mp4", b"x"), ("../x.csv", b"x"),
                         ("__MACOSX/._M1.csv", b"x")):
                zf.writestr(n, d)
        got, not_taken = unpack(b.getvalue(), "check.zip")
        assert [f.path for f in got] == ["statements/M1.csv"]
        assert [x.why for x in not_taken] == ["type", "path", "junk"]
        print("archives: ok,", f"at most {MAX_FILES} files and {MAX_BYTES // 1024 // 1024} MB per container,",
              f"{DEPTH} levels")
    for arg in sys.argv[1:]:
        got, not_taken = unpack_path(arg)
        print(f"{arg}: {len(got)} file(s) taken out")
        for f in got:
            print(f"  {f.path}  {len(f.data):,} bytes")
        for x in not_taken:
            print(f"  not taken: {x.path or '(the container)'}: {x.reason} [{x.why}]")
