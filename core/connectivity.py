"""
Is the internet there right now? — the signal behind online/offline switching.

A DNS lookup alone is not enough (a captive portal or a cached resolver answers
without a working connection), and an HTTP request is slow and needs a library.
A plain TCP connect to a few well-known endpoints answers in milliseconds when
online and fails fast when not, with nothing but the standard library.

The answer is cached for a few seconds so many callers in the same moment cost
one probe, and a single flaky probe never flips the mode: going OFFLINE needs
two failed checks in a row, coming back ONLINE needs two good ones.
"""
from __future__ import annotations

import socket
import threading
import time

# Gemini's own endpoint first — "online" means "the thing we use is reachable",
# then two anycast resolvers as a tie-break when one host is having a bad day.
_PROBES = (
    ("generativelanguage.googleapis.com", 443),
    ("1.1.1.1", 443),
    ("8.8.8.8", 53),
)
_TTL = 4.0            # seconds a probe result is reused
_TIMEOUT = 2.0        # per endpoint

_lock = threading.Lock()
_last = (0.0, True)   # (monotonic time, raw result)
_state = True         # debounced answer
_streak = 0           # consecutive raw results disagreeing with _state


def _probe() -> bool:
    for host, port in _PROBES:
        try:
            with socket.create_connection((host, port), timeout=_TIMEOUT):
                return True
        except OSError:
            continue
    return False


def check(force: bool = False) -> bool:
    """Raw reachability, cached for a few seconds. Blocking (≤ ~6 s worst case)."""
    global _last
    now = time.monotonic()
    with _lock:
        if not force and now - _last[0] < _TTL:
            return _last[1]
    ok = _probe()
    with _lock:
        _last = (time.monotonic(), ok)
    return ok


def is_online(force: bool = False) -> bool:
    """Debounced reachability: flips only after two agreeing probes."""
    global _state, _streak
    raw = check(force)
    with _lock:
        if raw == _state:
            _streak = 0
        else:
            _streak += 1
            if _streak >= 2:
                _state, _streak = raw, 0
        return _state


def mark_offline() -> None:
    """A connection just failed for network reasons — believe it immediately."""
    global _state, _streak, _last
    with _lock:
        _state, _streak = False, 0
        _last = (time.monotonic(), False)


def local_port_open(host: str, port: int, timeout: float = 0.6) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False
