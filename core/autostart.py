"""
core/autostart.py — make the assistant present whenever the laptop is.

WHAT THIS OWNS
    One question and two answers: is this app registered to start at login, and
    how do we register or remove it? The three operating systems spell that
    differently, so the spellings live here rather than in the settings window:

        Windows   HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run
        macOS     ~/Library/LaunchAgents/com.marklvii.assistant.plist
        Linux     ~/.config/autostart/mark-lvii.desktop  (XDG autostart)

    Nothing here is installed by importing the module. `enable()` is called
    either by the settings toggle or, once, by setup.py — because the point of
    this release is that opening the laptop is enough.

WHY A SEPARATE FILE
    gui/window.py already had a working auto-start toggle, but it was reachable
    only from a button and it could not be reused by setup.py without importing
    the Qt window. This module has no UI dependency at all, so the installer,
    the settings panel and a test can all call the same code.

IT NEVER RAISES OUT OF A PUBLIC FUNCTION
    A permission problem, a missing registry key or a read-only home directory
    must not take the assistant down. Each public function returns a status and
    logs a one-line reason; the caller decides whether to show it.
"""
from __future__ import annotations

import os
import platform
import shlex
import sys
from pathlib import Path
from typing import Callable

OS = platform.system()          # "Windows" | "Darwin" | "Linux"
APP_KEY = "MarkLVII_AI"
APP_LABEL = "com.marklvii.assistant"
APP_NAME = "Mark LVIII"


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def _launch_command() -> tuple[str, str]:
    """(program, script) that starts the app the way a user would.

    Frozen builds launch the executable directly. Source builds use pythonw on
    Windows so no console flashes at login, and the ordinary interpreter
    elsewhere."""
    base = _base_dir()
    if getattr(sys, "frozen", False):
        return sys.executable, ""
    script = base / "main.py"
    if OS == "Windows":
        pythonw = Path(sys.executable).parent / "pythonw.exe"
        return (str(pythonw) if pythonw.exists() else sys.executable), str(script)
    return sys.executable, str(script)


def _linux_desktop() -> Path:
    return Path.home() / ".config" / "autostart" / "mark-lvii.desktop"


def _mac_plist() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{APP_LABEL}.plist"


def is_enabled() -> bool:
    """True when the OS will start this app at login."""
    try:
        if OS == "Windows":
            import winreg
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                 r"Software\Microsoft\Windows\CurrentVersion\Run",
                                 0, winreg.KEY_READ)
            try:
                winreg.QueryValueEx(key, APP_KEY)
                return True
            except FileNotFoundError:
                return False
            finally:
                winreg.CloseKey(key)
        if OS == "Darwin":
            return _mac_plist().exists()
        return _linux_desktop().exists()
    except Exception:
        return False


def enable(logger: Callable[[str], None] = print) -> tuple[bool, str]:
    """Register the app to start at login. Idempotent."""
    try:
        program, script = _launch_command()
        if OS == "Windows":
            import winreg
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                 r"Software\Microsoft\Windows\CurrentVersion\Run",
                                 0, winreg.KEY_ALL_ACCESS)
            try:
                command = f'"{program}" "{script}"' if script else f'"{program}"'
                winreg.SetValueEx(key, APP_KEY, 0, winreg.REG_SZ, command)
            finally:
                winreg.CloseKey(key)
            return True, "Auto-start enabled (Windows Run key)."

        if OS == "Darwin":
            plist = _mac_plist()
            plist.parent.mkdir(parents=True, exist_ok=True)
            args = "".join(
                f"    <string>{_xml_escape(a)}</string>\n"
                for a in ([program] + ([script] if script else []))
            )
            plist.write_text(
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
                '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
                '<plist version="1.0"><dict>\n'
                f'  <key>Label</key><string>{APP_LABEL}</string>\n'
                '  <key>ProgramArguments</key><array>\n'
                f'{args}'
                '  </array>\n'
                f'  <key>WorkingDirectory</key><string>{_xml_escape(str(_base_dir()))}</string>\n'
                '  <key>RunAtLoad</key><true/>\n'
                '  <key>KeepAlive</key><false/>\n'
                '</dict></plist>\n',
                encoding="utf-8",
            )
            return True, "Auto-start enabled (LaunchAgent)."

        desk = _linux_desktop()
        desk.parent.mkdir(parents=True, exist_ok=True)
        command = " ".join(shlex.quote(a) for a in ([program] + ([script] if script else [])))
        desk.write_text(
            "[Desktop Entry]\n"
            f"Name={APP_NAME}\n"
            f"Comment=Bilingual AI assistant\n"
            f"Exec={command}\n"
            f"Path={_base_dir()}\n"
            "Type=Application\n"
            "Terminal=false\n"
            "X-GNOME-Autostart-enabled=true\n"
            "X-KDE-autostart-after=panel\n",
            encoding="utf-8",
        )
        try:
            desk.chmod(0o755)
        except OSError:
            pass
        return True, "Auto-start enabled (XDG autostart)."
    except Exception as e:
        logger(f"[Autostart] could not enable: {type(e).__name__}: {e}")
        return False, f"Auto-start could not be enabled: {e}"


def disable(logger: Callable[[str], None] = print) -> tuple[bool, str]:
    """Remove the login registration. Idempotent."""
    try:
        if OS == "Windows":
            import winreg
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                 r"Software\Microsoft\Windows\CurrentVersion\Run",
                                 0, winreg.KEY_ALL_ACCESS)
            try:
                winreg.DeleteValue(key, APP_KEY)
            except FileNotFoundError:
                pass
            finally:
                winreg.CloseKey(key)
        elif OS == "Darwin":
            _mac_plist().unlink(missing_ok=True)
        else:
            _linux_desktop().unlink(missing_ok=True)
        return True, "Auto-start disabled."
    except Exception as e:
        logger(f"[Autostart] could not disable: {type(e).__name__}: {e}")
        return False, f"Auto-start could not be disabled: {e}"


def toggle(logger: Callable[[str], None] = print) -> tuple[bool, str]:
    """Flip the registration and report the new state."""
    if is_enabled():
        return disable(logger)
    return enable(logger)


def _xml_escape(text: str) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))
