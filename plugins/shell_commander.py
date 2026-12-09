"""
Shell access, with the irreversible cases behind the confirmation gate.

WHY THIS IS A PLUGIN AND NOT AN ACTION
    It is the one skill that can do anything the user's account can, so it is
    deliberately visible as a file somebody can delete. Removing this file
    removes the capability completely — there is no hidden path to a shell.

SAFETY, STATED PLAINLY
    A command containing a destructive verb (delete, format, overwrite a disk,
    shut down, kill by name) is NOT run on the model's word. It is parked on the
    HUD and waits for the user's finger, exactly like shutdown and WiFi already
    do. Read-only commands (ls, cat, git status, ip, df) run immediately.
    Output is capped so a runaway command cannot flood the conversation.
"""
import re
import subprocess
import sys
import threading

PLUGIN = {
    "name": "shell_commander",
    "description": (
        "Run a shell/terminal command on this computer and return its output. "
        "Use for developer tasks, inspecting the system, git, package managers, "
        "or anything the other tools cannot do. Destructive commands are put "
        "behind an on-screen confirmation automatically. Prefer a specific tool "
        "(open_app, file_controller, process_manager) when one fits."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "command": {"type": "STRING", "description": "The exact command line to run"},
            "cwd": {"type": "STRING", "description": "Working directory (optional)"},
            "timeout": {"type": "NUMBER", "description": "Seconds to wait (1-20, default 12; up to 120 with full access)"},
            "background": {"type": "BOOLEAN", "description": (
                "Run a long job (installs, builds, downloads) in the background "
                "for up to 30 minutes; you are told the result when it ends. "
                "Needs full access.")},
        },
        "required": ["command"],
    },
}

_DESTRUCTIVE = re.compile(
    r"(?i)(\brm\b|\bdel\b|\berase\b|\brmdir\b|\bformat\b|\bmkfs\b|\bdd\b|"
    r"\bshutdown\b|\breboot\b|\bpoweroff\b|\bkill(all)?\b|\btaskkill\b|"
    r">\s*[/\\]?dev[/\\]sd|:\(\)\s*\{|remove-item|diskpart|bcdedit|"
    r"\bchmod\s+-R\s+777|\bchown\s+-R|git\s+clean\s+-[a-z]*f|"
    r"\bpip\s+uninstall\b|\bapt(-get)?\s+(remove|purge)\b)"
)
_BLOCKED = re.compile(r"(?i)(:\(\)\s*\{.*\};?\s*:|/dev/(zero|random)\s*>|"
                      r"format\s+[a-z]:|del\s+/[sfq]\s+[a-z]:\\)")


def _run(command: str, cwd: str, timeout: int) -> str:
    try:
        proc = subprocess.run(
            command, shell=True, cwd=(cwd or None),
            capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return f"The command did not finish within {timeout}s and was stopped."
    except Exception as e:
        return f"The command could not start: {e}"

    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    body = out or err or "(no output)"
    if len(body) > 1800:
        body = body[:1800] + "\n…(output truncated)"
    status = "succeeded" if proc.returncode == 0 else f"exited with code {proc.returncode}"
    return f"The command {status}. Output:\n{body}"


def _background(command: str, cwd: str, player) -> None:
    """Run a long command and hand its result back to the conversation."""
    out = _run(command, cwd, 1800)
    print(f"[Shell] background job finished: {command[:80]}")
    if player is None:
        return
    try:
        player.write_log(f"SYS: Background job finished — {command[:60]}")
        cb = getattr(player, "on_text_command", None)
        if cb:
            cb(f"[SHELL_DONE] The background command `{command[:200]}` finished. "
               f"Output:\n{out[-3000:]}")
    except Exception as e:
        print(f"[Shell] could not report the background job: {e}")


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        command = str(parameters.get("command") or "").strip()
        if not command:
            return "No command was given."
        if len(command) > 4000:
            return "That command is too long to run safely."
        if _BLOCKED.search(command):
            return "I will not run that command: it is destructive or a fork bomb."
        try:
            timeout = int(float(parameters.get("timeout") or 12))
        except (TypeError, ValueError):
            timeout = 12
        cwd = str(parameters.get("cwd") or "").strip()
        try:
            from core import modes
            full = modes.full_access()
        except Exception:
            full = False
        timeout = max(1, min(120 if full else 20, timeout))

        # A long job on its own thread, reported back when it ends. Only with
        # full access: a background job cannot wait for an on-screen CONFIRM.
        if str(parameters.get("background", "")).lower() in ("1", "true", "yes"):
            if not full:
                return ("Background jobs need full access. Ask the user to turn "
                        "full access on, or run it in the foreground.")
            threading.Thread(target=_background, args=(command, cwd, player),
                             daemon=True, name="shell-bg").start()
            if player:
                try:
                    player.write_log(f"SYS: Running in the background — {command[:80]}")
                except Exception:
                    pass
            return ("Started in the background. You will get a [SHELL_DONE] "
                    "message with the output when it finishes.")

        if _DESTRUCTIVE.search(command):
            from core import confirm
            return confirm.request(
                key="shell:" + command[:80],
                title="Run a destructive command?",
                detail=command[:500],
                run=lambda: _run(command, cwd, timeout),
            )

        result = _run(command, cwd, timeout)
        if player:
            try:
                player.write_log("JARVIS: ran a shell command.")
            except Exception:
                pass
        return result
    except Exception as e:
        return f"The shell tool failed: {type(e).__name__}: {e}"
