"""
Inspect and manage running processes.

A process list is the one view that answers "why is the fan on?", "what is
using this port?" and "is the thing I asked for actually running?". Killing is
irreversible, so it goes through the same on-screen confirmation as shutdown.
"""
import os

PLUGIN = {
    "name": "process_manager",
    "description": (
        "List running processes, find what is using CPU or memory, or stop a "
        "process by name or PID. Use when the user asks what is running, what "
        "is slowing the computer down, or to close a stuck program. Killing is "
        "confirmed on screen first."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING",
                       "description": "list | top | find | kill"},
            "query": {"type": "STRING",
                      "description": "Process name fragment or PID (for find/kill)"},
            "limit": {"type": "NUMBER", "description": "How many rows (default 10)"},
        },
        "required": ["action"],
    },
}


def _rows(limit: int) -> list:
    import psutil
    out = []
    for p in psutil.process_iter(["pid", "name", "cpu_percent", "memory_percent"]):
        try:
            info = p.info
            out.append((float(info.get("cpu_percent") or 0),
                        float(info.get("memory_percent") or 0),
                        int(info.get("pid") or 0),
                        str(info.get("name") or "?")))
        except Exception:
            continue
    out.sort(key=lambda r: (r[0], r[1]), reverse=True)
    return out[:max(1, min(50, limit))]


def _fmt(rows: list) -> str:
    if not rows:
        return "No matching processes."
    lines = [f"{name} (pid {pid}) — CPU {cpu:.0f}%, memory {mem:.1f}%"
             for cpu, mem, pid, name in rows]
    return " | ".join(lines)


def _kill(query: str) -> str:
    import psutil
    q = query.strip().lower()
    if not q:
        return "Which process should I stop?"
    killed = []
    for p in psutil.process_iter(["pid", "name"]):
        try:
            name = str(p.info.get("name") or "").lower()
            pid = int(p.info.get("pid") or 0)
            if (q.isdigit() and pid == int(q)) or (not q.isdigit() and q in name):
                if pid == os.getpid():
                    continue
                p.terminate()
                killed.append(f"{p.info.get('name')} ({pid})")
        except Exception:
            continue
    if not killed:
        return f"No running process matches '{query}'."
    return "Asked to stop: " + ", ".join(killed[:8]) + "."


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        action = str(parameters.get("action") or "list").strip().lower()
        query = str(parameters.get("query") or "").strip()
        try:
            limit = int(float(parameters.get("limit") or 10))
        except (TypeError, ValueError):
            limit = 10

        if action == "kill":
            from core import confirm
            return confirm.request(
                key="kill:" + query,
                title=f"Stop process '{query}'?",
                detail="This ends the process immediately. Unsaved work may be lost.",
                run=lambda: _kill(query),
            )
        if action == "find":
            rows = [r for r in _rows(200) if query.lower() in r[3].lower()]
            return _fmt(rows[:limit])
        if action == "top":
            return _fmt(_rows(limit))
        return _fmt(_rows(limit))
    except Exception as e:
        return f"The process tool failed: {type(e).__name__}: {e}"
