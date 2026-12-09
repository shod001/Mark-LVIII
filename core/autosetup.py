"""
Fetching what a feature needs, at the moment it is needed.

Two jobs:

1. **Offline readiness.** While the internet is still there, quietly get the
   local engine ready — Whisper for hearing, Piper for speaking, Ollama and a
   small model for thinking — so that when the connection drops the assistant
   switches to it instead of going silent. `prepare_offline()` runs once per
   launch in a background thread and only downloads what is missing.

2. **Tools on demand.** `ensure_package()` installs a Python package with pip,
   `ensure_tool()` installs a system program (nmap, gdb, radare2…) with the
   system package manager. A system install needs the administrator password;
   it is asked for through the system's own dialog (pkexec) and never typed or
   stored by the assistant.

Every step logs what it did and checks that it worked. Nothing is sent to
DEVNULL. Blocking — always call from a worker thread.
"""
from __future__ import annotations

import importlib
import importlib.util
import json
import platform
import shutil
import subprocess
import sys
import threading
import urllib.request
from typing import Callable

from core import connectivity

Log = Callable[[str], None]

OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_PIPER_VOICE = "en_US-lessac-medium"

_prep_lock = threading.Lock()
_prep_running = False


def _noop(_m: str) -> None:
    pass


def _auto_ok() -> bool:
    try:
        from memory.config_manager import get_auto_install_enabled
        return get_auto_install_enabled()
    except Exception:
        return True


# ── Python packages ──────────────────────────────────────────────────────────

def has_module(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except Exception:
        return False


def ensure_package(module: str, package: str | None = None, log: Log = _noop) -> bool:
    """Import name `module`, pip name `package`. True if importable afterwards."""
    if has_module(module):
        return True
    if not _auto_ok():
        log(f"SYS: {package or module} is not installed (auto-install is off).")
        return False
    if not connectivity.is_online():
        log(f"SYS: {package or module} is missing and there is no internet to fetch it.")
        return False
    pkg = package or module
    log(f"SYS: Installing {pkg} …")
    if has_module("pip"):
        cmd = [sys.executable, "-m", "pip", "install", pkg,
               "--disable-pip-version-check", "--quiet"]
    elif shutil.which("uv"):
        # A venv made by uv ships without pip; uv installs into it directly.
        cmd = [shutil.which("uv"), "pip", "install", "--python", sys.executable, pkg]
    else:
        log(f"ERR: cannot install {pkg} — this Python has neither pip nor uv.")
        return False
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        log(f"ERR: pip install {pkg} failed — {(r.stderr or r.stdout).strip()[-300:]}")
        return False
    importlib.invalidate_caches()
    ok = has_module(module)
    log(f"SYS: {pkg} {'installed ✓' if ok else 'installed but still not importable'}")
    return ok


# ── System programs ──────────────────────────────────────────────────────────

def _pkg_manager() -> list[str] | None:
    """The install command for this OS, without the package name."""
    sysname = platform.system()
    if sysname == "Linux":
        if shutil.which("apt-get"):
            return ["apt-get", "install", "-y"]
        if shutil.which("dnf"):
            return ["dnf", "install", "-y"]
        if shutil.which("pacman"):
            return ["pacman", "-S", "--noconfirm"]
        if shutil.which("zypper"):
            return ["zypper", "--non-interactive", "install"]
    if sysname == "Darwin" and shutil.which("brew"):
        return ["brew", "install"]
    if sysname == "Windows":
        if shutil.which("winget"):
            return ["winget", "install", "-e", "--accept-source-agreements",
                    "--accept-package-agreements", "--id"]
        if shutil.which("choco"):
            return ["choco", "install", "-y"]
    return None


def install_command(package: str) -> str:
    """The command a person would type, for the log when we cannot run it."""
    pm = _pkg_manager()
    if not pm:
        return f"(install '{package}' with your system's package manager)"
    needs_root = platform.system() == "Linux"
    return ("sudo " if needs_root else "") + " ".join(pm + [package])


def ensure_tool(binary: str, package: str | None = None, log: Log = _noop,
                timeout: int = 900) -> bool:
    """True if `binary` is on PATH, installing `package` first if needed."""
    if shutil.which(binary):
        return True
    pkg = package or binary
    if not _auto_ok():
        log(f"SYS: {binary} is not installed. Install it with: {install_command(pkg)}")
        return False
    pm = _pkg_manager()
    if pm is None:
        log(f"SYS: {binary} is not installed and no package manager was found.")
        return False
    cmd = pm + [pkg]
    if platform.system() == "Linux" and hasattr(__import__("os"), "geteuid") \
            and __import__("os").geteuid() != 0:
        # Passwordless sudo first (servers, containers); otherwise the desktop's
        # own password dialog. The assistant never sees the password.
        probe = subprocess.run(["sudo", "-n", "true"], capture_output=True) \
            if shutil.which("sudo") else None
        if probe is not None and probe.returncode == 0:
            cmd = ["sudo", "-n"] + cmd
        elif shutil.which("pkexec"):
            cmd = ["pkexec"] + cmd
        else:
            log(f"SYS: {binary} needs an administrator install: {install_command(pkg)}")
            return False
    log(f"SYS: Installing {pkg} ({' '.join(cmd[:2])} …) — approve the system prompt if asked.")
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        log(f"ERR: installing {pkg} timed out.")
        return False
    except Exception as e:
        log(f"ERR: installing {pkg} failed — {e}")
        return False
    if r.returncode != 0:
        log(f"ERR: installing {pkg} failed — {(r.stderr or r.stdout).strip()[-300:]}")
        return False
    ok = shutil.which(binary) is not None
    log(f"SYS: {binary} {'installed ✓' if ok else 'still not found after install'}")
    return ok


# ── Ollama ───────────────────────────────────────────────────────────────────

def ollama_running() -> bool:
    return connectivity.local_port_open("127.0.0.1", 11434)


def ollama_models() -> list[str]:
    try:
        with urllib.request.urlopen(OLLAMA_URL + "/api/tags", timeout=3) as r:
            data = json.loads(r.read().decode())
        return [m.get("name", "") for m in data.get("models", [])]
    except Exception:
        return []


def start_ollama(log: Log = _noop) -> bool:
    if ollama_running():
        return True
    exe = shutil.which("ollama")
    if not exe:
        return False
    log("SYS: Starting the local model server (ollama serve) …")
    try:
        # Its output goes to a log file, not DEVNULL, so a failure can be read.
        from pathlib import Path
        logf = Path.home() / ".cache" / "jarvis-ollama.log"
        logf.parent.mkdir(parents=True, exist_ok=True)
        fh = open(logf, "ab")
        subprocess.Popen([exe, "serve"], stdout=fh, stderr=fh,
                         start_new_session=True)
    except Exception as e:
        log(f"ERR: could not start ollama — {e}")
        return False
    import time
    for _ in range(30):
        if ollama_running():
            log("SYS: Local model server is up ✓")
            return True
        time.sleep(0.5)
    log("ERR: ollama did not come up — see ~/.cache/jarvis-ollama.log")
    return False


def ensure_ollama_model(model: str, log: Log = _noop) -> bool:
    if not start_ollama(log):
        return False
    have = ollama_models()
    base = model if ":" in model else model + ":latest"
    if model in have or base in have:
        return True
    if not connectivity.is_online():
        return False
    log(f"SYS: Downloading offline brain {model} (one time, a few GB) …")
    r = subprocess.run([shutil.which("ollama") or "ollama", "pull", model],
                       capture_output=True, text=True)
    if r.returncode != 0:
        log(f"ERR: ollama pull {model} failed — {(r.stderr or r.stdout).strip()[-300:]}")
        return False
    ok = model in ollama_models() or base in ollama_models()
    log(f"SYS: {model} {'ready for offline use ✓' if ok else 'pull finished but not listed'}")
    return ok


# ── Offline readiness ────────────────────────────────────────────────────────

def _settle_ollama_model() -> None:
    """Use a model the user already has rather than downloading another one —
    unless they picked one explicitly in offline_pipeline."""
    try:
        from memory.config_manager import load_api_keys, save_offline_pipeline
        explicit = (load_api_keys().get("offline_pipeline") or {}).get("ollama_model")
        if explicit or not ollama_running():
            return
        have = [m for m in ollama_models() if "embed" not in m]
        if have:
            save_offline_pipeline({"ollama_model": have[0]})
    except Exception:
        pass


def offline_status() -> tuple[bool, str]:
    """(ready, what is missing) for the local engine — cheap, no downloads."""
    from memory.config_manager import get_offline_pipeline
    _settle_ollama_model()
    cfg = get_offline_pipeline()
    missing = []
    if cfg.get("stt") == "whisper" and not has_module("faster_whisper"):
        missing.append("faster-whisper")
    if cfg.get("tts") == "piper":
        if not has_module("piper"):
            missing.append("piper-tts")
        else:
            try:
                from providers import tts_piper
                if not tts_piper.installed():
                    missing.append("a Piper voice")
            except Exception:
                pass
    if "ollama" in cfg.get("llm", ""):
        if not shutil.which("ollama") and not ollama_running():
            missing.append("Ollama")
        elif ollama_running():
            m = cfg.get("ollama_model", "")
            have = ollama_models()
            if m and m not in have and (m + ":latest") not in have:
                missing.append(f"the {m} model")
    return (not missing, ", ".join(missing))


def prepare_offline(log: Log = _noop) -> bool:
    """Download whatever the offline engine still lacks. Runs once at a time."""
    global _prep_running
    with _prep_lock:
        if _prep_running:
            return False
        _prep_running = True
    try:
        from memory.config_manager import get_offline_pipeline
        cfg = get_offline_pipeline()
        ready, missing = offline_status()
        if ready:
            if "ollama" in cfg.get("llm", ""):
                start_ollama(log)
            return True
        if not _auto_ok():
            log(f"SYS: Offline mode is missing {missing} (auto-install is off).")
            return False
        if not connectivity.is_online():
            return False
        log(f"SYS: Preparing offline mode — fetching {missing} in the background.")
        if cfg.get("stt") == "whisper":
            ensure_package("faster_whisper", "faster-whisper", log)
        if cfg.get("tts") == "piper" and ensure_package("piper", "piper-tts", log):
            try:
                from providers import tts_piper
                if not tts_piper.installed():
                    tts_piper.download(DEFAULT_PIPER_VOICE, log)
            except Exception as e:
                log(f"ERR: Piper voice download failed — {e}")
        if "ollama" in cfg.get("llm", ""):
            if not shutil.which("ollama"):
                # Ollama's installer is a root shell script; not run unattended.
                if platform.system() == "Linux":
                    log("SYS: For offline thinking install Ollama once: "
                        "curl -fsSL https://ollama.com/install.sh | sh")
                else:
                    log("SYS: For offline thinking install Ollama from ollama.com.")
            else:
                ensure_ollama_model(cfg.get("ollama_model", "llama3.2:3b"), log)
        ready, missing = offline_status()
        log("SYS: Offline mode ready ✓ — I'll switch to it automatically if the internet drops."
            if ready else f"SYS: Offline mode still needs: {missing}.")
        return ready
    finally:
        with _prep_lock:
            _prep_running = False
