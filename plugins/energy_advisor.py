"""
Energy-aware operation — the sustainability half of "auto local or API".

WHAT IT DOES
    Reports the machine's power state and load, and explains which inference
    route is the lower-energy one right now:

        on battery        keep work local, where it costs the battery directly
        on mains          either route is fine; local avoids a network hop and
                          somebody else's data-centre draw
        local unreachable fall back to the cloud rather than stall

    `green_mode` pins the assistant to the local model when one is configured.
    `balanced` restores the automatic policy. Neither changes the conversation:
    they only decide which rung is tried first, and every rung still falls
    through if it fails.

HONESTY ABOUT THE NUMBER
    There is no wattmeter here. The power figure is the CPU package draw where
    the OS exposes it, otherwise an estimate from load. Carbon intensity is a
    documented default, not a measurement of the local grid. The tool says
    "estimated" every time for that reason.
"""
import platform
import shutil
import subprocess

PLUGIN = {
    "name": "energy_advisor",
    "description": (
        "Report battery, power source, CPU load and estimated energy use, and "
        "recommend the lower-energy inference route. Can switch to green mode "
        "(local model first) or balanced mode (automatic local/cloud routing). "
        "Use when the user asks about battery, power, heat, or sustainable "
        "operation."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING",
                       "description": "report | green_mode | balanced"},
        },
        "required": ["action"],
    },
}

_KWH_CARBON = 0.40      # kg CO2e per kWh, global average — an estimate
_CPU_TDP_W = 28.0       # conservative laptop-class package estimate


def _battery() -> dict:
    try:
        import psutil
        b = psutil.sensors_battery()
        if b is None:
            return {"present": False}
        secs = int(b.secsleft) if b.secsleft and b.secsleft > 0 else None
        return {"present": True, "percent": round(float(b.percent), 0),
                "plugged": bool(b.power_plugged), "secs": secs}
    except Exception:
        return {"present": False}


def _cpu_percent() -> float:
    try:
        import psutil
        return float(psutil.cpu_percent(interval=0.25))
    except Exception:
        return 0.0


def _route_label() -> str:
    try:
        from memory.config_manager import get_auto_route, get_sidecar_provider
        route = get_auto_route()
        pid = get_sidecar_provider()
        return f"{route}" + (f" via {pid}" if pid else " (no local provider set)")
    except Exception:
        return "unknown"


def _report() -> str:
    bat = _battery()
    cpu = _cpu_percent()
    watts = _CPU_TDP_W * (0.35 + 0.65 * min(1.0, cpu / 100.0))
    carbon = (watts / 1000.0) * _KWH_CARBON * 1000.0   # grams per hour

    bits = [f"CPU {cpu:.0f}%", f"estimated draw {watts:.0f} W",
            f"about {carbon:.0f} g CO2e/hour at the global average"]
    if bat.get("present"):
        bits.append(f"battery {bat['percent']:.0f}%"
                    + (" (charging)" if bat.get("plugged") else " (on battery)"))
        if bat.get("secs"):
            bits.append(f"{bat['secs'] // 3600}h {bat['secs'] % 3600 // 60}m left")
    else:
        bits.append("no battery detected")
    bits.append(f"routing: {_route_label()}")

    if bat.get("present") and not bat.get("plugged"):
        advice = "On battery — local inference is the lower-energy choice."
    elif bat.get("present"):
        advice = "On mains — either route is fine; local avoids the network hop."
    else:
        advice = "Desktop — local inference avoids cloud compute entirely."
    return "Estimated: " + "; ".join(bits) + ". " + advice


def _set_route(mode: str) -> str:
    try:
        from memory.config_manager import save_auto_route
        save_auto_route(mode)
        return f"Routing set to {mode}."
    except Exception as e:
        return f"Could not change routing: {e}"


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        action = str(parameters.get("action") or "report").strip().lower()
        if action in ("green", "green_mode", "local"):
            return _set_route("local_first")
        if action in ("balanced", "balance", "auto"):
            return _set_route("energy")
        if action in ("cloud", "cloud_first"):
            return _set_route("cloud_first")
        return _report()
    except Exception as e:
        return f"The energy tool failed: {type(e).__name__}: {e}"
