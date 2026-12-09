"""Keyboard and mouse control on Wayland, behind pyautogui's own names.

pyautogui drives X11. Under a Wayland compositor (niri here) its clicks and
keys reach only XWayland windows, or nothing, and its screenshots are black —
so every tool that "typed" or "clicked" reported success and did nothing.

This module speaks the same small API those tools already call
(`pyautogui.click`, `.hotkey`, `.typewrite`, `.scroll`, `.screenshot` …) and
does the work with:

    ydotool  (+ ydotoold)  pointer moves, clicks, wheel — through /dev/uinput
    wtype                  text and key combinations, any Unicode (Arabic too)
    grim                   screenshots

`install()` puts it in `sys.modules["pyautogui"]` when, and only when, the
session is Wayland and those tools work, so `import pyautogui` and every
`LazyModule("pyautogui")` in the project resolve to it without being edited.
On X11, Windows and macOS nothing changes.

Absolute pointer moves rely on the pointer having no acceleration (ydotool
moves to the corner, then by a relative amount). niri's `accel-profile "flat"`
for mice gives that; it was measured pixel-exact on the test laptop.
"""
from __future__ import annotations

import importlib.machinery
import io
import json
import os
import shutil
import subprocess
import sys
import time
import types
from collections import namedtuple

FAILSAFE = False
PAUSE = 0.05
Size = namedtuple("Size", "width height")
Point = namedtuple("Point", "x y")

_pos = [0, 0]
_held: set[str] = set()

# pyautogui key names -> xkb keysym names (what wtype expects).
_KEYS = {
    "enter": "Return", "return": "Return", "esc": "Escape", "escape": "Escape",
    "tab": "Tab", "backspace": "BackSpace", "delete": "Delete", "del": "Delete",
    "space": "space", "up": "Up", "down": "Down", "left": "Left", "right": "Right",
    "home": "Home", "end": "End", "pageup": "Prior", "pgup": "Prior",
    "pagedown": "Next", "pgdn": "Next", "insert": "Insert", "capslock": "Caps_Lock",
    "printscreen": "Print", "prtsc": "Print", "menu": "Menu", "apps": "Menu",
    "volumeup": "XF86AudioRaiseVolume", "volumedown": "XF86AudioLowerVolume",
    "volumemute": "XF86AudioMute", "playpause": "XF86AudioPlay",
    "nexttrack": "XF86AudioNext", "prevtrack": "XF86AudioPrev",
    "+": "plus", "-": "minus", "=": "equal", ",": "comma", ".": "period",
    "/": "slash", "\\": "backslash", ";": "semicolon", "'": "apostrophe",
    "[": "bracketleft", "]": "bracketright", "`": "grave",
}
_MODS = {"ctrl": "ctrl", "control": "ctrl", "ctrlleft": "ctrl", "ctrlright": "ctrl",
         "shift": "shift", "shiftleft": "shift", "shiftright": "shift",
         "alt": "alt", "altleft": "alt", "altright": "altgr", "option": "alt",
         "win": "logo", "winleft": "logo", "winright": "logo", "super": "logo",
         "command": "logo", "cmd": "logo", "meta": "logo"}
_BUTTON = {"left": 0x00, "right": 0x01, "middle": 0x02, "primary": 0x00, "secondary": 0x01}


def _keysym(key: str) -> str:
    k = str(key)
    low = k.lower()
    if low in _KEYS:
        return _KEYS[low]
    if len(low) in (2, 3) and low[0] == "f" and low[1:].isdigit():
        return low.upper()
    return k if len(k) == 1 else k


def _run(cmd: list[str], timeout: float = 15) -> None:
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"{cmd[0]} failed: {(r.stderr or r.stdout).strip()[:200]}")
    if PAUSE:
        time.sleep(PAUSE)


# ── availability ─────────────────────────────────────────────────────────────
def _socket() -> str:
    return os.environ.get("YDOTOOL_SOCKET") or os.path.join(
        os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"), ".ydotool_socket")


def _ensure_daemon() -> bool:
    if os.path.exists(_socket()):
        return True
    for cmd in (["systemctl", "--user", "start", "ydotool"],
                ["systemctl", "--user", "start", "ydotoold"]):
        try:
            subprocess.run(cmd, capture_output=True, timeout=10)
        except Exception:
            pass
        for _ in range(20):
            if os.path.exists(_socket()):
                return True
            time.sleep(0.1)
    return False


def usable() -> bool:
    """True on a Wayland session where the input tools are present."""
    return (sys.platform.startswith("linux")
            and bool(os.environ.get("WAYLAND_DISPLAY"))
            and all(shutil.which(t) for t in ("ydotool", "wtype")))


def install() -> bool:
    """Become `pyautogui` for the whole process on Wayland. Safe to call twice."""
    if not usable():
        return False
    mod = sys.modules[__name__]
    if sys.modules.get("pyautogui") is mod:
        return True
    _ensure_daemon()
    mod.__spec__ = mod.__spec__ or importlib.machinery.ModuleSpec("pyautogui", None)
    sys.modules["pyautogui"] = mod
    return True


# ── screen ───────────────────────────────────────────────────────────────────
def size() -> Size:
    try:
        out = subprocess.run(["niri", "msg", "--json", "outputs"], capture_output=True,
                             text=True, timeout=3).stdout
        outs = [o["logical"] for o in json.loads(out).values() if o.get("logical")]
        if outs:
            x0 = min(o["x"] for o in outs); y0 = min(o["y"] for o in outs)
            return Size(max(o["x"] + o["width"] for o in outs) - x0,
                        max(o["y"] + o["height"] for o in outs) - y0)
    except Exception:
        pass
    img = screenshot()
    return Size(*img.size)


def screenshot(imageFilename=None, region=None):
    from PIL import Image
    cmd = ["grim"]
    if region:
        x, y, w, h = (int(v) for v in region)
        cmd += ["-g", f"{x},{y} {w}x{h}"]
    data = subprocess.run(cmd + ["-"], capture_output=True, timeout=10, check=True).stdout
    img = Image.open(io.BytesIO(data)).convert("RGB")
    if imageFilename:
        img.save(imageFilename)
    return img


def onScreen(x, y) -> bool:
    w, h = size()
    return 0 <= x < w and 0 <= y < h


# ── pointer ──────────────────────────────────────────────────────────────────
def position() -> Point:
    return Point(*_pos)


def moveTo(x=None, y=None, duration=0.0, *a, **kw):
    if isinstance(x, (tuple, list)):
        x, y = x[0], x[1]
    x = _pos[0] if x is None else int(x)
    y = _pos[1] if y is None else int(y)
    _run(["ydotool", "mousemove", "--absolute", "-x", str(x), "-y", str(y)])
    _pos[:] = [x, y]


def moveRel(xOffset=0, yOffset=0, duration=0.0, *a, **kw):
    _run(["ydotool", "mousemove", "-x", str(int(xOffset)), "-y", str(int(yOffset))])
    _pos[:] = [_pos[0] + int(xOffset), _pos[1] + int(yOffset)]


move = moveRel


def mouseDown(x=None, y=None, button="left", *a, **kw):
    if x is not None:
        moveTo(x, y)
    _run(["ydotool", "click", hex(0x40 | _BUTTON.get(button, 0))])


def mouseUp(x=None, y=None, button="left", *a, **kw):
    if x is not None:
        moveTo(x, y)
    _run(["ydotool", "click", hex(0x80 | _BUTTON.get(button, 0))])


def click(x=None, y=None, clicks=1, interval=0.0, button="left", *a, **kw):
    if isinstance(x, (tuple, list)):
        x, y = x[0], x[1]
    if x is not None and y is not None:
        moveTo(x, y)
    code = hex(0xC0 | _BUTTON.get(button, 0))
    cmd = ["ydotool", "click"]
    if clicks > 1:
        cmd += ["--repeat", str(int(clicks)), "--next-delay", str(int(max(interval, 0.05) * 1000))]
    _run(cmd + [code])


def doubleClick(x=None, y=None, *a, **kw):
    click(x, y, clicks=2, button=kw.get("button", "left"))


def tripleClick(x=None, y=None, *a, **kw):
    click(x, y, clicks=3, button=kw.get("button", "left"))


def rightClick(x=None, y=None, *a, **kw):
    click(x, y, button="right")


def middleClick(x=None, y=None, *a, **kw):
    click(x, y, button="middle")


def dragTo(x=None, y=None, duration=0.3, button="left", *a, **kw):
    mouseDown(button=button)
    steps = max(1, int(duration / 0.03))
    sx, sy = _pos
    for i in range(1, steps + 1):
        moveTo(sx + (x - sx) * i // steps, sy + (y - sy) * i // steps)
    mouseUp(button=button)


def dragRel(xOffset=0, yOffset=0, duration=0.3, button="left", *a, **kw):
    dragTo(_pos[0] + xOffset, _pos[1] + yOffset, duration, button)


def scroll(clicks, x=None, y=None, *a, **kw):
    """Positive = up, like pyautogui."""
    if x is not None and y is not None:
        moveTo(x, y)
    _run(["ydotool", "mousemove", "--wheel", "-x", "0", "-y", str(int(clicks))])


def hscroll(clicks, x=None, y=None, *a, **kw):
    if x is not None and y is not None:
        moveTo(x, y)
    _run(["ydotool", "mousemove", "--wheel", "-x", str(int(clicks)), "-y", "0"])


vscroll = scroll


# ── keyboard ─────────────────────────────────────────────────────────────────
def typewrite(message, interval=0.0, *a, **kw):
    if isinstance(message, (list, tuple)):          # pyautogui also takes key names
        for k in message:
            press(k)
        return
    if not message:
        return
    cmd = ["wtype"]
    if interval:
        cmd += ["-d", str(int(interval * 1000))]
    _run(cmd + ["--", str(message)], timeout=60 + len(message) * (interval or 0.01))


write = typewrite


def hotkey(*keys, **kw):
    keys = [str(k).lower() for k in keys if k]
    mods = [_MODS[k] for k in keys if k in _MODS]
    rest = [k for k in keys if k not in _MODS]
    cmd = ["wtype"]
    for m in mods:
        cmd += ["-M", m]
    for k in rest:
        cmd += ["-k", _keysym(k)]
    for m in reversed(mods):
        cmd += ["-m", m]
    _run(cmd)


def press(keys, presses=1, interval=0.0, *a, **kw):
    keys = [keys] if isinstance(keys, str) else list(keys)
    for _ in range(max(1, int(presses))):
        for k in keys:
            if str(k).lower() in _MODS:
                hotkey(k)
            else:
                _run(["wtype", "-k", _keysym(k)])
            if interval:
                time.sleep(interval)


def keyDown(key, *a, **kw):
    k = str(key).lower()
    _held.add(k)
    _run(["wtype", "-M", _MODS[k]] if k in _MODS else ["wtype", "-P", _keysym(key)])


def keyUp(key, *a, **kw):
    k = str(key).lower()
    _held.discard(k)
    _run(["wtype", "-m", _MODS[k]] if k in _MODS else ["wtype", "-p", _keysym(key)])


class _Hold:
    def __init__(self, keys):
        self.keys = [keys] if isinstance(keys, str) else list(keys)

    def __enter__(self):
        for k in self.keys:
            keyDown(k)

    def __exit__(self, *exc):
        for k in reversed(self.keys):
            keyUp(k)


def hold(keys, *a, **kw):
    return _Hold(keys)


class FailSafeException(Exception):
    pass


def locateOnScreen(*a, **kw):
    raise NotImplementedError("image search is not available on Wayland")


locateCenterOnScreen = locateAllOnScreen = locateOnScreen
