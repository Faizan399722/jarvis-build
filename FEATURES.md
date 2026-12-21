# J.A.R.V.I.S. Feature Matrix

Legend:
- **Implemented** — works out of the box with the standard library.
- **Implemented + optional** — works when the named free dependency/tool is installed.
- **Integration structure** — code and UI exist, but activation needs credentials/hardware you must supply.
- **Not included by design** — intentionally absent for safety.

## Interfaces
| Feature | Status | Notes |
|---|---|---|
| AI Operating System dashboard | Implemented | Arc reactor, telemetry gauges, active agents, mission timeline, feed, processes, LLM status, quick commands |
| AI Command Layer | Implemented | Command stream, agent chips, task plan, output, governance, usage, workflow strip |
| JARVIS Core | Implemented | Brain, memory, agents, calendar, market, config/security, logs/self-improvement |
| Shared state across all three | Implemented | One `State` + event bus |

## AI Brain
| Feature | Status | Notes |
|---|---|---|
| Cloud API brain | Implemented + optional | Presets: OpenRouter/Gemini/Groq (free tiers) + ChatGPT/Claude/Grok/DeepSeek/Perplexity (paid) + custom OpenAI-compatible; user pastes own key in Settings or config.json; Copilot/Meta AI have no public API (Llama via OpenRouter/Groq) |
| Streaming replies | Implemented | API (and Ollama) tokens stream into the HUD as they arrive |
| Brain fallback chain | Implemented | API primary → API fallbacks → Ollama → offline rules; quota/outage falls through |
| Local LLM conversation | Implemented + optional | Ollama + Qwen 2.5 3B / 0.5B fallback |
| Offline rules engine | Implemented | Core commands and honest fallbacks without an LLM |
| Context from previous conversation | Implemented | SQLite conversation history passed to the model |
| Task planning / decomposition | Implemented | LLM JSON plans with heuristic fallback |
| Agent selection | Implemented | Keyword routing + explicit chips/delegation |
| Error recovery | Implemented | Failed steps retried with model guidance |
| Clarification questions | Implemented | Ambiguous short commands are rejected with a question |

## Voice
| Feature | Status | Notes |
|---|---|---|
| Text-to-speech | Implemented + optional | ElevenLabs (own key, flash model) → pyttsx3 → Windows SAPI; stop interrupts playback |
| Wake word "Jarvis" | Implemented + optional | Vosk + sounddevice + model |
| Continuous listening option | Implemented + optional | Config flag |
| Interrupt/stop commands | Implemented | "stop listening", "stop speaking" |
| Rate/volume controls | Implemented | Config + UI |
| Mic indicator & privacy control | Implemented | Header, sidebar, toggles |

## Free Messaging (own phone)
| Feature | Status | Notes |
|---|---|---|
| WhatsApp alerts (CallMeBot) | Integration structure | Free; own number only, text, one-way; key from CallMeBot bot, paste in Settings |
| Telegram bot (two-way) | Integration structure | Free; @BotFather token + chat_id in Settings; commands answered on Telegram, ElevenLabs voice notes; only configured chat_id |
| Phone notifications (ntfy) | Integration structure | Free; ntfy app + hard-to-guess topic in Settings |
| Reminder/alert fan-out | Implemented | Calendar reminders go to PC + every enabled phone channel |
| Unofficial WhatsApp automation | Not included by design | No Baileys/whatsapp-web.js — ban risk to Faizan's number |

## PC Operations
| Feature | Status | Notes |
|---|---|---|
| Open/close approved apps | Implemented | Allowlist + confirmation |
| Open folders/files, find files | Implemented | |
| Create folder, read file | Implemented | |
| Delete/organize files | Implemented | Confirmation required |
| System monitoring | Implemented | psutil or ctypes/tasklist fallback |
| Screenshot | Implemented + optional | Pillow |
| OCR / screen understanding | Implemented + optional | pytesseract + Tesseract |
| Mouse/keyboard automation | Implemented + optional | pyautogui + confirmation |
| Safe terminal commands | Implemented | Read-only allowlist, no pipes |
| Background service control | Not included | No system service is installed |

## Agents
| Agent | Status | Notes |
|---|---|---|
| Research | Implemented | Web search + report |
| Market Analyst | Implemented | Indicators, risk notes, paper trading |
| Product Hunter | Implemented | Trends, competitors, estimates |
| Marketing | Implemented | Strategy, copy, calendar |
| Media | Implemented + optional | FFmpeg/Pillow |
| Meeting | Implemented | Agendas, notes, summaries |
| Coding | Implemented | Self-inspection, patch proposals |

## Intelligence & Business
| Feature | Status | Notes |
|---|---|---|
| Web search / source collection | Implemented | DuckDuckGo HTML fallback; no fabricated sources |
| Deep research reports | Implemented | Multi-step task; offline extractive mode |
| Market data & indicators | Implemented + optional | yfinance; otherwise clearly labelled synthetic |
| Backtesting | Implemented | SMA crossover on available series |
| Paper trading + journal | Implemented | No broker, no real money |
| News sentiment | Implemented | Crude keyword heuristic, labelled as such |
| Product opportunity reports | Implemented | Estimates explicitly separated from sources |
| Marketing campaigns | Implemented | LLM or offline worksheet |
| Media editing | Implemented + optional | trim, audio, merge, subtitles, colour, thumbnail, resize, enhance, basic bg removal |
| Object removal / inpainting | Not included | Reported as unavailable; needs a model |
| Calendar / reminders / ICS export | Implemented | Local SQLite calendar |
| Google Calendar | Integration structure | Needs OAuth credentials |
| SMS / calls | Integration structure | Needs a provider; approval gate; never auto-sends |

## Memory
| Feature | Status | Notes |
|---|---|---|
| Persistent SQLite memory | Implemented | |
| Preferences, notes, projects, tasks | Implemented | Categories |
| Inspect/edit/delete | Implemented | Core → Memory + commands |

## Security
| Feature | Status | Notes |
|---|---|---|
| Permission management | Implemented | |
| App allowlist | Implemented | |
| Confirmation dialogs | Implemented | Destructive/sensitive |
| Activity logs | Implemented | SQLite + Core log |
| Emergency stop | Implemented | Requires reset |
| API key protection | Implemented | Keys only in user's config.json; masked (••••1234) in all status/UI; never logged |
| Safe file handling | Implemented | Blocked paths, allowed roots |
| Backup & recovery | Implemented | Backup button copies DB + config |
| Restricted terminal | Implemented | |
| Mic/screenshot privacy controls | Implemented | |
| Covert surveillance / credential theft | Not included by design | |

## Self-Improvement
| Feature | Status | Notes |
|---|---|---|
| Inspect own source | Implemented | |
| Identify bugs / markers | Implemented | |
| Propose patches (diff) | Implemented | Stored as suggestions |
| Run tests in controlled env | Implemented | Compile-all + unit tests |
| Show changes, require approval | Implemented | Dialog + backup + auto-revert on failure |
| Silent self-overwrite | Not included by design | |

## Interfaces & integrations summary
- Fully working now: dashboards, commands, files, memory, agents, research, market math, paper trades, calendar, media (with tools), security and self-improvement.
- Needs free installs: LLM (Ollama), voice (Vosk), OCR (Tesseract), media (FFmpeg), automation (pyautogui), market data (yfinance).
- Needs your credentials/accounts: API brain keys (OpenRouter/Gemini/Groq free tiers; ChatGPT/Claude/Grok/DeepSeek/Perplexity paid), ElevenLabs voice key, Google Calendar, SMS/calling providers.
- Deliberately excluded: real-money trading, covert surveillance, permission bypass.
