"""Offline speech recognition and wake-word detection using Vosk."""
from __future__ import annotations

import json
import queue
import re
import threading
from pathlib import Path
from typing import Callable

from ..config import Config
from ..state import State

from ..paths import app_root

# Vosk model folder sits next to JARVIS.exe (or in the project root).
ROOT = app_root()


class VoiceListener:
    def __init__(self, config: Config, state: State, on_text: Callable[[str], None]):
        self.config = config
        self.state = state
        self.on_text = on_text
        self._queue: queue.Queue[str] = queue.Queue()
        self._running = False
        self._thread: threading.Thread | None = None
        self._model = None
        self._recognizer = None
        self._stream = None
        self._error = ""

    @property
    def available(self) -> bool:
        try:
            import vosk  # type: ignore
            import sounddevice  # type: ignore
        except ImportError:
            return False
        model_path = ROOT / str(self.config.get("voice", "vosk_model_path", ""))
        return model_path.exists()

    def diagnose(self) -> str:
        try:
            import vosk  # type: ignore
            import sounddevice  # type: ignore
        except ImportError as exc:
            return f"Missing dependency: {exc}. Install: pip install vosk sounddevice"
        model_path = ROOT / str(self.config.get("voice", "vosk_model_path", ""))
        if not model_path.exists():
            return f"Vosk model not found at {model_path}. Download a small English model from https://alphacephei.com/vosk/models"
        return "Ready"

    def start(self) -> bool:
        if self._running:
            return True
        if not self.available:
            self._error = self.diagnose()
            self.state.emit("log", level="warning", message=self._error)
            return False
        try:
            import vosk  # type: ignore
            import sounddevice  # type: ignore
            model_path = ROOT / str(self.config.get("voice", "vosk_model_path", ""))
            self._model = vosk.Model(str(model_path))
            self._recognizer = vosk.KaldiRecognizer(self._model, 16000)
            self._running = True
            self._thread = threading.Thread(target=self._loop, daemon=True, name="jarvis-stt")
            self._thread.start()
            self.state.mic_enabled = True
            self.state.mic_status = "on"
            self.state.emit("voice_status", mic=True)
            return True
        except Exception as exc:  # noqa: BLE001
            self._error = str(exc)
            self.state.emit("log", level="error", message=f"Voice start failed: {exc}")
            return False

    def stop(self) -> None:
        self._running = False
        try:
            if self._stream:
                self._stream.stop()
                self._stream.close()
        except Exception:  # noqa: BLE001
            pass
        self.state.mic_enabled = False
        self.state.listening = False
        self.state.mic_status = "off"
        self.state.emit("voice_status", mic=False)

    def _loop(self) -> None:
        import sounddevice  # type: ignore
        wake = str(self.config.get("voice", "wake_word", "jarvis")).lower()
        continuous = bool(self.config.get("voice", "continuous_listening", False))
        awaiting = not continuous
        try:
            with sounddevice.RawInputStream(
                samplerate=16000, blocksize=8000, dtype="int16", channels=1, callback=self._callback
            ) as stream:
                self._stream = stream
                while self._running and not self.state.cancelled():
                    try:
                        text = self._queue.get(timeout=0.5)
                    except queue.Empty:
                        continue
                    text = text.strip().lower()
                    if not text:
                        continue
                    self.state.emit("voice_text", text=text)
                    if any(word in text for word in ("stop listening", "shut up", "be quiet")):
                        self.stop()
                        self.on_text("__STOP_SPEAKING__")
                        return
                    if awaiting:
                        if wake in text or text.replace(" ", "") == wake:
                            awaiting = False
                            self.state.listening = True
                            self.state.mic_status = "listening"
                            self.state.emit("voice_status", listening=True)
                            self.on_text("__WAKE__")
                        continue
                    self.on_text(text)
                    awaiting = not continuous
                    self.state.listening = continuous
                    self.state.mic_status = "listening" if continuous else "on"
                    self.state.emit("voice_status", listening=continuous)
        except Exception as exc:  # noqa: BLE001
            self._error = str(exc)
            self.state.emit("log", level="error", message=f"Voice loop error: {exc}")
            self._running = False

    def _callback(self, indata, frames, time_info, status):  # noqa: ANN001, ARG002
        if self._recognizer and not self._stop_flag():
            if self._recognizer.AcceptWaveform(bytes(indata)):
                result = json.loads(self._recognizer.Result())
                text = result.get("text", "")
                if text:
                    self._queue.put(text)

    def _stop_flag(self) -> bool:
        return self.state.cancelled()

    def last_error(self) -> str:
        return self._error
