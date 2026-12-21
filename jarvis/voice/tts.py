"""Text-to-speech: ElevenLabs (optional) → pyttsx3 → Windows SAPI.

ElevenLabs is used only when the user pastes their own key into
``voice.elevenlabs.api_key`` in config.json on their PC. The key is sent
only to api.elevenlabs.io, never logged or shown (masked hint only).
Playback on Windows uses the built-in winmm MCI interface via ctypes, so
no extra packages are needed. Speech always runs on a background thread
and ``stop()`` interrupts download and playback.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from typing import Any

from ..ai.api_client import mask_key
from ..config import Config
from ..state import State

ELEVENLABS_BASE = "https://api.elevenlabs.io/v1"
MAX_ELEVENLABS_CHARS = 2000  # keep requests (and free-tier usage) bounded


class TextToSpeech:
    def __init__(self, config: Config, state: State):
        self.config = config
        self.state = state
        self._engine = None
        self._local_backend = ""
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._generation = 0
        self._mci_alias = ""
        self._player: subprocess.Popen | None = None
        self._init_local()

    # ---------- configuration ----------
    def _elevenlabs_cfg(self) -> dict[str, Any]:
        raw = self.config.get("voice", "elevenlabs", {})
        return raw if isinstance(raw, dict) else {}

    def elevenlabs_linked(self) -> bool:
        cfg = self._elevenlabs_cfg()
        return bool(cfg.get("enabled", True) and str(cfg.get("api_key") or "").strip()
                    and str(cfg.get("voice_id") or "").strip())

    def elevenlabs_status(self) -> dict[str, Any]:
        cfg = self._elevenlabs_cfg()
        return {
            "linked": self.elevenlabs_linked(),
            "enabled": bool(cfg.get("enabled", True)),
            "voice_id": str(cfg.get("voice_id") or ""),
            "model_id": str(cfg.get("model_id") or "eleven_flash_v2_5"),
            "key_hint": mask_key(str(cfg.get("api_key") or "")),
        }

    @property
    def backend(self) -> str:
        if self.elevenlabs_linked():
            return "elevenlabs"
        return self._local_backend

    @property
    def available(self) -> bool:
        return self.elevenlabs_linked() or self._engine is not None

    # ---------- local engines (pyttsx3 / SAPI) ----------
    def _init_local(self) -> None:
        try:
            import pyttsx3  # type: ignore
            self._engine = pyttsx3.init()
            self._local_backend = "pyttsx3"
        except Exception:  # noqa: BLE001
            try:
                import comtypes.client  # type: ignore
                self._engine = comtypes.client.CreateObject("SAPI.SpVoice")
                self._local_backend = "sapi"
            except Exception:  # noqa: BLE001
                self._engine = None
                self._local_backend = "unavailable"
        self.apply_settings()

    def apply_settings(self) -> None:
        if not self._engine:
            return
        rate = int(self.config.get("voice", "speech_rate", 170))
        volume = float(self.config.get("voice", "speech_volume", 0.9))
        try:
            if self._local_backend == "pyttsx3":
                self._engine.setProperty("rate", rate)
                self._engine.setProperty("volume", volume)
            else:
                self._engine.Rate = max(-10, min(10, int((rate - 170) / 20)))
                self._engine.Volume = max(0, min(100, int(volume * 100)))
        except Exception:  # noqa: BLE001
            pass

    # ---------- speaking ----------
    def speak(self, text: str, async_: bool = True) -> None:
        if not text or not self.config.get("voice", "speak_responses", True):
            return
        if not self.available:
            self.state.emit(
                "log", level="warning",
                message="TTS unavailable: add an ElevenLabs key in Settings, "
                        "install pyttsx3, or enable Windows SAPI")
            return
        self._stop.clear()
        self._generation += 1
        generation = self._generation
        if async_:
            threading.Thread(target=self._speak_blocking, args=(text, generation),
                             daemon=True, name="jarvis-tts").start()
        else:
            self._speak_blocking(text, generation)

    def _speak_blocking(self, text: str, generation: int) -> None:
        with self._lock:
            if generation != self._generation or self._stop.is_set():
                return
            self.state.speaking = True
            self.state.emit("voice_status", speaking=True)
            try:
                if self.elevenlabs_linked():
                    try:
                        self._elevenlabs_speak(text, generation)
                        return
                    except Exception as exc:  # noqa: BLE001 - fall back to local
                        if generation == self._generation and not self._stop.is_set():
                            self.state.emit(
                                "log", level="warning",
                                message=f"ElevenLabs voice failed ({exc}); "
                                        "using local voice")
                self._local_speak(text)
            except Exception as exc:  # noqa: BLE001
                self.state.emit("log", level="warning", message=f"TTS error: {exc}")
            finally:
                self.state.speaking = False
                self.state.emit("voice_status", speaking=False)

    def _local_speak(self, text: str) -> None:
        if not self._engine:
            raise RuntimeError("no local TTS engine available")
        if self._local_backend == "pyttsx3":
            self._engine.say(text)
            self._engine.runAndWait()
        else:
            self._engine.Speak(text)

    # ---------- ElevenLabs ----------
    def _fetch_elevenlabs_audio(self, text: str, generation: int) -> bytes:
        cfg = self._elevenlabs_cfg()
        voice_id = str(cfg.get("voice_id") or "").strip()
        url = (f"{ELEVENLABS_BASE}/text-to-speech/{voice_id}/stream"
               "?output_format=mp3_44100_128")
        payload = {
            "text": text[:MAX_ELEVENLABS_CHARS],
            "model_id": str(cfg.get("model_id") or "eleven_flash_v2_5"),
            "voice_settings": {
                "stability": float(cfg.get("stability", 0.5)),
                "similarity_boost": float(cfg.get("similarity_boost", 0.75)),
            },
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "xi-api-key": str(cfg.get("api_key") or "").strip(),
                "Content-Type": "application/json",
                "Accept": "audio/mpeg",
            },
            method="POST",
        )
        timeout = float(cfg.get("timeout_seconds", 30))
        chunks: list[bytes] = []
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                while True:
                    if generation != self._generation or self._stop.is_set():
                        raise RuntimeError("speech stopped")
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    chunks.append(chunk)
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read(2048).decode("utf-8", errors="replace")
                parsed = json.loads(detail)
                detail = str((parsed.get("detail") or {}).get("message")
                             or parsed.get("detail") or detail)
            except Exception:  # noqa: BLE001
                pass
            raise RuntimeError(f"HTTP {exc.code} {detail[:160]}".strip()) from exc
        audio = b"".join(chunks)
        if not audio:
            raise RuntimeError("empty audio response")
        return audio

    def synthesize(self, text: str) -> bytes | None:
        """ElevenLabs MP3 bytes for ``text`` (e.g. Telegram voice note).

        Returns None when ElevenLabs is not configured or fails — callers
        fall back to text. Does not play anything on this PC."""
        if not text or not self.elevenlabs_linked():
            return None
        try:
            return self._fetch_elevenlabs_audio(text, self._generation)
        except Exception as exc:  # noqa: BLE001
            self.state.emit("log", level="warning",
                            message=f"ElevenLabs synthesize failed: {exc}")
            return None

    def _elevenlabs_speak(self, text: str, generation: int) -> None:
        audio = self._fetch_elevenlabs_audio(text, generation)
        if generation != self._generation or self._stop.is_set():
            return
        fd, path = tempfile.mkstemp(prefix="jarvis-tts-", suffix=".mp3")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(audio)
            self._play_audio_file(path, generation)
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass

    # ---------- audio playback ----------
    def _play_audio_file(self, path: str, generation: int) -> None:
        if sys.platform.startswith("win"):
            self._play_windows(path, generation)
            return
        player = next((p for p in ("ffplay", "mpg123", "afplay", "mpv")
                       if shutil.which(p)), None)
        if not player:
            raise RuntimeError("no MP3 player found on this system")
        args = [player]
        if player == "ffplay":
            args += ["-nodisp", "-autoexit", "-loglevel", "quiet"]
        args.append(path)
        self._player = subprocess.Popen(
            args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            while self._player.poll() is None:
                if generation != self._generation or self._stop.is_set():
                    self._player.terminate()
                    break
                time.sleep(0.05)
        finally:
            self._player = None

    def _play_windows(self, path: str, generation: int) -> None:
        """Play MP3 via winmm MCI (built into Windows, no packages needed)."""
        import ctypes

        winmm = ctypes.windll.winmm  # type: ignore[attr-defined]
        alias = f"jarvis_tts_{generation}"
        self._mci_alias = alias

        def mci(command: str) -> int:
            return int(winmm.mciSendStringW(command, None, 0, None))

        def mci_status() -> str:
            buf = ctypes.create_unicode_buffer(64)
            winmm.mciSendStringW(f"status {alias} mode", buf, 64, None)
            return buf.value.strip().lower()

        if mci(f'open "{path}" type mpegvideo alias {alias}') != 0:
            raise RuntimeError("Windows could not open the voice audio")
        try:
            if mci(f"play {alias}") != 0:
                raise RuntimeError("Windows could not play the voice audio")
            while True:
                if generation != self._generation or self._stop.is_set():
                    mci(f"stop {alias}")
                    break
                if mci_status() != "playing":
                    break
                time.sleep(0.05)
        finally:
            mci(f"close {alias}")
            if self._mci_alias == alias:
                self._mci_alias = ""

    def test_connection(self) -> dict[str, Any]:
        """Verify key + voice with a metadata request (no characters used).

        Any 2xx status is success (ElevenLabs may answer 201); only
        4xx/5xx are failures, reported with the server's own detail.
        """
        cfg = self._elevenlabs_cfg()
        if not self.elevenlabs_linked():
            return {"ok": False, "error": "No ElevenLabs key configured yet."}
        voice_id = str(cfg.get("voice_id") or "").strip()
        req = urllib.request.Request(
            f"{ELEVENLABS_BASE}/voices/{voice_id}",
            headers={"xi-api-key": str(cfg.get("api_key") or "").strip(),
                     "Accept": "application/json"},
            method="GET",
        )
        started = time.monotonic()
        try:
            with urllib.request.urlopen(
                    req, timeout=float(cfg.get("timeout_seconds", 30))) as resp:
                status = int(getattr(resp, "status", 200) or 200)
                raw = resp.read().decode("utf-8", errors="replace")
            if 200 <= status < 300:
                try:
                    data = json.loads(raw) if raw.strip() else {}
                except Exception:  # noqa: BLE001
                    data = {}
                return {"ok": True, "voice_id": voice_id,
                        "voice_name": str(data.get("name") or "Josh"),
                        "latency_ms": int((time.monotonic() - started) * 1000)}
            return {"ok": False, "voice_id": voice_id,
                    "error": f"ElevenLabs HTTP {status}: {raw[:160]}"}
        except urllib.error.HTTPError as exc:
            if 200 <= exc.code < 300:
                return {"ok": True, "voice_id": voice_id, "voice_name": "Josh",
                        "latency_ms": int((time.monotonic() - started) * 1000)}
            detail = ""
            try:
                body = exc.read().decode("utf-8", errors="replace")
                parsed = json.loads(body)
                det = parsed.get("detail") if isinstance(parsed, dict) else None
                if isinstance(det, dict):
                    detail = str(det.get("message") or det.get("status") or "")
                elif det:
                    detail = str(det)
                detail = detail[:200]
            except Exception:  # noqa: BLE001
                detail = ""
            hints = {
                401: "key ghalat ya expire hai — elevenlabs.io se nayi key banao",
                402: "credits/plan ka masla hai — free credits khatam ho sakte hain",
                403: "ye voice tumharay plan par band ho sakti hai (library voice)",
                404: "voice ID nahi mili — Josh ID dobara check karo",
                422: "request ghalat hai — voice ID check karo",
                429: "limit khatam — credits check karo ya thodi dair baad try karo",
            }
            hint = hints.get(exc.code, "key aur voice ID check karo")
            msg = f"ElevenLabs HTTP {exc.code}: {hint}."
            if detail:
                msg += f" ({detail})"
            return {"ok": False, "voice_id": voice_id, "error": msg}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "voice_id": voice_id, "error": str(exc)[:200]}

    # ---------- stop ----------
    def stop(self) -> None:
        self._generation += 1
        self._stop.set()
        if self._player is not None:
            try:
                self._player.terminate()
            except Exception:  # noqa: BLE001
                pass
        if sys.platform.startswith("win") and self._mci_alias:
            try:
                import ctypes
                ctypes.windll.winmm.mciSendStringW(  # type: ignore[attr-defined]
                    f"stop {self._mci_alias}", None, 0, None)
            except Exception:  # noqa: BLE001
                pass
        try:
            if self._local_backend == "pyttsx3" and self._engine:
                self._engine.stop()
            elif self._engine:
                self._engine.Speak("")
        except Exception:  # noqa: BLE001
            pass
        self.state.speaking = False
        self.state.emit("voice_status", speaking=False)
