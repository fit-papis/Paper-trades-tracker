"""Keep the Mac from idle-sleeping during market hours while the app runs, so flow and play prices have no holes.

Uses macOS's own `caffeinate -i` (prevents idle sleep only: closing the lid or the Apple menu's Sleep still
sleeps). It runs from KEEP_FROM to KEEP_UNTIL on trading days, ends by itself at KEEP_UNTIL (`-t`) or when the
app's process ends (`-w`). Turn it off with "keep_awake": false in settings.
"""
from __future__ import annotations

import datetime as dt
import logging
import os
import shutil
import subprocess
import sys
import threading
from typing import Callable, Optional

from tracker import clock, events

log = logging.getLogger(__name__)

KEEP_FROM = dt.time(9, 0)
KEEP_UNTIL = dt.time(16, 15)
AFTER_CLOSE_MIN = 15
CHECK_S = 60


def seconds_left(now: dt.datetime) -> int:
    """How long to stay awake from now (0 outside the window or on a non-trading day)."""
    b = events.session_bounds(now.date().isoformat())
    if b is None:
        return 0
    close = b[1] + AFTER_CLOSE_MIN       # 4:15 PM, or 1:15 PM on an early-close day
    until = min(KEEP_UNTIL, dt.time(close // 60, close % 60))
    if not KEEP_FROM <= now.time() < until:
        return 0
    return int((dt.datetime.combine(now.date(), until, now.tzinfo) - now).total_seconds())


def command(secs: int) -> Optional[list[str]]:
    exe = shutil.which("caffeinate") if sys.platform == "darwin" else None
    # -w: it also ends the moment the app's process does, even if the app is killed
    return [exe, "-i", "-t", str(secs), "-w", str(os.getpid())] if exe and secs > 0 else None


def run(stop: threading.Event, enabled: Callable[[], bool], now_fn: Callable = clock.now_ny,
        spawn: Callable = subprocess.Popen) -> None:
    proc = None
    try:
        while not stop.is_set():
            try:
                alive = proc is not None and proc.poll() is None
                cmd = command(seconds_left(now_fn())) if enabled() else None
                if cmd and not alive:
                    proc = spawn(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    log.info("keeping the Mac awake until %s", KEEP_UNTIL.strftime("%H:%M"))
                elif not cmd and alive:
                    proc.terminate()
            except Exception as e:  # noqa: BLE001 - staying awake is a nicety, never a reason to stop the app
                log.warning("keep awake: %r", e)
            stop.wait(CHECK_S)
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
