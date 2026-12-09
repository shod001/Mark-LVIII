"""
Prayer times and the Hijri date, from the Aladhan API.

A small, concrete example of the assistant being useful in the place it is
being demonstrated: Cairo, in Arabic or English, without the user opening a
website. The tool returns DATA; the model speaks it in the language of the
conversation, which is how every other tool works.

Offline is handled honestly: if the API cannot be reached the tool says so and
suggests the cached answer for today when one exists.
"""
import datetime as _dt
import json
import time
from pathlib import Path

PLUGIN = {
    "name": "prayer_times",
    "description": (
        "Get today's Islamic prayer times (Fajr, Dhuhr, Asr, Maghrib, Isha) and "
        "the Hijri date for a city. Use when the user asks about prayer times, "
        "the Hijri date, Ramadan, or when the next prayer is."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "city": {"type": "STRING", "description": "City, e.g. Cairo"},
            "country": {"type": "STRING", "description": "Country, e.g. Egypt"},
            "method": {"type": "NUMBER",
                       "description": "Calculation method id (5 = Egyptian General Authority)"},
        },
        "required": [],
    },
}

_CACHE = Path(__file__).resolve().parent.parent / "memory" / "prayer_cache.json"
_TTL = 6 * 3600


def _cache_read() -> dict:
    try:
        return json.loads(_CACHE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _cache_write(data: dict) -> None:
    try:
        _CACHE.parent.mkdir(parents=True, exist_ok=True)
        _CACHE.write_text(json.dumps(data), encoding="utf-8")
    except Exception:
        pass


def _fetch(city: str, country: str, method: int) -> dict:
    import requests
    url = "https://api.aladhan.com/v1/timingsByCity"
    params = {"city": city, "country": country, "method": method}
    r = requests.get(url, params=params, timeout=8)
    r.raise_for_status()
    payload = r.json()
    if not isinstance(payload, dict) or payload.get("code") != 200:
        raise RuntimeError("the prayer-times service returned an error")
    return payload.get("data") or {}


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        city = str(parameters.get("city") or "Cairo").strip()
        country = str(parameters.get("country") or "Egypt").strip()
        try:
            method = int(float(parameters.get("method") or 5))
        except (TypeError, ValueError):
            method = 5
        key = f"{city.lower()}|{country.lower()}|{method}|{_dt.date.today()}"

        cache = _cache_read()
        hit = cache.get(key)
        if hit and time.time() - float(hit.get("at") or 0) < _TTL:
            return hit.get("text", "")

        try:
            data = _fetch(city, country, method)
            timings = data.get("timings") or {}
            hijri = (data.get("date") or {}).get("hijri") or {}
            names = ("Fajr", "Sunrise", "Dhuhr", "Asr", "Maghrib", "Isha")
            parts = [f"{n} {str(timings.get(n, '')).split(' ')[0]}"
                     for n in names if timings.get(n)]
            hd = " ".join(x for x in (str(hijri.get("day", "")),
                                      str(hijri.get("month", {}).get("en", "")),
                                      str(hijri.get("year", ""))) if x)
            text = (f"Prayer times for {city}, {country}"
                    + (f" — Hijri {hd}" if hd else "")
                    + ": " + ", ".join(parts) + ".")
            cache[key] = {"at": time.time(), "text": text}
            _cache_write(cache)
            return text
        except Exception as e:
            if hit:
                return f"{hit.get('text', '')} (cached — the live service is unreachable: {e})"
            return f"Prayer times are unavailable right now: {e}"
    except Exception as e:
        return f"The prayer-times tool failed: {type(e).__name__}: {e}"
