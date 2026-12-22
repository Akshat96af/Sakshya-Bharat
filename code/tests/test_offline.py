"""sakshya_trail.offline: a process that cannot reach the network and keeps a list of what tried."""

import json
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from sakshya_trail import claims, offline
from sakshya_trail.ocr_worker import OcrWorker

CODE = Path(__file__).resolve().parents[1]
FAKE = [sys.executable, str(Path(__file__).parent / "fixtures" / "fake_ocr_worker.py")]


@pytest.fixture
def blocked():
    attempts = offline.block()
    yield attempts
    offline.unblock()


def test_a_connection_is_refused_and_listed(blocked):
    n = len(blocked)
    with pytest.raises(OSError, match="offline"):
        socket.create_connection(("127.0.0.1", 9), timeout=1)
    assert len(blocked) == n + 1 and "127.0.0.1" in blocked[-1]


def test_a_name_lookup_is_refused_and_listed(blocked):
    with pytest.raises(OSError, match="offline"):
        socket.getaddrinfo("example.org", 443)
    assert "example.org" in blocked[-1]


def test_a_socket_connect_is_refused_and_listed(blocked):
    s = socket.socket()
    try:
        with pytest.raises(OSError, match="offline"):
            s.connect(("127.0.0.1", 9))
    finally:
        s.close()
    assert "127.0.0.1" in blocked[-1]


def test_a_name_lookup_by_the_old_function_is_refused_too(blocked):
    with pytest.raises(OSError, match="offline"):
        socket.gethostbyname("example.org")
    assert "gethostbyname 'example.org'" in blocked[-1]


def test_a_datagram_is_refused_and_listed(blocked):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        with pytest.raises(OSError, match="offline"):
            s.sendto(b"x", ("127.0.0.1", 9))
    finally:
        s.close()
    assert "sendto ('127.0.0.1', 9)" in blocked[-1]


def test_the_probe_says_blocked_only_while_the_block_is_on_and_is_not_an_attempt():
    attempts = offline.block()
    try:
        n = len(attempts)
        assert offline.is_blocked() and offline.probe() is True and len(attempts) == n
    finally:
        offline.unblock()
    assert not offline.is_blocked()


def test_unblock_puts_the_socket_functions_back():
    real = socket.create_connection
    offline.block()
    assert socket.create_connection is not real
    offline.unblock()
    assert socket.create_connection is real


def test_the_ocr_worker_runs_with_the_network_blocked_and_says_so():
    """The real worker module. The engine name is unknown, so no OCR engine loads and the answer is quick."""
    req = (json.dumps({"id": 1, "path": str(CODE / "pytest.ini"), "engines": ["no-such-engine"]}) + "\n"
           + json.dumps({"id": 2, "probe": "network"}) + "\n")
    done = subprocess.run([sys.executable, "-m", "sakshya_trail.ocr_worker"], input=req, capture_output=True,
                          text=True, timeout=120, cwd=CODE, env={**__import__("os").environ, "PYTHONPATH": str(CODE)})
    reply, probe = (json.loads(x) for x in done.stdout.strip().splitlines()[-2:])
    assert reply["id"] == 1 and reply["ok"] and reply["reading"]["engine"] is None
    assert reply["offline"] is True and reply["network_attempts"] == []
    assert probe["id"] == 2 and probe["blocked"] is True                 # a real try, refused inside the worker


def test_the_selftest_passes_when_the_worker_reads_the_known_values_offline(tmp_path):
    w = OcrWorker(cmd=FAKE, first_timeout=20, timeout=5)
    try:
        ok, msg = claims.selftest(tmp_path / "receipt.png", {"utr": "435100000001", "amount_paise": 2000000},
                                  worker=w)
    finally:
        w.stop()
    assert ok, msg
    assert "435100000001" in msg and "network blocked" in msg


def test_the_selftest_fails_when_a_value_differs(tmp_path):
    w = OcrWorker(cmd=FAKE, first_timeout=20, timeout=5)
    try:
        ok, msg = claims.selftest(tmp_path / "receipt.png", {"utr": "435281902847", "amount_paise": 4850000},
                                  worker=w)
    finally:
        w.stop()
    assert not ok and "435100000001" in msg and "435281902847" in msg


def test_the_selftest_fails_when_the_engine_reached_for_the_network(tmp_path):
    w = OcrWorker(cmd=FAKE + ["--network-attempt"], first_timeout=20, timeout=5)
    try:
        ok, msg = claims.selftest(tmp_path / "receipt.png", {"utr": "435100000001", "amount_paise": 2000000},
                                  worker=w)
    finally:
        w.stop()
    assert not ok and "tried to reach the network (1 try, all refused" in msg
