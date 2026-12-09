"""
Voice control for the floating mini window (gui/mini.py).

"Go mini", "shrink", "floating mode" -> the orb.  "Full screen", "big mode",
"show the full window" -> back to the HUD.  "Security mode on/off" -> the red
ops console in the mini window.  Everything goes through thread-safe methods
on `player`; no widget is touched from here.
"""

PLUGIN = {
    "name": "mini_mode",
    "description": (
        "Switch the JARVIS window between the full HUD and a small floating orb "
        "(mini mode), and turn the mini window's SECURITY MODE console on or off. "
        "Use when the user says go mini, shrink, floating mode, minimise yourself, "
        "full window, big mode, or security mode on/off / hacker mode."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "mode": {"type": "STRING",
                     "description": "mini | full | security_on | security_off"},
        },
        "required": ["mode"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        mode = str((parameters or {}).get("mode", "")).strip().lower()
        if player is None or not hasattr(player, "set_mini_mode"):
            return "The window cannot be changed from here."
        if mode in ("mini", "small", "orb", "floating"):
            ok = player.set_mini_mode(True)
            return "Switched to the floating orb." if ok else "Mini mode is not available."
        if mode in ("full", "big", "normal", "hud"):
            player.set_mini_mode(False)
            return "Back to the full window."
        if mode in ("security_on", "security", "on"):
            ok = player.set_security_mode(True)
            return ("Security console is open in the mini window."
                    if ok else "Mini mode is not available.")
        if mode in ("security_off", "off"):
            player.set_security_mode(False)
            return "Security console closed."
        return "Say mini, full, security on or security off."
    except Exception as e:
        return f"Could not change the window: {e}"
