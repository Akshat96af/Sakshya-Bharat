"""Sign-in for the officer website: officer accounts in a local file, passwords kept only as a salted hash, and a
session per signed-in browser kept in memory (a restart signs everyone out).

    python -m web.auth add --id UK-DDN-CC-0418 --name "Sub-Inspector A" --station "Cyber Crime PS, Dehradun"
                                                     asks for the password twice; adds or replaces that officer

The name in every log line comes from the session, never from what the page sends, so a decision is always recorded
under the officer who signed in. Accounts: data/officers.json (or SAKSHYA_OFFICERS). The demo account is synthetic;
its ID and password are in data/officers.md.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from pathlib import Path

CODE = Path(__file__).resolve().parents[1]
ITERATIONS = 200_000                 # PBKDF2-SHA256 (stdlib hashlib), the cost of one guess
IDLE = 12 * 3600                     # a session ends after 12 hours without a request
TRIES, WAIT = 5, 60                  # after 5 wrong passwords for one ID, that ID waits 60 seconds

_LOCK = threading.Lock()
_SESSIONS: dict[str, dict] = {}      # token -> {"officer": {...}, "seen": time}
_FAILS: dict[str, list] = {}         # officer id -> [wrong tries in a row, time of the last]


def officers_file() -> Path:
    return Path(os.environ.get("SAKSHYA_OFFICERS") or CODE / "data" / "officers.json")


def _hash(password: str, salt: bytes) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS).hex()


def officers() -> list[dict]:
    f = officers_file()
    if not f.is_file():
        return []
    return json.loads(f.read_text(encoding="utf-8"))["officers"]


def add(officer_id: str, name: str, station: str, password: str, path: Path | None = None) -> None:
    """Add an officer, or replace the one with this ID. Only the salt and the hash are written."""
    if not officer_id.strip() or not name.strip() or len(password) < 8:
        raise ValueError("an officer needs an ID, a name and a password of at least 8 characters")
    f = path or officers_file()
    rows = json.loads(f.read_text(encoding="utf-8"))["officers"] if f.is_file() else []
    salt = secrets.token_bytes(16)
    rows = [r for r in rows if r["id"] != officer_id.strip()] + [{
        "id": officer_id.strip(), "name": name.strip(), "station": station.strip(),
        "salt": salt.hex(), "hash": _hash(password, salt)}]
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"officers": rows}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def check(officer_id: str, password: str) -> dict | None:
    """The officer ({id, name, station}) if the ID and password match, else None. An ID that has just had too many
    wrong tries is refused for a while (ValueError says how long)."""
    officer_id = (officer_id or "").strip()
    with _LOCK:
        n, last = _FAILS.get(officer_id, [0, 0.0])
        left = int(WAIT - (time.time() - last))
        if n >= TRIES and left > 0:
            raise ValueError(f"too many wrong passwords for this ID: try again in {left} seconds")
    row = next((r for r in officers() if r["id"] == officer_id), None)
    salt = bytes.fromhex(row["salt"]) if row else b"\0" * 16
    got = _hash(password or "", salt)            # an unknown ID costs the same time as a known one
    ok = row is not None and hmac.compare_digest(got, row["hash"])
    with _LOCK:
        if ok:
            _FAILS.pop(officer_id, None)
        else:
            n, last = _FAILS.get(officer_id, [0, 0.0])
            _FAILS[officer_id] = [(0 if n >= TRIES else n) + 1, time.time()]
    return {k: row[k] for k in ("id", "name", "station")} if ok else None


def start(officer: dict) -> str:
    token = secrets.token_urlsafe(32)
    with _LOCK:
        _SESSIONS[token] = {"officer": officer, "seen": time.time()}
    return token


def who(token: str | None) -> dict | None:
    """The officer signed in with this session token, or None (no token, unknown, or idle too long)."""
    if not token:
        return None
    with _LOCK:
        s = _SESSIONS.get(token)
        if s is None:
            return None
        if time.time() - s["seen"] > IDLE:
            del _SESSIONS[token]
            return None
        s["seen"] = time.time()
        return s["officer"]


def end(token: str | None) -> None:
    with _LOCK:
        _SESSIONS.pop(token or "", None)


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description="Officer accounts for the Sakshya-Trail website")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add", help="add an officer, or replace the one with this ID")
    a.add_argument("--id", required=True)
    a.add_argument("--name", required=True, help='name and rank, as the log should show it, e.g. "Inspector A Rawat"')
    a.add_argument("--station", default="")
    args = p.parse_args(argv)
    pw = getpass.getpass("Password (at least 8 characters): ")
    if pw != getpass.getpass("The same password again: "):
        raise SystemExit("The two passwords differ; nothing was saved.")
    add(args.id, args.name, args.station, pw)
    print(f"Saved {args.name} ({args.id}) in {officers_file()}.")


if __name__ == "__main__":
    main()
