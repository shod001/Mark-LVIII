#!/usr/bin/env python3
"""
Connect Mark LVII to a FreeLLMAPI router running on this machine.

WHAT IT DOES
    1. finds the router's SQLite database and reads its unified API key,
    2. asks the router which models it currently has,
    3. writes the provider settings Mark LVII already knows how to read,
    4. points background/side-call requests at it and selects energy routing.

    Nothing is printed that could leak the key. If the router is not running the
    script still writes the address and says what to start.

USAGE
    python scripts/connect_freellmapi.py
    python scripts/connect_freellmapi.py --url http://127.0.0.1:3001/v1 --key <key>
    python scripts/connect_freellmapi.py --db ~/freellmapi/server/data/freeapi.db

The settings land in config/api_keys.json, which is already gitignored.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PROVIDER_ID = "openai_compat@freellmapi"
DEFAULT_DB = Path.home() / "freellmapi" / "server" / "data" / "freeapi.db"


def read_key(db_path: Path) -> str:
    if not db_path.exists():
        return ""
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            row = con.execute(
                "SELECT value FROM settings WHERE key = 'unified_api_key'"
            ).fetchone()
            return str(row[0]) if row else ""
        finally:
            con.close()
    except Exception:
        return ""


def list_models(base: str, key: str) -> list[str]:
    req = urllib.request.Request(
        base.rstrip("/") + "/models",
        headers={"Authorization": f"Bearer {key}"} if key else {},
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            data = json.loads(r.read().decode("utf-8"))
        rows = data.get("data") if isinstance(data, dict) else data
        return [str(m.get("id")) for m in (rows or []) if isinstance(m, dict) and m.get("id")]
    except Exception:
        return []


def pick_model(models: list[str]) -> str:
    if not models:
        return ""
    for needle in ("llama-3.3-70b", "llama-3.1-70b", "qwen", "gpt-4o-mini",
                   "gemini", "deepseek"):
        for name in models:
            if needle in name.lower():
                return name
    return models[0]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:3001/v1")
    ap.add_argument("--key", default="")
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--model", default="")
    args = ap.parse_args()

    key = args.key.strip() or read_key(Path(args.db).expanduser())
    if not key:
        print("⚠️  No FreeLLMAPI key found. Start the router once and open its "
              "dashboard, or pass --key.")
        print("    The address will still be saved so it can be filled in later.")
    models = list_models(args.url, key) if key else []
    model = args.model.strip() or pick_model(models)

    from memory.config_manager import (
        save_auto_route, save_provider_config, save_sidecar_provider,
    )
    save_provider_config(PROVIDER_ID, {
        "base_url": args.url,
        "api_key": key,
        "model": model,
        "catalog": "freellmapi",
    })
    save_sidecar_provider(PROVIDER_ID)
    save_auto_route("energy")

    print("✅ FreeLLMAPI wired in.")
    print(f"   address : {args.url}")
    print(f"   key     : {'found' if key else 'missing'}")
    print(f"   model   : {model or 'not selected — choose one in ENGINE & PROVIDERS'}")
    print(f"   models  : {len(models)} available" if models else
          "   models  : router not reachable yet (start it, then rerun)")
    print("   routing : energy (local first, Gemini fallback)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
