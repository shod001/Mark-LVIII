"""
core/modes.py — how the assistant behaves right now, readable from any thread.

    silent      replies appear as text on screen; nothing is played aloud
    full_access actions that normally wait for the on-screen CONFIRM run at once
    quiet_task  a job the user asked to be done without talking: replies are
                muted until the job is finished, then the report is spoken

`silent` and `full_access` are saved in the settings so they survive a
restart. `quiet_task` belongs to one job and is never saved.

Everything here is a plain flag behind a lock: the audio thread reads
`speaking_muted()` for every block it plays, so it must stay cheap.
"""
from __future__ import annotations

import threading

_lock = threading.Lock()
_state = {"silent": None, "full_access": None, "quiet_task": False}


def _load(key: str) -> bool:
    if _state[key] is None:
        try:
            from memory import config_manager as cm
            _state[key] = (cm.get_silent_replies() if key == "silent"
                           else cm.get_full_access())
        except Exception:
            _state[key] = False
    return bool(_state[key])


def _save(key: str, value: bool) -> None:
    def work():
        try:
            from memory import config_manager as cm
            (cm.save_silent_replies if key == "silent" else cm.save_full_access)(value)
        except Exception as e:
            print(f"[Modes] could not save {key}: {e}")
    threading.Thread(target=work, daemon=True, name=f"save-{key}").start()


def silent() -> bool:
    with _lock:
        return _load("silent")


def full_access() -> bool:
    with _lock:
        return _load("full_access")


def quiet_task() -> bool:
    with _lock:
        return bool(_state["quiet_task"])


def speaking_muted() -> bool:
    """True when the assistant's voice must not be played."""
    with _lock:
        return _load("silent") or bool(_state["quiet_task"])


def set_silent(on: bool, persist: bool = True) -> None:
    with _lock:
        _state["silent"] = bool(on)
    if persist:
        _save("silent", bool(on))


def set_full_access(on: bool, persist: bool = True) -> None:
    with _lock:
        _state["full_access"] = bool(on)
    if persist:
        _save("full_access", bool(on))


def set_quiet_task(on: bool) -> None:
    with _lock:
        _state["quiet_task"] = bool(on)


def summary() -> str:
    return (f"silent replies {'ON' if silent() else 'off'}, "
            f"full access {'ON' if full_access() else 'off'}, "
            f"quiet job {'running' if quiet_task() else 'none'}")


_SPEAK_RE = None


def asks_to_speak(text: str) -> bool:
    """True when the user is asking the assistant to use its voice again."""
    global _SPEAK_RE
    if _SPEAK_RE is None:
        import re
        _SPEAK_RE = re.compile(
            r"(?i)\b(talk|speak|say (it|something)|out loud|unmute|stop (being )?(quiet|silent)"
            r"|(exit|leave|end|stop) (the )?(quiet|silent)( mode)?)\b"
            r"|اتكلم|اتكلّم|تكلم|كلمني|كلّمني|احكي|اطلع من|الكوايت|وضع الصمت|ارفع صوتك|طلع صوت")
    return bool(_SPEAK_RE.search(text or ""))
