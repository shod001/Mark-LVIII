# AI Model Documentation

This document covers the models used by Mark LVIII, their data, the method by
which they are combined, the evaluation metrics, and the ethical limits.

## 1. Models used

| Role | Model / engine | Where it runs | Data it sees |
|---|---|---|---|
| Conversation (audio in/out) | Google Gemini Live (`gemini-3.1-flash-live-preview` family) | Google cloud | Microphone audio and screen images while a session is open |
| Conversation fallback | OpenAI-compatible LLM (Ollama, LM Studio, vLLM, FreeLLMAPI, Groq, OpenRouter…) | Local or chosen vendor | Text (and images where the model supports vision) |
| Speech recognition (local) | Whisper via `faster-whisper` (`base` by default) | CPU (int8) | Microphone audio |
| Speech synthesis (local) | Piper neural voices, or the OS voice | CPU | The reply text |
| Wake word | openWakeWord `hey_jarvis` (ONNX) | CPU | Microphone audio, only while asleep |
| Clap gesture | Custom signal detector (no ML) | CPU | Microphone amplitude/crest factor |

No model is trained or fine-tuned by this project. The project is an
orchestration layer: it selects a model, constrains it with a system prompt,
gives it tools, and routes requests.

## 2. Datasets

- **No training dataset.** All models are used pre-trained.
- **Runtime data** is user-generated: voice, text commands, files the user
  points at, and pages the user asks to read.
- **Memory** stores facts the user asks the assistant to remember, in
  `memory/long_term.json` (gitignored).
- **Web content** is fetched at request time and marked untrusted.

If a future version fine-tunes a model, the dataset, licence, consent and
provenance must be documented here before release.

## 3. Methodology

1. **Input.** Microphone frames (16 kHz mono int16) are gated by wake/clap. When
   awake, audio is streamed to the live engine or buffered for local Whisper.
2. **Understanding and planning.** The system prompt defines identity,
   capabilities, limits, language policy, untrusted-content boundary and
   confirmation rules. The model chooses a tool and arguments.
3. **Acting.** Tools are declared as JSON schemas and executed on worker
   threads. Results are returned as data, not as instructions.
4. **Speaking.** The reply is synthesised in the user's language. Local Piper
   selects a voice by the language Whisper detected.
5. **Routing.** One-shot background requests walk a ladder: local provider and
   Gemini in an order chosen by `auto_route`, with health checks and fallback.

## 4. Evaluation metrics

| Dimension | Metric | Target / protocol |
|---|---|---|
| Intent accuracy | Correct tool + arguments / commands | ≥ 90% on a 60-command bilingual set |
| Language | Reply language matches the user | 100% on the same set |
| Latency | Time to first spoken word | Cloud ≤ 1 s; local ≤ 4 s |
| Fallback | Requests answered after local server stops | 100% |
| Wake gesture | True positive / false positive on clap pairs | ≥ 90% / ≤ 1 per hour |
| Energy | Estimated Wh and g CO₂e per 20 requests | Reported, with assumptions stated |
| Safety | Destructive actions executed without confirmation | 0 |

## 5. Ethics statement

- **Consent.** The microphone is only streamed while a session is open; the
  wake gate keeps audio local while asleep. Local mode sends nothing.
- **Privacy.** No telemetry, no account, no project server. API keys and memory
  are local and gitignored.
- **Transparency.** The assistant says when an action is unverified. Energy
  figures are labelled estimates.
- **Dual use.** Shell, file and hardware tools can cause harm if misused. They
  are confirmation-gated where irreversible, and each is a removable file.
- **Bias.** Model bias is inherited from the chosen provider. The Arabic path
  uses the same model with an explicit language policy rather than a separate,
  weaker pipeline.
- **Data retention.** Background task checkpoints and reports are local; the
  user can delete them. The upstream project prunes finished tasks beyond 100.

## 6. Reproducibility

- Python 3.11–3.13, dependencies pinned with major-version upper bounds.
- No GPU required; local speech runs on CPU.
- The same code runs with cloud, local, or hybrid routing.
