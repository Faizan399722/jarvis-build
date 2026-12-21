# J.A.R.V.I.S. — Ultimate AI Assistant

**Just A Rather Very Intelligent System** — a local-first Windows desktop AI assistant built with Python and SQLite. Its brain can be a cloud API model you attach yourself (OpenRouter / Gemini / Groq free tiers, or paid ChatGPT / Claude / Grok / DeepSeek / Perplexity presets), a local Ollama model (Qwen 2.5 3B with a smaller fallback), or the built-in offline rules engine. Voice can use ElevenLabs or the local Windows voice.

It is a real application: an AI brain, voice I/O, PC control, seven specialist agents, persistent memory, research, market/paper-trading, product hunting, media editing, marketing, calendar, and a self-improvement system with approval gates.

---

## Highlights

- **Three integrated interfaces** sharing one backend and one state:
  1. **AI Operating System** — arc-reactor dashboard, telemetry, agents, mission timeline, live feed, processes, LLM status, quick commands.
  2. **AI Command Layer** — command stream, agent routing chips, multi-step task plan, output document, governance and usage panels, automation workflow strip.
  3. **JARVIS Core** — brain/model status, memory editor, agent runner, calendar + meetings, market & paper trading, configuration/security, decision logs and self-improvement.
- **Runs with zero third-party packages**: `psutil`, `Pillow`, `pyttsx3`, `vosk`, `pyautogui`, `pytesseract`, `yfinance`, `duckduckgo-search` simply unlock extra features when installed.
- **Attachable API brain**: paste an API key in Settings (⚙) — free OpenRouter/Gemini/Groq, or paid ChatGPT (OpenAI), Claude, Grok (xAI), DeepSeek, Perplexity presets — and JARVIS thinks with that model, replies streaming token by token. Routing: API primary → API fallbacks → local Ollama → offline rules. No key attached = fully local, exactly as before. Copilot and Meta AI have no public API, so the HUD says so instead of offering a fake connect button (Meta Llama models work via OpenRouter/Groq).
- **ElevenLabs voice (optional)**: paste an ElevenLabs key and JARVIS speaks with that voice (default voice ID `ZoiZ8fuDWInAcwPXaVeq`, changeable); without it, the local Windows voice is used.
- **Offline rules engine**: core commands (system status, files, apps, screenshots, reminders, memory, market math, media routing) work without an LLM and never wait for one — deterministic commands execute instantly.
- **Safe by default**: allowlists, confirmation dialogs for destructive/sensitive actions, emergency stop, activity log, backups, and no covert surveillance.
- **Local-first**: SQLite in `data/`, no telemetry. API keys live only in your `config.json` on your PC and are sent only to the provider you chose. If you attach an API brain, your prompts go to that provider — that is the trade for a smarter, faster brain.

---

## Requirements

| Item | Needed? | Notes |
|---|---|---|
| Windows 10/11, Python 3.10+ | Yes | Tkinter ships with python.org installers |
| API key (see provider table below) **or** Ollama + `qwen2.5:3b` | Recommended | OpenRouter/Gemini/Groq have free tiers; ChatGPT/Claude/Grok/DeepSeek/Perplexity presets are paid; Ollama is fully local/offline |
| `psutil`, `Pillow`, `pyttsx3` | Optional | Better telemetry, screenshots, TTS |
| `vosk` + model, `sounddevice` | Optional | Offline wake word + speech recognition |
| `pyautogui`, `pytesseract` + Tesseract | Optional | Mouse/keyboard automation, OCR |
| FFmpeg | Optional | Media editing |
| `yfinance`, `duckduckgo-search` | Optional | Market data, search client (keyless fallback exists) |

Designed for modest hardware: CPU inference works, the UI is lightweight Tkinter, and memory use is small.

---

## Quick start

```bat
:: 1. Install (core needs nothing; extras are optional)
install.bat

:: 2. (Recommended) install Ollama from https://ollama.com, then:
ollama pull qwen2.5:3b
ollama pull qwen2.5:0.5b

:: 3. Launch
start_jarvis.bat      :: desktop UI
start_cli.bat         :: terminal mode
```

Diagnostics:

```bat
py main.py --check
```

First launch creates `config.json` (from `config.example.json`) and `data/jarvis.db`. In the exe build both live **next to `JARVIS.exe`** (not in a temp folder), so your saved API keys, memory and tasks survive restarts — keep the exe in its own folder and back up `config.json` + `data/` together.

### Voice setup (offline STT)

1. `pip install -r requirements-voice.txt`
2. Download a small English Vosk model (e.g. `vosk-model-small-en-us-0.15`) from <https://alphacephei.com/vosk/models>
3. Extract it to `models/vosk-model-small-en-us-0.15` (path is configurable).
4. Enable the mic in the sidebar / header. Say **"Jarvis"**, then your command. Say "stop listening" to stop.

### API brain setup

Settings (⚙) has one-click presets for eight providers. Any of them can be the **primary** brain; the rest are automatic fallbacks.

| Provider | Free or paid | Get a key | Default model |
|---|---|---|---|
| OpenRouter | **FREE** tier | <https://openrouter.ai/keys> | `nvidia/nemotron-3-ultra-550b-a55b:free` |
| Gemini | **FREE** tier | <https://aistudio.google.com/apikey> | `gemma-4-31b-it` |
| Groq | **FREE** tier | <https://console.groq.com/keys> | `openai/gpt-oss-120b` |
| ChatGPT (OpenAI) | **PAID** | <https://platform.openai.com/api-keys> | `gpt-4o-mini` (cheap) |
| Claude (Anthropic) | **PAID** | <https://console.anthropic.com> | `claude-haiku-4-5` (cheap/fast) |
| Grok (xAI) | **PAID** | <https://console.x.ai> | `grok-4.3` |
| DeepSeek | **PAID**, cheap | <https://platform.deepseek.com> | `deepseek-chat` |
| Perplexity | **PAID** | <https://perplexity.ai/settings/api> | `sonar` (search-grounded answers) |
| Copilot | **No public API** | — | Use OpenRouter instead |
| Meta AI | **No public API** | — | Meta Llama via OpenRouter (`meta-llama/…`) or Groq |

1. Get a key from the table (start with a free one — OpenRouter, Gemini or Groq).
2. In the HUD press **⚙** (top right) or **LLM STATUS → ⚙ API keys**, paste the key into that provider's row, pick the **primary** brain, **Save settings**, then that row's **Test** button (it saves, then sends one tiny request to prove the key works).
3. Keys are saved only into `config.json` on your PC (fields `ai.api.api_key` and `ai.api.fallbacks[].api_key`). **Never send your key in chat or commit `config.json`.** The HUD only ever shows a masked hint like `••••9876`.
4. Routing order: primary API → fallback APIs → local Ollama → offline rules. If a provider is down or out of quota, JARVIS quietly tries the next brain and still answers.
5. **One OpenRouter key, many brands:** OpenRouter also sells ChatGPT/Claude/Grok/DeepSeek/Llama models — set the OpenRouter model to e.g. `anthropic/claude-sonnet-4-5` or `meta-llama/llama-4-maverick:free` and the HUD chip honestly shows that brand as **VIA OPENROUTER** (those models need paid credit on OpenRouter unless the name ends in `:free`). A ChatGPT Plus / Claude Pro subscription does **not** include API credit — API keys are billed separately by each provider.
6. Any other OpenAI-compatible endpoint can be used by editing `ai.api.provider/base_url/model` in `config.json` directly (provider `custom`); it survives Settings saves.

**Free limits, plainly:** OpenRouter free (`:free`) models share about **50 requests/day** across all free models on one account. Gemini free quota is **per model** (each model has its own daily allowance, roughly a thousand-plus requests/day for Gemma models, far less for the biggest Flash models). Groq free tier is rate-limited per model per day. When a free quota runs out, JARVIS falls back to the next brain instead of failing. Deterministic commands (open app, system status, reminders…) never consume API quota.

### ElevenLabs voice setup (optional)

1. Create a key at <https://elevenlabs.io> (profile → API keys).
2. HUD **⚙ Settings** → ElevenLabs voice → paste key → **Save** → **Test voice**.
3. The key lives in `config.json` field `voice.elevenlabs.api_key`, sent only to ElevenLabs. Default voice ID is `ZoiZ8fuDWInAcwPXaVeq` and model `eleven_flash_v2_5` (low latency); change `voice.elevenlabs.voice_id` in `config.json` for another voice.
4. **Free tier honesty:** ElevenLabs free accounts get a limited character allowance per month (about ten minutes of speech). When it runs out or the network fails, JARVIS automatically falls back to the local Windows voice. Long replies are capped before synthesis to protect the allowance.
5. "Stop speaking" interrupts ElevenLabs playback immediately.

### Free messaging setup (optional): WhatsApp · Telegram · phone alerts

Reminders/alerts go to every channel you set up, and you can command
`whatsapp par bhejo: …`, `telegram par bhejo: …`,
`phone par notification bhejo: …`. All three are free; secrets live only
in `config.json` (`messaging.*`) and are masked everywhere else.

1. **WhatsApp (CallMeBot, own number, text only):** see the current bot
   number on <https://www.callmebot.com>, save it in contacts, WhatsApp it
   `I allow callmebot to send me messages` — it replies with your API key.
   HUD **⚙ Settings → Free Messaging** → your number (country code, no `+`)
   + key → **Save** → **Test**. One-way: JARVIS can message you, replies
   don't come back. No unofficial WhatsApp automation is used.
2. **Telegram bot (two-way):** message **@BotFather** → `/newbot` → paste
   the token in Settings → **Save**. Then send your bot `/start`; it
   replies with your `chat_id` — paste that in Settings too. After that,
   messaging the bot runs JARVIS commands and answers on Telegram (voice
   notes when ElevenLabs is linked). Only your chat_id is answered.
3. **Phone notifications (ntfy):** install the **ntfy** app, subscribe to
   a hard-to-guess topic (anyone who knows the topic can read alerts),
   paste the topic in Settings → **Save** → **Test**.

### Optional external tools

- **FFmpeg** for media: `winget install Gyan.FFmpeg`
- **Tesseract OCR** for screen text: `winget install UB-Mannheim.TesseractOCR`

---

## Modes

| Mode | Purpose |
|---|---|
| **Assistant** | Everyday Q&A, voice, reminders, memory |
| **Serious** | Deep research, multi-step reports, fact-checking |
| **PC Operator** | Application/file workflows, approved automation, screen understanding |

Switch from the sidebar, or say *"switch to serious mode"*.

---

## Command examples

```
system status
open notepad
open folder C:\Users\me\Downloads
find file invoice
create folder C:\Users\me\Desktop\Project
read file C:\Users\me\notes.txt
take a screenshot
read text from screen
remind me in 10 minutes to stretch
search the web python asyncio tutorial
research the state of local LLMs
price of bitcoin
analyze AAPL
paper trade 2 BTC
remember my editor is VS Code
show my memory
list agents
ask coding agent review jarvis/tasks.py
switch to pc operator mode
emergency stop
```

Complex requests (research, product hunting, marketing, media, market analysis) are turned into multi-step plans by the task engine.

---

## Architecture

```
main.py                     Entry point (GUI / CLI / diagnostics)
config.example.json         All settings with defaults
jarvis/
  app.py                    Central controller; wires every module
  state.py                  Thread-safe shared state + event bus + confirmations
  config.py  db.py  deps.py  memory.py  security.py
  tasks.py                  Plan → execute → verify → report engine
  research.py  market.py  product.py  media.py  marketing.py
  calendar_manager.py  communication.py  self_improve.py
  ai/                       brain.py, intents.py, ollama_client.py, api_client.py
  agents/                   base.py, specialist.py (7 agents), manager.py
  pc/operations.py          Apps, files, screenshots, OCR, automation, terminal
  voice/                    tts.py, stt.py (Vosk wake word)
  vision/screen.py          Screen capture → OCR → AI description
  ui/                       app.py (3 interfaces), theme.py
tests/                      unit tests (core, HTML UI, API brain)
install.ps1 / install.bat    Installer
start_jarvis.bat            Desktop launcher
start_cli.bat               CLI launcher
run_tests.bat               Test runner
```

Data: `data/jarvis.db` (SQLite). Backups go to `backups/`. Screenshots go to `screenshots/`. Media output goes to `media_output/`.

---

## Configuration

Edit `config.json` (or the Config & Security screen). Sections:

- `general` — name, mode, theme
- `ai` — Ollama URL/model, `ai.api` (provider, base_url, model, api_key, fallbacks), timeouts, temperature, context
- `voice` — wake word, rate, volume, continuous listening, Vosk path, `voice.elevenlabs` (api_key, voice_id, model_id)
- `security` — confirmation rules, app allowlist, blocked paths, allowed roots
- `agent` / `memory` / `markets`

**Memory** can be inspected, edited and deleted in JARVIS Core → Memory, or with `show my memory` / `forget ...`.

---

## Security & privacy

- Destructive actions (delete, close apps, organize files, self-patch), software changes, system settings, screenshots, mic, mouse/keyboard, allowlist changes and outbound messages require explicit approval.
- Allowlisted applications only; protected system paths are blocked by default.
- **Emergency Stop** halts autonomous actions; it must be reset explicitly.
- Microphone and screenshots have visible indicators and privacy prompts.
- Terminal access is a small read-only allowlist with no pipes/redirects.
- No credential theft, surveillance, or permission bypasses are implemented.
- Self-improvement proposes diffs, compiles/tests, backs up, and only applies after approval.

External integrations (Google Calendar, SMS, calls) are **not** bundled with credentials. The integration points exist, and any provider you add must use its official authentication and may require an account or payment. API-brain and ElevenLabs keys are yours alone: stored only in `config.json` on your PC, masked in every status display, never logged.

---

## Honest limitations

- Market data can be delayed/historical; without `yfinance` the app uses a clearly-labelled **illustrative synthetic series**. No real trades or broker connections exist.
- Web research depends on internet access and free search endpoints; sources are never fabricated.
- OCR needs Tesseract; media needs FFmpeg; voice needs Vosk + a model; mouse/keyboard needs pyautogui. Missing tools are reported, never faked.
- Object removal / advanced inpainting is not included (reported as unavailable).
- Some optional packages may lack wheels for very new Python versions; the core still runs.
- The interface is Tkinter: HUD-styled panels and canvas animation, not a web-rendered 3D scene.

---

## Testing

```bat
run_tests.bat
:: or
py -m unittest discover -s tests -v
```

81 tests cover intents, config, memory CRUD, security/confirmation, brain/planning, market math, calendar, PC operations, task engine and media/product helpers.

See **FEATURES.md** for the complete feature matrix and **TROUBLESHOOTING.md** for common issues.
