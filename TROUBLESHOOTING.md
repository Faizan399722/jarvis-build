# J.A.R.V.I.S. Troubleshooting Guide

Run diagnostics first:

```bat
py main.py --check
```

It prints dependency status, Ollama models and the Vosk diagnosis.

---

## Python / startup

**"Python was not found" or `py` opens the Microsoft Store**
Install Python from <https://www.python.org/downloads> and tick *Add python.exe to PATH*. Or disable the Store aliases in Settings → Apps → App execution aliases.

**"Tkinter is required"**
Reinstall Python with the *tcl/tk and IDLE* component selected.

**App exits immediately when launched from a .bat**
Run `start_jarvis.bat` from a terminal so the traceback stays visible (the script pauses on error).

---

## AI

**AI says "offline" / answers feel canned**
- Start Ollama (`ollama serve` or the tray app).
- Check <http://127.0.0.1:11434> is reachable.
- Pull a model: `ollama pull qwen2.5:3b` (or `qwen2.5:0.5b` on 8 GB RAM).
- Confirm the model name in Core → AI Brain matches `ollama list`.

**Responses are very slow**
Use the 0.5B fallback, close other apps, and keep `max_tokens` low in `config.json` (`ai.max_tokens`).

**"No local Ollama model available"**
`ollama pull qwen2.5:3b` was not run, or Ollama is on a different port (set `ai.ollama_url`).

---

## Voice

**MIC OFF / nothing happens**
`pip install -r requirements-voice.txt`, then download a Vosk model and set `voice.vosk_model_path` correctly (default `models/vosk-model-small-en-us-0.15`).

**Vosk model not found**
Download from <https://alphacephei.com/vosk/models>, unzip, and keep the nested folder name.

**No microphone detected**
Check Windows Settings → Privacy → Microphone, and `sounddevice` installation.

**Wake word never triggers**
Say "Jarvis" clearly; the small English Vosk model is limited. You can disable the wake word by setting `voice.continuous_listening` to true (privacy indicator stays visible).

**No speech output**
Install `pyttsx3`, or enable Windows SAPI voices: Settings → Time & language → Speech. Focus Mode also mutes speech intentionally.

---

## Automation / OCR

**"Mouse control unavailable"**
`pip install pyautogui`. On multi-monitor setups, move the target window to the primary display. PyAutoGUI's failsafe corner aborts automation.

**"OCR unavailable"**
Install `pytesseract` **and** the Tesseract binary, then add Tesseract to PATH (`winget install UB-Mannheim.TesseractOCR`).

**"Screenshot unavailable"**
`pip install pillow`.

---

## Files / permissions

**"Blocked: Path is inside protected directory"**
This is intentional. Add a narrower root under `security.allowed_roots` or choose another folder.

**An app refuses to open**
It must be allowlisted. Approve the prompt, or add it in Core → Config & Security.

**A confirmation never appears**
The dialog is in the main UI window; if the UI was closed, actions are denied after a timeout for safety. Do not run GUI actions from a headless session.

**"Emergency stop is active"**
Click RESET STOP in the header (or Core → Config & Security → Emergency Reset).

---

## Media

**"FFmpeg is not installed"**
`winget install Gyan.FFmpeg`, then reopen the terminal so PATH refreshes.

**FFmpeg fails on a codec**
Try re-encoding instead of stream copy, or convert the input first (`ffmpeg -i in.mkv out.mp4`).

---

## Market

**Prices look fake / too smooth**
That is the clearly-labelled synthetic fallback: install `yfinance` for real historical data. Even then, data may be delayed. JARVIS never places real trades.

**yfinance install fails**
It may not support your Python version. The app still runs; install a supported Python (3.10–3.13) if you need it.

---

## Search / research

**"Web search unavailable"**
No internet, corporate proxy, or DuckDuckGo rate-limiting. Wait and retry, or `pip install -r requirements-search.txt`. JARVIS will never invent sources.

---

## Database / data

**`database is locked`**
Close extra JARVIS windows; only one process should write to `data/jarvis.db`.

**Resetting everything**
Stop JARVIS, back up/rename `data/jarvis.db` and `config.json`, then relaunch. Fresh files are created automatically.

**Backups**
Core → Config & Security → Backup Data copies the database and config to `backups/jarvis_backup_<timestamp>/`.

---

## Tests

```bat
run_tests.bat
```

If a test fails, copy the traceback. Most failures come from a missing optional dependency being exercised in a new test rather than a product bug.

---

## Still stuck?

Collect:
1. `py main.py --check` output
2. The full traceback
3. Steps to reproduce

Then file an issue or ask JARVIS's own Coding Agent to inspect the file: *"ask coding agent review jarvis/<module>.py"*.
