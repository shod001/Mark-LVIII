"""
Find, focus, minimise, maximise and close application windows by title.

On Windows and macOS this uses pygetwindow (already a dependency for the game
updater and chat takeover). On Linux it uses wmctrl when present — the same
tool the desktop actions already rely on — and says so plainly when it is not.
"""

import platform
import shutil
import subprocess

PLUGIN = {
    "name": "window_control",
    "description": (
        "List open windows, bring one to the front, minimise, maximise, or "
        "close a window by (part of) its title. Use when the user says 'switch "
        "to Chrome', 'minimise Spotify', 'close that window', or asks what is "
        "open. For opening a new app use open_app instead."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING",
                       "description": "list | focus | minimize | maximize | close"},
            "title": {"type": "STRING", "description": "Part of the window title"},
        },
        "required": ["action"],
    },
}

_OS = platform.system()
_NO_WINDOW = 0x08000000 if _OS == "Windows" else 0


def _linux_titles() -> list:
    if not shutil.which("wmctrl"):
        return []
    try:
        out = subprocess.run(["wmctrl", "-l"], capture_output=True, text=True,
                             timeout=5).stdout
    except Exception:
        return []
    titles = []
    for line in out.splitlines():
        parts = line.split(None, 3)
        if len(parts) == 4:
            titles.append(parts[3].strip())
    return titles


def _linux_action(action: str, title: str) -> str:
    if not shutil.which("wmctrl"):
        return ("Window control on Linux needs wmctrl. Install it with "
                "'sudo apt install wmctrl'.")
    flag = {"focus": "-a", "close": "-c", "minimize": "-r",
            "maximize": "-r"}.get(action)
    if action == "list":
        return "Open windows: " + (", ".join(_linux_titles()) or "none found") + "."
    if not flag or not title:
        return "Which window?"
    cmd = ["wmctrl", flag, title]
    if action == "minimize":
        cmd += ["-b", "add,hidden"]
    elif action == "maximize":
        cmd += ["-b", "add,maximized_vert,maximized_horz"]
    try:
        subprocess.run(cmd, capture_output=True, timeout=5)
        return f"{action.capitalize()}d the window matching '{title}'."
    except Exception as e:
        return f"Could not {action} that window: {e}"


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        action = str(parameters.get("action") or "list").strip().lower()
        title = str(parameters.get("title") or "").strip()

        if _OS == "Linux":
            return _linux_action(action, title)

        try:
            import pygetwindow as gw
        except Exception as e:
            return f"Window control is unavailable here: {e}"

        windows = [w for w in gw.getAllWindows() if (w.title or "").strip()]
        if action == "list":
            names = [w.title for w in windows][:20]
            return "Open windows: " + (", ".join(names) or "none found") + "."

        matches = [w for w in windows if title.lower() in w.title.lower()]
        if not matches:
            return f"No open window matches '{title}'."
        win = matches[0]
        try:
            if action == "focus":
                win.activate()
            elif action == "minimize":
                win.minimize()
            elif action == "maximize":
                win.maximize()
            elif action == "close":
                win.close()
            else:
                return "Unknown window action."
        except Exception as e:
            return f"Could not {action} '{win.title}': {e}"
        return f"{action.capitalize()}d the window '{win.title}'."
    except Exception as e:
        return f"The window tool failed: {type(e).__name__}: {e}"
