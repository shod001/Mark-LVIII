"""
core/clap.py — "clap twice, then say Hey Jarvis".

WHY THIS EXISTS
    A wake word alone means the assistant is listening to every room sound all
    day. A double clap is a deliberate, physical gesture: cheap to detect, hard
    to trigger by accident, and it works across the room without a microphone
    being streamed to anyone. Clap twice, then the wake phrase is accepted.

WHAT IT IS NOT
    This is not speech recognition and it never leaves the machine. It reads
    the same int16 frames the microphone already produces and does four
    arithmetic operations per frame. No model, no download, no thread.

THE DETECTION RULE
    A clap is a SHARP, BROADBAND transient: a high peak compared with the room,
    a high crest factor (peak / RMS), and a very short life. A door, a cough or
    a word has a much lower crest factor or a longer rise. Two of them inside a
    configurable window (default 0.9 s) is the gesture.

    Thresholds are deliberately conservative. A missed clap costs one repeat; a
    false one wakes the assistant in the middle of a meeting. The noise floor
    adapts, so a loud room raises the bar instead of firing continuously.

USAGE
    det = ClapDetector(on_double=lambda: wake())
    # in the microphone callback, only while asleep:
    det.feed(indata)
"""
from __future__ import annotations

import time
from typing import Callable, Optional

import numpy as np

SAMPLE_RATE = 16000          # the rate main.py opens the microphone at
_MIN_GAP = 0.10              # two transients closer than this are one clap
_MAX_GAP = 1.10              # and further apart than this are not a pair
_COOLDOWN = 2.0              # ignore everything for a moment after a trigger
_DEBOUNCE = 0.06             # frames of the same clap


class ClapDetector:
    """Two sharp transients within `gap` seconds call `on_double` once."""

    def __init__(self, on_double: Callable[[], None],
                 threshold: float = 0.55,
                 gap: float = 0.9,
                 logger: Callable[[str], None] = print):
        self._on_double = on_double
        self._threshold = max(0.05, min(0.99, float(threshold)))
        self._max_gap = max(_MIN_GAP * 2, min(_MAX_GAP, float(gap)))
        self._logger = logger
        self._floor = 0.01
        self._last_onset = 0.0
        self._last_clap = 0.0
        self._armed_at = 0.0

    # ── the hot path ────────────────────────────────────────────────────────
    def feed(self, indata) -> None:
        """Consume one microphone block. Never raises, never blocks."""
        try:
            mono = self._mono(indata)
            if mono.size == 0:
                return
            peak = float(np.max(np.abs(mono)))
            rms = float(np.sqrt(np.mean(mono * mono))) + 1e-6
            now = time.monotonic()

            # The quietest recent frames are the room. Update slowly, and only
            # when this block is plausibly quiet, so a clap cannot raise it.
            if rms < self._floor * 1.8:
                self._floor = 0.995 * self._floor + 0.005 * rms
            self._floor = max(1e-4, min(self._floor, 0.35))

            crest = peak / rms
            loud_enough = peak >= max(self._threshold, self._floor * 8.0)
            sharp_enough = crest >= 2.2
            if not (loud_enough and sharp_enough):
                return

            if now - self._last_onset < _DEBOUNCE:
                return                       # still the same clap
            if now - self._last_clap < _COOLDOWN:
                self._last_onset = now
                return                       # recently fired; ignore the pair

            gap = now - self._last_onset
            if self._last_onset and _MIN_GAP <= gap <= self._max_gap:
                self._last_clap = now
                self._last_onset = 0.0
                try:
                    self._on_double()
                except Exception as e:
                    self._logger(f"[Clap] callback failed: {type(e).__name__}: {e}")
            else:
                self._last_onset = now
        except Exception as e:
            # The microphone callback must never die because of a detector.
            self._logger(f"[Clap] frame skipped: {type(e).__name__}: {e}")

    def reset(self) -> None:
        """Forget a half-finished gesture, e.g. when the assistant sleeps."""
        self._last_onset = 0.0

    # ── helpers ─────────────────────────────────────────────────────────────
    @staticmethod
    def _mono(indata) -> np.ndarray:
        arr = np.asarray(indata)
        if arr.ndim > 1:
            arr = arr.mean(axis=1)
        if arr.dtype == np.int16:
            arr = arr.astype(np.float32) / 32768.0
        elif arr.dtype == np.int32:
            arr = arr.astype(np.float32) / 2147483648.0
        else:
            arr = arr.astype(np.float32)
            if arr.size and np.max(np.abs(arr)) > 1.5:
                arr = arr / 32768.0
        return arr
