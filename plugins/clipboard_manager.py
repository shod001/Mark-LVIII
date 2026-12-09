"""
Read and write the system clipboard.

Useful on its own ("what did I copy?") and as the bridge between the assistant
and any application that has no API: copy a draft, paste it where the user is
working. pyperclip is already a dependency for the desktop tools.
"""

PLUGIN = {
    "name": "clipboard_manager",
    "description": (
        "Read the current clipboard, copy text to it, append to it, or clear "
        "it. Use when the user says 'copy this', 'paste that', 'what is on my "
        "clipboard', or wants text moved between applications."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING",
                       "description": "get | set | append | clear"},
            "text": {"type": "STRING", "description": "Text for set/append"},
        },
        "required": ["action"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        import pyperclip
        action = str(parameters.get("action") or "get").strip().lower()
        text = str(parameters.get("text") or "")

        if action == "get":
            current = pyperclip.paste() or ""
            if not current.strip():
                return "The clipboard is empty."
            return "The clipboard contains: " + current[:1200]
        if action == "set":
            if not text:
                return "There is no text to copy."
            pyperclip.copy(text)
            return f"Copied {len(text)} characters to the clipboard."
        if action == "append":
            if not text:
                return "There is no text to add."
            current = pyperclip.paste() or ""
            pyperclip.copy(current + text)
            return "Added the text to the clipboard."
        if action == "clear":
            pyperclip.copy("")
            return "Cleared the clipboard."
        return "Unknown clipboard action."
    except Exception as e:
        return f"The clipboard tool failed: {type(e).__name__}: {e}"
