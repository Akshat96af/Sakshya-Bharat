"""Keep this process off the network: every connection, datagram or name lookup fails, and each attempt is listed.

    attempts = offline.block()     from now on nothing in this process reaches the network; attempts is a list
                                   ("connect ('203.0.113.5', 443)", ...) that grows with every refused try
    offline.is_blocked()           True while the block is in place
    offline.probe()                try one connection now: True if the block refused it (not listed as an attempt)
    offline.unblock()              put the socket functions back (tests only)

The OCR worker calls block() before it loads PaddleOCR, so the engine cannot download or send anything while it
reads a case's pictures, and the self-test (claims.selftest) fails if the engine even tried. It covers what goes
through Python's socket module (requests, urllib and the model downloaders all do); it is not a firewall: native
code that opened its own sockets would not be stopped. Turning the Wi-Fi off before the demo is still the real test.
"""

from __future__ import annotations

import socket

_REAL: dict[str, object] = {}
_ATTEMPTS: list[str] = []
_MESSAGE = "network blocked: Sakshya-Trail reads case files offline"
_PATCHED = {                                                     # (owner, attribute) refused while blocked
    "connect": socket.socket, "connect_ex": socket.socket, "sendto": socket.socket,
    "create_connection": socket, "getaddrinfo": socket, "gethostbyname": socket, "gethostbyname_ex": socket,
    "gethostbyaddr": socket,
}


def _refuse(what: str):
    def refuse(*args, **kwargs):
        if what in ("connect", "connect_ex"):
            target = args[1] if len(args) > 1 else None
        elif what == "sendto":
            target = args[-1] if len(args) > 2 else None
        elif what == "getaddrinfo" and len(args) > 1:
            target = (args[0], args[1])
        else:
            target = args[0] if args else None
        _ATTEMPTS.append(f"{what} {target!r}"[:120])
        raise OSError(f"{_MESSAGE} ({what} {target!r})")
    return refuse


def block() -> list[str]:
    """Refuse every connection, datagram and name lookup from now on. Returns the (live) list of refused tries."""
    if not _REAL:
        for name, owner in _PATCHED.items():
            if hasattr(owner, name):
                _REAL[name] = getattr(owner, name)
                setattr(owner, name, _refuse(name))
    return _ATTEMPTS


def is_blocked() -> bool:
    return bool(_REAL) and getattr(socket.create_connection, "__name__", "") == "refuse"


def probe() -> bool:
    """Try one connection to a documentation address (TEST-NET-3, never routed): True if the block refused it.
    The try is not kept in the list of attempts."""
    n = len(_ATTEMPTS)
    try:
        socket.create_connection(("203.0.113.1", 9), timeout=1).close()
    except OSError as e:
        return _MESSAGE in str(e)
    finally:
        del _ATTEMPTS[n:]
    return False


def unblock() -> None:
    for name, real in _REAL.items():
        setattr(_PATCHED[name], name, real)
    _REAL.clear()
