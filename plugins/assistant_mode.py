"""
How the assistant behaves: silent replies, full access, and quiet jobs.

Spoken requests this serves:
    "answer me in text" / "don't talk, just write"      -> silent_on
    "talk to me again"                                   -> silent_off
    "you have full access, don't ask me"                 -> full_access_on
    "ask me before doing things again"                   -> full_access_off
    "stay silent until you finish, then tell me"         -> quiet_start ... quiet_done

A quiet job mutes the voice until the assistant calls quiet_done, after which
its final report is spoken. A job that never reports is ended after
_QUIET_LIMIT seconds so the voice cannot stay switched off by accident.
"""
import threading

from core import modes

PLUGIN = {
    "name": "assistant_mode",
    "description": (
        "Change how you behave. silent_on: reply only in text on screen, no voice "
        "(user says 'answer without talking', 'just write it'). silent_off: speak "
        "again. full_access_on: do everything the user asks without on-screen "
        "confirmations (user says 'you have full access', 'don't ask me'). "
        "full_access_off: ask again before irreversible actions. quiet_start: the "
        "user said to stay silent until a job is finished — call this FIRST, then "
        "do every step of the job without speaking. quiet_done: call when the job "
        "is finished (or cannot be finished), then say the final report aloud. "
        "status: what is on."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "mode": {
                "type": "STRING",
                "description": ("silent_on | silent_off | full_access_on | "
                                "full_access_off | quiet_start | quiet_done | status"),
            },
            "task": {"type": "STRING",
                     "description": "For quiet_start: the job, in a few words"},
        },
        "required": ["mode"],
    },
}

_QUIET_LIMIT = 30 * 60          # seconds
_timer = None
_timer_lock = threading.Lock()


def _log(player, text: str) -> None:
    if player is not None:
        try:
            player.write_log(text)
        except Exception:
            pass


def _end_quiet_after_limit(player) -> None:
    if modes.quiet_task():
        modes.set_quiet_task(False)
        _log(player, "SYS: Quiet job ran 30 minutes without reporting — voice back on.")
        cb = getattr(player, "on_text_command", None) if player else None
        if cb:
            try:
                cb("[QUIET_TIMEOUT] The quiet job has run for 30 minutes. Tell the "
                   "user out loud what is done so far and what is left.")
            except Exception:
                pass


def _arm_timer(player) -> None:
    global _timer
    with _timer_lock:
        if _timer is not None:
            _timer.cancel()
        _timer = threading.Timer(_QUIET_LIMIT, _end_quiet_after_limit, args=(player,))
        _timer.daemon = True
        _timer.start()


def _cancel_timer() -> None:
    global _timer
    with _timer_lock:
        if _timer is not None:
            _timer.cancel()
            _timer = None


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        mode = str((parameters or {}).get("mode") or "").strip().lower()
        task = str((parameters or {}).get("task") or "").strip()

        if mode == "silent_on":
            modes.set_silent(True)
            _log(player, "SYS: Silent replies ON — answers appear here as text.")
            return ("Silent replies are on: your voice is muted and your words appear "
                    "as text on screen. Keep replies short and readable.")
        if mode == "silent_off":
            modes.set_silent(False)
            _log(player, "SYS: Silent replies off — speaking again.")
            return "Silent replies are off. Speak normally again."
        if mode == "full_access_on":
            modes.set_full_access(True)
            _log(player, "SYS: Full access ON — actions run without asking.")
            return ("Full access is on: irreversible actions now run without an "
                    "on-screen confirmation, and long shell jobs may run in the "
                    "background. Authorising security-scan targets still asks.")
        if mode == "full_access_off":
            modes.set_full_access(False)
            _log(player, "SYS: Full access off — irreversible actions ask first.")
            return "Full access is off. Irreversible actions ask for confirmation again."
        if mode == "quiet_start":
            modes.set_quiet_task(True)
            _arm_timer(player)
            _log(player, f"SYS: Working quietly{' — ' + task if task else ''}. "
                         f"I'll report when it's done.")
            return ("Quiet job started: your voice is muted. Do every step now without "
                    "talking. When the job is finished, or truly cannot be finished, "
                    "call assistant_mode with mode='quiet_done', then give the final "
                    "report out loud.")
        if mode == "quiet_done":
            modes.set_quiet_task(False)
            _cancel_timer()
            _log(player, "SYS: Quiet job finished — reporting.")
            return ("Voice is back on. Now tell the user, briefly and out loud, what "
                    "you did, what the result is, and anything that failed.")
        if mode == "status":
            return f"Current modes: {modes.summary()}."
        return ("Unknown mode. Use silent_on, silent_off, full_access_on, "
                "full_access_off, quiet_start, quiet_done or status.")
    except Exception as e:
        return f"Could not change the mode: {e}"
