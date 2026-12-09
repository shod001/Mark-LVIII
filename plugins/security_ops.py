"""
Security workbench — reverse engineering, debugging and authorised pentesting.

What it does
------------
  tools          which security tools are installed, and install missing ones
  scope_add      record a host/network the user is AUTHORISED to test (asks on screen)
  scope_list     show the authorised scope
  recon          port + service scan of an in-scope target (nmap, or a built-in
                 TCP scan when nmap is missing)
  vuln_scan      nmap's safe vulnerability scripts against an in-scope target
  web_audit      passive check of a site: security headers, TLS, cookies, banner
  analyze_binary reverse-engineering triage of a file: type, hashes, protections,
                 interesting strings, imports, entry disassembly, then a written
                 assessment
  debug          run a program / script that is failing, capture the crash
                 (gdb backtrace for native code, traceback for Python) and
                 explain the root cause and the fix
  cve            look up known vulnerabilities for a product/version (NVD)
  hash           identify a hash, or hash a file

The rules it keeps — the ones a professional keeps
---------------------------------------------------
* ACTIVE testing (recon, vuln_scan) only touches loopback, private networks, or
  targets the user put in scope themselves through an on-screen confirmation.
  Anything else is refused with the reason. Passive checks (web_audit, cve) and
  analysing local files need no scope.
* No exploitation, no brute force, no denial of service, no evasion. Findings
  come with remediation, because the point is to fix things.

Slow work runs on a thread; the result goes to the panel under the head and
back into the conversation as [SECURITY_DONE] so JARVIS can talk it through.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

PLUGIN = {
    "name": "security_ops",
    "description": (
        "Cyber-security workbench for ethical hacking, reverse engineering and "
        "debugging. Use when the user asks to scan ports/services, check a host or "
        "network they own for vulnerabilities, audit a website's security headers "
        "or TLS, reverse engineer / analyse a binary or suspicious file, debug a "
        "crashing program or script, look up CVEs for a product, identify a hash, "
        "or install security tools (nmap, gdb, radare2, binwalk...). "
        "action: tools | install | scope_add | scope_list | recon | vuln_scan | "
        "web_audit | analyze_binary | debug | cve | hash. "
        "Active scans only run against localhost, private networks or targets the "
        "user has added to scope with scope_add."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description":
                       "tools, install, scope_add, scope_list, recon, vuln_scan, "
                       "web_audit, analyze_binary, debug, cve or hash"},
            "target": {"type": "STRING", "description":
                       "Host, IP, CIDR network or URL (recon, vuln_scan, web_audit, scope_add)"},
            "path": {"type": "STRING", "description":
                     "File path (analyze_binary, debug, hash)"},
            "args": {"type": "STRING", "description":
                     "Program arguments for debug, or tool name(s) for install"},
            "query": {"type": "STRING", "description":
                      "Product and version for cve, or the hash text for hash"},
        },
        "required": ["action"],
    },
}

# binary -> (package name for apt/dnf/pacman/brew, what it is for)
TOOLS = {
    "nmap":      ("nmap",          "port & service scanning"),
    "gdb":       ("gdb",           "debugging native programs"),
    "r2":        ("radare2",       "reverse engineering / disassembly"),
    "objdump":   ("binutils",      "disassembly and headers"),
    "readelf":   ("binutils",      "ELF headers and protections"),
    "strings":   ("binutils",      "printable strings in binaries"),
    "file":      ("file",          "file type identification"),
    "binwalk":   ("binwalk",       "firmware analysis"),
    "strace":    ("strace",        "system-call tracing"),
    "ltrace":    ("ltrace",        "library-call tracing"),
    "whois":     ("whois",         "domain ownership"),
    "dig":       ("dnsutils",      "DNS lookups"),
    "nikto":     ("nikto",         "web server checks"),
}

_TOP_PORTS = (21, 22, 23, 25, 53, 80, 110, 111, 135, 139, 143, 389, 443, 445,
              465, 587, 631, 993, 995, 1433, 1521, 1883, 2049, 2375, 3000, 3306,
              3389, 5000, 5432, 5672, 5900, 6379, 8000, 8008, 8080, 8443, 8888,
              9000, 9090, 9200, 11211, 27017)

_REPORT_DIR = Path(__file__).resolve().parent.parent / "reports" / "security"
_busy = threading.Lock()


# ── helpers ──────────────────────────────────────────────────────────────────

def _log(player, msg: str) -> None:
    if player is not None:
        try:
            player.write_log(msg)
        except Exception:
            pass
    print(f"[security_ops] {msg}")


def _run(cmd: list[str], timeout: int = 120, cwd: str | None = None) -> tuple[int, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           cwd=cwd, errors="replace")
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or "") if isinstance(e.stdout, str) else ""
        return -9, out + f"\n[timed out after {timeout}s]"
    except FileNotFoundError:
        return -1, f"{cmd[0]} is not installed"
    except Exception as e:
        return -1, f"{type(e).__name__}: {e}"


def _ask_model(prompt: str, fallback: str) -> str:
    try:
        from core import gemini
        out = gemini.text(prompt, tier=gemini.SMART, timeout_ms=90_000)
        return (out or "").strip() or fallback
    except Exception:
        return fallback


def _save_report(kind: str, name: str, text: str) -> str:
    try:
        _REPORT_DIR.mkdir(parents=True, exist_ok=True)
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", name)[:60] or "target"
        p = _REPORT_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}-{kind}-{safe}.md"
        p.write_text(text, encoding="utf-8")
        return str(p)
    except Exception as e:
        return f"(report not saved: {e})"


def _finish(player, title: str, summary: str, findings: list, report: str) -> None:
    """Show the result and hand it back to the conversation."""
    if player is not None:
        try:
            if findings:
                player.show_review(title, summary, findings)
            else:
                player.show_content(title, summary)
        except Exception:
            pass
        cb = getattr(player, "on_text_command", None)
        if callable(cb):
            try:
                cb(f"[SECURITY_DONE] {title}: {summary[:700]} | Full report: {report}. "
                   "Tell the user the key findings in two or three sentences and "
                   "offer the most important fix. Do not read the path aloud.")
            except Exception:
                pass


def _background(player, label: str, fn) -> str:
    if not _busy.acquire(blocking=False):
        return "A security job is already running; I'll report it when it finishes."

    def work():
        try:
            fn()
        except Exception as e:
            _log(player, f"ERR: {label} failed — {type(e).__name__}: {e}")
            _finish(player, label, f"{label} failed: {e}", [], "(none)")
        finally:
            _busy.release()

    threading.Thread(target=work, daemon=True, name=f"security-{label}").start()
    return (f"[STARTED] {label} is running in the background; results will appear "
            "on screen. Say one short sentence that you're on it.")


def _ensure(binary: str, player) -> bool:
    if shutil.which(binary):
        return True
    pkg = TOOLS.get(binary, (binary, ""))[0]
    try:
        from core import autosetup
        return autosetup.ensure_tool(binary, pkg, lambda m: _log(player, m))
    except Exception as e:
        _log(player, f"ERR: cannot install {binary}: {e}")
        return False


# ── scope ────────────────────────────────────────────────────────────────────

def _host_of(target: str) -> str:
    """'https://x.com:8443/a' -> 'x.com'; '10.0.0.0/24' stays a network."""
    t = (target or "").strip()
    if "://" in t:
        return urllib.parse.urlparse(t).hostname or ""
    if "/" in t:
        return t                       # CIDR network
    if t.count(":") == 1:
        return t.split(":")[0]         # host:port
    return t


def _addresses(target: str) -> list:
    t = (target or "").strip()
    try:
        return [ipaddress.ip_network(t, strict=False)]
    except ValueError:
        pass
    host = _host_of(t)
    try:
        infos = socket.getaddrinfo(host, None)
        return [ipaddress.ip_network(i[4][0]) for i in infos]
    except Exception:
        return []


def _in_scope(target: str) -> tuple[bool, str]:
    nets = _addresses(target)
    if not nets:
        return False, f"I could not resolve {target}."
    if all(n.is_private or n.is_loopback or n.is_link_local for n in nets):
        return True, "local/private"
    try:
        from memory.config_manager import get_security_scope
        scope = get_security_scope()
    except Exception:
        scope = []
    host = _host_of(target).lower()
    for s in scope:
        if s.lower() == host or s.lower() == target.strip().lower():
            return True, "authorised"
        try:
            sn = ipaddress.ip_network(s, strict=False)
            if all(n.subnet_of(sn) if n.version == sn.version else False for n in nets):
                return True, "authorised"
        except ValueError:
            continue
    return False, (f"{target} is a public address that is not in your authorised scope. "
                   "Only test systems you own or have written permission to test — "
                   "say 'add it to my scope' to confirm you are authorised.")


def _scope_add(target: str, player) -> str:
    target = (target or "").strip()
    if not target:
        return "Which host or network should I add to the authorised scope?"
    try:
        from core import confirm as confirm_gate
        from memory.config_manager import get_security_scope, save_security_scope
    except Exception as e:
        return f"Scope cannot be changed right now: {e}"

    def do() -> str:
        save_security_scope(get_security_scope() + [_host_of(target) or target])
        return f"{target} is now in your authorised testing scope."

    return confirm_gate.request(
        key=f"scope:{target}",
        title=f"Authorise security testing of {target}",
        detail=("Confirm you own this system or have written permission to test it. "
                "Active scans will be allowed against it."),
        run=do)


# ── recon / vuln scan ────────────────────────────────────────────────────────

def _tcp_scan(host: str) -> list[tuple[int, str]]:
    open_ports = []
    lock = threading.Lock()

    def probe(port):
        try:
            with socket.create_connection((host, port), timeout=0.8) as s:
                banner = ""
                try:
                    s.settimeout(0.8)
                    banner = s.recv(120).decode(errors="replace").strip()
                except Exception:
                    pass
                with lock:
                    open_ports.append((port, banner))
        except Exception:
            pass

    threads = [threading.Thread(target=probe, args=(p,)) for p in _TOP_PORTS]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return sorted(open_ports)


def _recon(target: str, player, vuln: bool) -> None:
    host = _host_of(target)
    label = "Vulnerability scan" if vuln else "Recon"
    _log(player, f"SYS: {label} of {target} started.")
    if _ensure("nmap", player):
        cmd = ["nmap", "-Pn", "-sV", "-T4", "--top-ports", "1000"]
        if vuln:
            cmd += ["--script", "vuln and safe"]
        code, out = _run(cmd + [host], timeout=900)
        raw = out
    else:
        if vuln:
            _finish(player, label, "nmap is needed for vulnerability scripts and "
                    "could not be installed.", [], "(none)")
            return
        ports = _tcp_scan(host)
        raw = "\n".join(f"{p}/tcp open  {b[:80]}" for p, b in ports) or "no open ports found"
    analysis = _ask_model(
        "You are a senior penetration tester writing for the system's owner. "
        "From this authorised scan output, list each exposed service, the risk "
        "it poses, and a concrete hardening step. Flag outdated versions and "
        "anything that should not be internet-facing. Be concise.\n\n" + raw[:12000],
        "Scan finished; model analysis unavailable. Raw output is in the report.")
    findings = []
    for line in raw.splitlines():
        m = re.match(r"^(\d+)/(tcp|udp)\s+open\s+(\S+)?\s*(.*)$", line.strip())
        if m:
            sev = "serious" if m.group(1) in ("23", "21", "445", "3389", "2375",
                                               "6379", "11211", "27017", "9200") else "note"
            findings.append({"heading": f"Port {m.group(1)}/{m.group(2)} open",
                             "detail": (m.group(3) or "") + " " + (m.group(4) or ""),
                             "severity": sev, "quote": "", "suggestion": ""})
        if "VULNERABLE" in line:
            findings.append({"heading": "Vulnerable", "detail": line.strip(),
                             "severity": "serious", "quote": "", "suggestion": ""})
    report = _save_report("vuln" if vuln else "recon", host,
                          f"# {label}: {target}\n\n## Assessment\n\n{analysis}\n\n"
                          f"## Raw output\n\n```\n{raw}\n```\n")
    _finish(player, f"{label} — {host}", analysis, findings[:40], report)


# ── web audit (passive) ──────────────────────────────────────────────────────

_SEC_HEADERS = {
    "strict-transport-security": "Enforces HTTPS (HSTS).",
    "content-security-policy": "Limits where scripts/styles can load from (XSS defence).",
    "x-content-type-options": "Stops MIME sniffing — should be 'nosniff'.",
    "x-frame-options": "Prevents clickjacking (or use CSP frame-ancestors).",
    "referrer-policy": "Controls how much URL leaks to other sites.",
    "permissions-policy": "Restricts camera, mic, geolocation and other features.",
}


def _web_audit(url: str, player) -> None:
    if "://" not in url:
        url = "https://" + url
    findings, notes = [], []
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (security-audit)"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            headers = {k.lower(): v for k, v in r.headers.items()}
            cookies = r.headers.get_all("Set-Cookie") or []
            status = r.status
    except Exception as e:
        _finish(player, "Web audit", f"Could not fetch {url}: {e}", [], "(none)")
        return
    for h, why in _SEC_HEADERS.items():
        if h not in headers:
            findings.append({"heading": f"Missing {h}", "detail": why,
                             "severity": "caution", "quote": "", "suggestion": f"Add the {h} header."})
    for h in ("server", "x-powered-by", "x-aspnet-version"):
        if h in headers:
            findings.append({"heading": f"Version disclosure: {h}", "detail": headers[h],
                             "severity": "note", "quote": "", "suggestion": "Hide or genericise it."})
    for c in cookies:
        name = c.split("=", 1)[0]
        low = c.lower()
        miss = [f for f in ("secure", "httponly", "samesite") if f not in low]
        if miss:
            findings.append({"heading": f"Cookie {name} lacks {', '.join(miss)}",
                             "detail": c[:160], "severity": "caution", "quote": "",
                             "suggestion": "Set Secure; HttpOnly; SameSite=Lax or Strict."})
    host = urllib.parse.urlparse(url).hostname or ""
    if url.startswith("https"):
        try:
            ctx = ssl.create_default_context()
            with socket.create_connection((host, 443), timeout=10) as s:
                with ctx.wrap_socket(s, server_hostname=host) as t:
                    cert = t.getpeercert()
                    notes.append(f"TLS {t.version()}, cipher {t.cipher()[0]}")
                    exp = ssl.cert_time_to_seconds(cert["notAfter"])
                    days = int((exp - time.time()) / 86400)
                    notes.append(f"certificate expires in {days} days")
                    if days < 21:
                        findings.append({"heading": "Certificate expiring soon",
                                         "detail": f"{days} days left", "severity": "serious",
                                         "quote": "", "suggestion": "Renew the certificate."})
        except Exception as e:
            findings.append({"heading": "TLS problem", "detail": str(e)[:200],
                             "severity": "serious", "quote": "", "suggestion": ""})
    summary = (f"{url} answered {status}. {'; '.join(notes)}. "
               f"{len(findings)} issue(s) found." if notes else
               f"{url} answered {status}. {len(findings)} issue(s) found.")
    report = _save_report("web", host, f"# Web audit: {url}\n\n{summary}\n\n" +
                          "\n".join(f"- **{f['heading']}** — {f['detail']}" for f in findings))
    _finish(player, f"Web audit — {host}", summary, findings, report)


# ── reverse engineering ──────────────────────────────────────────────────────

_INTERESTING = re.compile(
    r"(https?://\S+|\b\d{1,3}(?:\.\d{1,3}){3}\b|[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[a-z]{2,}"
    r"|password|passwd|secret|api[_-]?key|token|BEGIN [A-Z ]*PRIVATE KEY"
    r"|VirtualAlloc|WriteProcessMemory|CreateRemoteThread|LoadLibrary|GetProcAddress"
    r"|ptrace|execve|system\(|/bin/sh|cmd\.exe|powershell|RegSetValue|CryptEncrypt)",
    re.IGNORECASE)


def _hashes(p: Path) -> dict:
    h = {n: hashlib.new(n) for n in ("md5", "sha1", "sha256")}
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            for x in h.values():
                x.update(chunk)
    return {n: x.hexdigest() for n, x in h.items()}


def _py_strings(p: Path, minlen: int = 6, limit: int = 4000) -> list[str]:
    data = p.read_bytes()[:50_000_000]
    return [m.decode(errors="replace") for m in
            re.findall(rb"[\x20-\x7e]{%d,}" % minlen, data)][:limit]


def _analyze_binary(path: str, player) -> None:
    p = Path(os.path.expanduser(path)).resolve()
    if not p.is_file():
        _finish(player, "Binary analysis", f"No file at {p}.", [], "(none)")
        return
    _log(player, f"SYS: Reverse-engineering triage of {p.name} …")
    sections = [f"File: {p}\nSize: {p.stat().st_size} bytes"]
    sections.append("Hashes: " + json.dumps(_hashes(p)))
    if _ensure("file", player):
        sections.append("Type: " + _run(["file", "-b", str(p)], 20)[1].strip())
    head = p.read_bytes()[:4]
    if head == b"\x7fELF" and _ensure("readelf", player):
        hdr = _run(["readelf", "-h", "-l", "-d", "-s", "--wide", str(p)], 60)[1]
        prot = {
            "PIE": "DYN (" in hdr or "Position-Independent" in hdr,
            "NX": "GNU_STACK" in hdr and "RWE" not in hdr,
            "RELRO": "GNU_RELRO" in hdr,
            "Full RELRO": "BIND_NOW" in hdr or "FLAGS_1" in hdr and "NOW" in hdr,
            "Stack canary": "__stack_chk_fail" in hdr,
            "Fortify": "_chk@" in hdr,
        }
        sections.append("Protections: " + ", ".join(f"{k}={'yes' if v else 'NO'}"
                                                    for k, v in prot.items()))
        sections.append("Dynamic/imports (excerpt):\n" + "\n".join(
            l for l in hdr.splitlines() if "NEEDED" in l or " FUNC " in l)[:5000])
    elif head[:2] == b"MZ":
        sections.append("Windows PE executable.")
        if _ensure("objdump", player):
            sections.append(_run(["objdump", "-x", str(p)], 60)[1][:6000])
    if shutil.which("r2") or _ensure("r2", player):
        out = _run(["r2", "-q", "-e", "bin.relocs.apply=true", "-c",
                    "aa; afl~[3]; pdf @ main~:0..60", str(p)], 180)[1]
        sections.append("radare2 functions + main:\n" + out[:8000])
    elif shutil.which("objdump"):
        sections.append("Disassembly (head):\n" +
                        _run(["objdump", "-d", "--no-show-raw-insn", str(p)], 60)[1][:6000])
    strings = (_run(["strings", "-n", "6", str(p)], 60)[1].splitlines()
               if shutil.which("strings") else _py_strings(p))
    hits = sorted({s.strip()[:160] for s in strings if _INTERESTING.search(s)})[:150]
    sections.append("Interesting strings:\n" + "\n".join(hits))
    raw = "\n\n".join(sections)
    analysis = _ask_model(
        "You are an expert reverse engineer and malware analyst. From this static "
        "triage, explain what the program most likely does, its notable functions "
        "and imports, missing exploit mitigations, any indicators of malicious "
        "behaviour (with the evidence), and what to look at next in a debugger or "
        "disassembler. Be specific and concise.\n\n" + raw[:16000],
        "Static triage finished; model analysis unavailable — see the report.")
    findings = []
    if "NO" in "".join(s for s in sections if s.startswith("Protections")):
        findings.append({"heading": "Missing exploit mitigations",
                         "detail": next(s for s in sections if s.startswith("Protections")),
                         "severity": "caution", "quote": "", "suggestion":
                         "Rebuild with -fstack-protector-strong -D_FORTIFY_SOURCE=2 -pie -Wl,-z,relro,-z,now"})
    for h in hits[:15]:
        findings.append({"heading": "Indicator", "detail": h, "severity": "note",
                         "quote": "", "suggestion": ""})
    report = _save_report("re", p.name, f"# Reverse engineering: {p.name}\n\n## Assessment\n\n"
                          f"{analysis}\n\n## Triage\n\n```\n{raw}\n```\n")
    _finish(player, f"RE — {p.name}", analysis, findings, report)


# ── debugging ────────────────────────────────────────────────────────────────

def _debug(path: str, args: str, player) -> None:
    p = Path(os.path.expanduser(path)).resolve()
    if not p.exists():
        _finish(player, "Debug", f"No file at {p}.", [], "(none)")
        return
    argv = args.split() if args else []
    source = ""
    if p.suffix == ".py":
        import sys
        code, out = _run([sys.executable, str(p)] + argv, timeout=60, cwd=str(p.parent))
        try:
            source = p.read_text(errors="replace")[:12000]
        except Exception:
            pass
        how = "python"
    elif p.suffix in (".js", ".mjs") and shutil.which("node"):
        code, out = _run(["node", str(p)] + argv, timeout=60, cwd=str(p.parent))
        source = p.read_text(errors="replace")[:12000]
        how = "node"
    else:
        if _ensure("gdb", player):
            code, out = _run(["gdb", "-q", "-batch", "-ex", "run", "-ex", "bt full",
                              "-ex", "info registers", "-ex", "x/12i $pc",
                              "--args", str(p)] + argv, timeout=120, cwd=str(p.parent))
            how = "gdb"
        else:
            code, out = _run([str(p)] + argv, timeout=60, cwd=str(p.parent))
            how = "direct run"
    analysis = _ask_model(
        "You are an expert debugger. A program was run and this is what happened "
        f"(run via {how}, exit code {code}). Find the root cause, point to the exact "
        "line/function, and give the corrected code. If it ran cleanly, say so and "
        "mention any warnings.\n\nOUTPUT:\n" + out[-12000:] +
        ("\n\nSOURCE:\n" + source if source else ""),
        f"Exit code {code}. Output:\n{out[-1500:]}")
    report = _save_report("debug", p.name, f"# Debug: {p.name}\n\nExit code {code} ({how})\n\n"
                          f"## Diagnosis\n\n{analysis}\n\n## Output\n\n```\n{out[-20000:]}\n```\n")
    _finish(player, f"Debug — {p.name}", analysis, [], report)


# ── CVE lookup ───────────────────────────────────────────────────────────────

def _cve(query: str, player) -> None:
    url = ("https://services.nvd.nist.gov/rest/json/cves/2.0?resultsPerPage=12&keywordSearch="
           + urllib.parse.quote(query))
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            data = json.loads(r.read().decode())
    except Exception as e:
        _finish(player, "CVE lookup", f"NVD could not be reached: {e}", [], "(none)")
        return
    findings = []
    for v in data.get("vulnerabilities", []):
        c = v.get("cve", {})
        desc = next((d["value"] for d in c.get("descriptions", []) if d.get("lang") == "en"), "")
        score, sev = "", "note"
        for key in ("cvssMetricV31", "cvssMetricV30", "cvssMetricV2"):
            m = c.get("metrics", {}).get(key)
            if m:
                d = m[0].get("cvssData", {})
                score = f"{d.get('baseScore', '')} {d.get('baseSeverity', m[0].get('baseSeverity', ''))}"
                bs = float(d.get("baseScore") or 0)
                sev = "serious" if bs >= 7 else "caution" if bs >= 4 else "note"
                break
        findings.append({"heading": f"{c.get('id')} {score}".strip(), "detail": desc[:400],
                         "severity": sev, "quote": "", "suggestion": ""})
    summary = (f"{data.get('totalResults', 0)} CVE(s) match '{query}'; showing "
               f"{len(findings)} most relevant." if findings else f"No CVEs found for '{query}'.")
    report = _save_report("cve", query, f"# CVEs: {query}\n\n" + "\n".join(
        f"- **{f['heading']}** — {f['detail']}" for f in findings))
    _finish(player, f"CVEs — {query}", summary, findings, report)


# ── hashes ───────────────────────────────────────────────────────────────────

def _hash_id(text: str) -> str:
    t = text.strip()
    if t.startswith(("$2a$", "$2b$", "$2y$")):
        return "bcrypt"
    if t.startswith("$argon2"):
        return "Argon2"
    if t.startswith("$6$"):
        return "SHA-512 crypt"
    if t.startswith("$5$"):
        return "SHA-256 crypt"
    if t.startswith("$1$"):
        return "MD5 crypt"
    if re.fullmatch(r"[0-9a-fA-F]+", t):
        return {32: "MD5 or NTLM", 40: "SHA-1", 56: "SHA-224", 64: "SHA-256",
                96: "SHA-384", 128: "SHA-512"}.get(len(t), f"unknown {len(t)*4}-bit hex digest")
    return "not a recognised hash format"


# ── tools ────────────────────────────────────────────────────────────────────

def _tools_status() -> str:
    have = [b for b in TOOLS if shutil.which(b)]
    miss = [b for b in TOOLS if not shutil.which(b)]
    return (f"Installed: {', '.join(have) or 'none'}. Missing: {', '.join(miss) or 'none'}. "
            "Say 'install' with a tool name, or 'install all', and I'll fetch them.")


def _install(names: str, player) -> str:
    wanted = list(TOOLS) if names.strip().lower() in ("", "all", "everything") else \
        [n.strip() for n in re.split(r"[,\s]+", names) if n.strip()]
    alias = {"radare2": "r2", "binutils": "objdump"}
    wanted = [alias.get(w, w) for w in wanted]
    missing = [w for w in wanted if not shutil.which(w)]
    if not missing:
        return "Those tools are already installed."

    def job():
        done = [w for w in missing if _ensure(w, player)]
        fail = [w for w in missing if w not in done]
        msg = (f"Installed {', '.join(done) or 'nothing'}."
               + (f" Could not install {', '.join(fail)} — see the log." if fail else ""))
        _finish(player, "Security tools", msg, [], "(none)")

    return _background(player, "Tool install", job)


# ── entry point ──────────────────────────────────────────────────────────────

def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        p = parameters or {}
        action = str(p.get("action", "")).strip().lower()
        target = str(p.get("target", "") or "").strip()
        path = str(p.get("path", "") or "").strip()
        args = str(p.get("args", "") or "").strip()
        query = str(p.get("query", "") or "").strip()

        if action in ("tools", "status", "list"):
            return _tools_status()
        if action == "install":
            return _install(args or query or target, player)
        if action == "scope_add":
            return _scope_add(target, player)
        if action == "scope_list":
            from memory.config_manager import get_security_scope
            s = get_security_scope()
            return ("Authorised scope: " + ", ".join(s) + ". Local and private networks are always allowed."
                    if s else "No public targets authorised; local and private networks are allowed.")
        if action in ("recon", "scan", "vuln_scan"):
            if not target:
                return "Which host or network should I scan?"
            ok, why = _in_scope(target)
            if not ok:
                return why
            vuln = action == "vuln_scan"
            return _background(player, "Vulnerability scan" if vuln else "Recon",
                               lambda: _recon(target, player, vuln))
        if action == "web_audit":
            if not target:
                return "Which website should I audit?"
            return _background(player, "Web audit", lambda: _web_audit(target, player))
        if action in ("analyze_binary", "reverse", "re"):
            if not path:
                return "Which file should I analyse?"
            return _background(player, "Binary analysis", lambda: _analyze_binary(path, player))
        if action == "debug":
            if not path:
                return "Which program or script should I debug?"
            return _background(player, "Debug", lambda: _debug(path, args, player))
        if action == "cve":
            if not (query or target):
                return "Which product and version should I check for CVEs?"
            return _background(player, "CVE lookup", lambda: _cve(query or target, player))
        if action == "hash":
            if path:
                fp = Path(os.path.expanduser(path))
                if not fp.is_file():
                    return f"No file at {fp}."
                h = _hashes(fp)
                if player:
                    player.show_content(f"Hashes — {fp.name}",
                                        "\n".join(f"{k}: {v}" for k, v in h.items()))
                return f"SHA-256 of {fp.name} is {h['sha256'][:16]}…; all hashes are on screen."
            if query:
                return f"That looks like {_hash_id(query)}."
            return "Give me a hash or a file."
        return ("Unknown action. Use tools, install, scope_add, scope_list, recon, "
                "vuln_scan, web_audit, analyze_binary, debug, cve or hash.")
    except Exception as e:
        return f"The security tool hit an error: {type(e).__name__}: {e}"
