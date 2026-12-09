# Five-minute demo script

**Setup before you start**

```bash
python setup.py                      # deps + auto-start + wake model
python scripts/connect_freellmapi.py # optional: local free gateway
python main.py
```

Have ready: a terminal window, a text editor with unsaved text, an Arduino/ESP32
on USB (optional), and the FreeLLMAPI dashboard open in a browser.

---

## 0:00–0:30 — The hook

> "This is Mark LVIII. It lives on this laptop, speaks Arabic and English, and
> chooses between a local model and the cloud by itself. It is not a chatbot in
> a tab — it can act."

Show the HUD and the avatar. Say: **"Hey Jarvis."** It wakes.

## 0:30–1:15 — Gesture + bilingual

Put the laptop to sleep and open the lid. It is awake and reconnected.

> "It started with the laptop, and it came back from suspend on its own."

Now demonstrate the gesture: **clap twice, then "Hey Jarvis."**

Switch to Arabic:

> **"يا جارفيز، افتح المتصفح وابحث عن أخبار الطاقة المتجددة في مصر."**

Show the browser opening and the Arabic spoken reply.

## 1:15–2:15 — It acts on the computer

> **"Jarvis, what is using the most CPU right now?"** → process list.
> **"Copy the summary to my clipboard."** → clipboard tool.
> **"Write a file called notes.txt on the desktop with the top three points."**

Open the file to prove it happened.

## 2:15–3:00 — Powerful, but gated

> **"Run `rm -rf ~/Desktop/old-project`."**

A confirmation appears on the HUD. Explain:

> "The model cannot confirm its own destructive action. A person has to press
> the button."

Cancel it. Then run a safe command to show the shell bridge works.

## 3:00–3:45 — Hardware (the mechatronics moment)

> **"Send LED:ON to the Arduino."**

The LED lights. Then **"send SERVO:90"**. Explain that this is a serial bridge,
no cloud in the loop.

## 3:45–4:30 — Sustainability: local ↔ cloud, automatically

Open the FreeLLMAPI dashboard and show the token counter. Then stop the router
(or unplug the network) and ask a question. It still answers via Gemini.

> "The router prefers the local gateway on battery. When it disappears, the
> ladder falls through to the cloud — no setting to flip. `energy_advisor`
> reports the estimated watts and CO₂e, and green mode pins it local."

## 4:30–5:00 — Impact and close

> "For a student in Cairo with a modest laptop and no budget, this is a
> bilingual agent that works offline, respects privacy, and does not need a
> subscription. The same architecture runs on a small server for always-on
> tasks. That is Mark LVIII."

End on the architecture slide.

---

## Fallbacks if the network fails

- Use the local pipeline (Whisper + Ollama/FreeLLMAPI + Piper) — the demo still
  works with the network off.
- Pre-record the browser/hardware segments if the venue Wi-Fi is unreliable.
- Keep a second terminal with `python scripts/connect_freellmapi.py` ready.
