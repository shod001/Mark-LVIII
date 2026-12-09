# AI for Sustainable Innovation Hackathon 2026 — submission pack

**Project:** Mark LVIII — a bilingual (Arabic/English), privacy-first, agentic desktop assistant
**Track:** Agentic AI & Autonomous Intelligent Systems
**Team size:** 3–5 (fill in names)
**Event:** 28–29 December 2026, Triumph Luxury Hotel, Cairo

---

## The one-sentence pitch

> Mark LVIII is an autonomous AI agent that lives on your laptop, hears you in
> Arabic or English, controls your computer and hardware, keeps working while
> you are away — and automatically chooses the lower-energy model between a
> local gateway and the cloud.

## Why this fits "AI for Sustainable Innovation"

1. **Energy-aware inference routing.** Every background request can run on a
   local model or a cloud API. The router prefers the local endpoint on battery,
   checks that it is actually alive, and falls back to the cloud only when it is
   not. `plugins/energy_advisor.py` reports the trade-off in watts and estimated
   CO₂e/hour, and can pin the assistant to "green mode".
2. **No waste by default.** Providers, wake models and speech models are
   imported lazily. A feature you never use costs no RAM, no download and no
   network. Measured on the upstream project: the provider decision is 0.16 ms
   and loads nothing.
3. **Local-first privacy.** Whisper, Piper and the wake word run on the CPU.
   With a local engine, no audio, transcript or key leaves the machine.
4. **Accessibility and inclusion.** Arabic and English are first-class, not an
   afterthought: the prompt, the speech recogniser and the voice all follow the
   user's language. A culturally relevant `prayer_times` tool is included.

## What is new in this build (Mark LVIII)

| Area | What was added |
|---|---|
| Presence | Auto-start at login on Windows/macOS/Linux; starts awake; reconnects after suspend/lid-open |
| Gesture wake | Two claps arm the wake phrase; "Hey Jarvis" wakes; fully local, no cloud audio |
| Bilingual | English + Arabic enforced in the prompt; Whisper auto-detect; language-following Piper voice |
| Routing | `energy` / `local_first` / `cloud_first` / `off`; health-checked local endpoint; automatic fallback |
| FreeLLMAPI | One-key gateway to 80+ free providers, wired by `scripts/connect_freellmapi.py` |
| Power tools | `shell_commander`, `process_manager`, `clipboard_manager`, `window_control`, `hardware_bridge` |
| Sustainability | `energy_advisor` with power/CO₂e estimate and green/balanced modes |
| Culture | `prayer_times` (Aladhan API) with Hijri date and offline cache |
| Safety | Destructive shell/kill actions go through the existing on-screen confirmation gate |

## Deliverables checklist

- [x] Working prototype / MVP — `python main.py`
- [x] GitHub repository with source code
- [ ] Technical report (see `docs/TECHNICAL_REPORT.md`, export to PDF ≤10 pages)
- [ ] Presentation slides (outline below)
- [ ] Five-minute demo video (see `docs/DEMO_SCRIPT.md`)
- [x] AI model documentation (see `docs/MODEL_DOCUMENTATION.md`)

## Slide outline (10–12 slides)

1. Title + team + track
2. The problem: assistants are cloud-only, English-only, and always listening
3. The insight: an agent should be present, bilingual, and energy-aware
4. Architecture diagram (voice loop, tool registry, routers, providers)
5. Live demo stills: double clap → Arabic conversation → shell/hardware action
6. Auto local↔cloud routing and the sustainability argument
7. Safety model: confirmation gate, untrusted-content boundary, no telemetry
8. Evaluation: latency, fallback success, bilingual accuracy, energy estimate
9. Impact: students, small offices, low-connectivity settings
10. Scalability: providers, plugins, phone dashboard, cloud body
11. Roadmap (MCP tools, approval policy, event-driven proactivity)
12. Ask / thank you

## Judging-criteria mapping

| Criterion | Weight | Where it is answered |
|---|---|---|
| Innovation | 20% | Gesture wake, energy-aware routing, bilingual agent, agents-as-files |
| Technical excellence | 20% | Async voice loop, provider ladder, thread-safe Qt bridge, lazy imports |
| AI methodology | 20% | Gemini Live + Whisper/Piper + OpenAI-compatible fallback; model doc |
| Real-world impact | 15% | Arabic-first access, low-connectivity operation, sustainability |
| Scalability | 10% | Plugin/action discovery, provider catalog, phone dashboard, cloud body |
| User experience | 10% | HUD, voice confirmation, wake gestures, one-command setup |
| Presentation | 5% | Scripted 5-minute demo, measured numbers |

> Verify the presentation weight with the organisers — the published weights sum
> to 95%, so 5% was inferred.
