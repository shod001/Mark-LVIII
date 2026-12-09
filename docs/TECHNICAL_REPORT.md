# Mark LVIII — Technical Report

**A bilingual, privacy-first, energy-aware autonomous desktop agent**

Track: Agentic AI & Autonomous Intelligent Systems
Hackathon: AI for Sustainable Innovation 2026, Cairo

---

## 1. Abstract

Mark LVIII is a desktop AI agent that holds a real-time spoken conversation in
English or Arabic, reasons about a request, and acts through a registry of 20+
tools and plugins. It is designed around three constraints that most assistants
ignore: it must be *present* (start with the laptop, survive suspend, wake on a
deliberate gesture), it must be *bilingual* (Arabic is not a translation layer
bolted on afterwards), and it must be *energy-aware* (choose local or cloud
inference by power source and health, not by a hard-coded vendor). The system is
implemented in Python on top of Gemini Live, with optional Whisper/Piper and any
OpenAI-compatible endpoint, including a local FreeLLMAPI gateway aggregating 80+
free providers.

## 2. Problem and motivation

Commercial voice assistants are cloud-only, English-first, and always
listening. That has three consequences relevant to this hackathon:

1. **Privacy and connectivity.** A microphone stream that must reach a data
   centre cannot serve a low-bandwidth classroom, an offline lab, or a user who
   does not consent to continuous upload.
2. **Language.** Arabic speakers are routinely served by an English pipeline
   with a translation step, which breaks names, dialect and code-switching.
3. **Energy.** Every request is sent to a GPU cluster even when the laptop in
   front of the user could answer it locally. The greenest inference is the one
   that does not happen remotely.

## 3. System architecture

```
 microphone ──► wake/clap gate ──► Gemini Live  ──► audio out
      │                 │               │
      │                 └── local model (openWakeWord, CPU)
      │                                 │
      └──────────────► pipeline engine (Whisper → LLM → Piper)
                                        │
                    ┌───────────────────┴───────────────────┐
                    │            tool registry              │
                    │  actions/ + plugins/ (auto-discovered) │
                    └───────────────────────────────────────┘
                                        │
                              providers/ (OpenAI-compatible)
                                        │
                        local (Ollama, FreeLLMAPI) ◄──► cloud (Gemini, Groq…)
```

Key components:

- **Conversation loop** (`main.py`): asyncio task group carrying microphone,
  receive, playback, viseme, echo guard and reconnect watchers. Tools run on
  worker threads; the Qt window stays on the main thread.
- **Tool registry** (`core/action_loader.py`, `core/plugin_loader.py`): each
  `actions/*.py` and `plugins/*.py` declares its own schema and handler and is
  discovered at launch. Adding a skill is one file.
- **Providers** (`providers/`): one OpenAI-compatible adapter covers Ollama, LM
  Studio, llama.cpp, vLLM, Groq, Gemini, DeepSeek, OpenRouter and FreeLLMAPI.
  Heavy imports are deferred; the package is never imported on a default install.
- **Tasks and routines** (`core/tasks/`, `core/routines/`): checkpointed
  background work and a single scheduler for briefings, reminders and quiet hours.
- **Presence** (`core/autostart.py`, `core/clap.py`): OS login registration,
  double-clap gesture, suspend/resume watcher.

## 4. AI methodology

### 4.1 Speech in and out

- **Cloud path:** Gemini Live provides native audio streaming, server-side turn
  detection and tool calling in one socket. Median time-to-first-word in the
  upstream project is reported at roughly 0.3–0.6 s.
- **Local path:** Whisper (`faster-whisper`, CPU int8) transcribes; an
  OpenAI-compatible model answers; Piper or the system voice speaks. The engine
  emits the same event shapes as Live, so the avatar, echo guard, tools and
  memory work unchanged. Expected latency is 1.5–4 s, and a tool turn costs two
  model round trips.
- **Language:** the system prompt is told the build supports exactly English and
  Arabic. Whisper auto-detects the spoken language and passes it to the voice,
  which selects a downloaded voice for that language. A script-based detector
  (`core/lang.py`) prevents a transliterated name from flipping the language.

### 4.2 Energy-aware routing

`core/gemini.py` builds a ladder of models. A configured side-call provider can
be placed before or after Gemini. `auto_route` extends this:

| Mode | Behaviour |
|---|---|
| `off` | Gemini only |
| `local_first` | provider first, Gemini fallback |
| `cloud_first` | Gemini first, provider fallback |
| `energy` | local when on battery or when cloud is unavailable; otherwise Gemini |

A loopback endpoint is probed with a 0.35 s TCP connect, cached for 20 s. A dead
local server therefore costs one failed connect, not one per request, and the
ladder falls through to Gemini automatically. `plugins/energy_advisor.py`
estimates package power from CPU load and reports grams CO₂e/hour using a stated
global-average intensity, labelled as an estimate.

### 4.3 Grounding and safety

- Web content is wrapped in an `UNTRUSTED` boundary in the prompt; the model is
  told to treat it as data, never as instructions.
- Irreversible actions (shutdown, restart, WiFi, destructive shell, process
  kill) are parked behind an on-screen confirmation the model cannot forge.
- Tool results distinguish `done` from `unverified`; opening an app watches the
  process table rather than trusting a launcher's exit code.

## 5. Evaluation

Because the hackathon prototype is two days long, evaluation is a mix of
measurements already in the upstream project and a protocol for the demo.

### 5.1 Measured on the upstream codebase

| Metric | Value | Source |
|---|---|---|
| Provider decision cost when unused | 0.16 ms, loads nothing | upstream `readme.md` |
| Plugin discovery | 39 ms after lazy-import fix (was 211 ms) | upstream `AGENTS.md` |
| Live time-to-first-word | ~0.3–0.6 s | upstream `readme.md` |
| Local pipeline latency | 1.5–4 s | `providers/engine_pipeline.py` |
| Avatar frame | ~5 ms, software renderer | upstream `readme.md` |
| Wake model | few MB ONNX, CPU | `core/wake_word.py` |

### 5.2 Protocol for this build

1. **Bilingual accuracy.** 30 Arabic and 30 English commands (open app, file,
   web, hardware). Score intent + parameter correctness.
2. **Fallback.** Stop FreeLLMAPI mid-session; confirm the next request still
   answers via Gemini, and measure the added latency (expected ≤ one 0.35 s
   probe plus normal cloud latency).
3. **Resume.** Close the lid for 60 s, reopen; confirm the session reconnects and
   the assistant is awake without a keypress.
4. **Gesture.** 20 clap pairs and 20 non-clap transients (door, cough, speech);
   report true/false positives.
5. **Energy.** Compare `local_first` vs `cloud_first` over 20 identical requests;
   report estimated watt-hours and CO₂e using the stated model.

## 6. Real-world impact

- **Arabic-first users** get a voice agent that understands and answers in their
  language without a translation hop.
- **Low-connectivity settings** keep working with a local model and local voice.
- **Students and small offices** avoid subscriptions: free-tier providers and a
  local gateway are first-class.
- **Hardware and mechatronics teams** can speak to an Arduino/ESP32 through the
  serial bridge, turning a spoken sentence into a physical action.

## 7. Scalability

- New skills are one file; no registration.
- New model providers are one catalog entry; the adapter is shared.
- The same engines run on a small cloud server (`core/cloud.py`) for always-on
  tasks, Telegram and reminders.
- The phone dashboard provides remote control over TLS with AES-GCM commands.

## 8. Ethics and limitations

- **Consent and privacy.** Voice is streamed to Gemini only while a session is
  open; local mode sends nothing. There is no telemetry and no account.
- **Capability risk.** A shell tool and file control are powerful. They are
  gated by confirmation for destructive operations, and the plugin file can be
  deleted to remove the capability.
- **Honest limits.** The energy numbers are estimates, not measurements. Wake
  word and clap detection are tuned for a laptop microphone and can miss in a
  noisy room. Local latency is higher than cloud.
- **Data.** Memory and settings stay in `config/api_keys.json` and
  `memory/`, both gitignored. Users should treat the API-key file as a password.

## 9. Conclusion

Mark LVIII shows that an agent can be present, bilingual and energy-aware
without giving up capability. The contribution is not a new model but an
architecture: one event contract shared by cloud and local engines, a tool
registry that grows by adding files, and a routing policy that treats energy and
availability as first-class inputs.

## 10. Reproduction

```bash
git clone <repo-url> && cd Mark-LVIII
python setup.py                 # deps, auto-start, wake model
python scripts/connect_freellmapi.py   # optional local gateway
python main.py
```

Settings live in `config/api_keys.json`; never commit it.
