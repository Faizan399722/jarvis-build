"""Configuration management for JARVIS."""
from __future__ import annotations

import copy
import json
import threading
from pathlib import Path

from .paths import app_root

# Next to JARVIS.exe when frozen (keys must survive restarts);
# project root when running from source.
ROOT = app_root()
CONFIG_PATH = ROOT / "config.json"

DEFAULT_CONFIG = {
    "general": {
        "assistant_name": "J.A.R.V.I.S.",
        "mode": "assistant",
        "start_minimized": False,
        "theme": "arc_reactor",
    },
    "ai": {
        "ollama_url": "http://127.0.0.1:11434",
        "model": "qwen2.5:3b",
        "fallback_model": "qwen2.5:0.5b",
        "timeout_seconds": 60,
        "temperature": 0.3,
        "max_tokens": 512,
        "use_local_rules_when_offline": True,
        "context_messages": 8,
        # Cloud API brain (OpenAI-compatible). Paste your OWN key into
        # config.json on your PC only — never share it, never commit it.
        # FREE keys: openrouter.ai/keys · aistudio.google.com/apikey ·
        # console.groq.com/keys. PAID presets also exist (OpenAI/ChatGPT,
        # Claude, Grok, DeepSeek, Perplexity) — attach any of them in
        # Settings (⚙). Copilot/Meta AI have no public API.
        # Empty api_key = that provider is not attached.
        "api": {
            "enabled": True,
            "provider": "openrouter",
            "base_url": "https://openrouter.ai/api/v1",
            "model": "nvidia/nemotron-3-ultra-550b-a55b:free",
            "api_key": "",
            "timeout_seconds": 60,
            "first_token_timeout_seconds": 25,
            "fallbacks": [
                {
                    "provider": "gemini",
                    "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
                    "model": "gemma-4-31b-it",
                    "api_key": "",
                },
                {
                    "provider": "groq",
                    "base_url": "https://api.groq.com/openai/v1",
                    "model": "openai/gpt-oss-120b",
                    "api_key": "",
                },
                {   # PAID — key: platform.openai.com/api-keys
                    "provider": "openai",
                    "base_url": "https://api.openai.com/v1",
                    "model": "gpt-4o-mini",
                    "api_key": "",
                },
                {   # PAID — key: console.anthropic.com
                    "provider": "anthropic",
                    "base_url": "https://api.anthropic.com/v1/",
                    "model": "claude-haiku-4-5",
                    "api_key": "",
                },
                {   # PAID — key: console.x.ai
                    "provider": "xai",
                    "base_url": "https://api.x.ai/v1",
                    "model": "grok-4.3",
                    "api_key": "",
                },
                {   # PAID, cheap — key: platform.deepseek.com
                    "provider": "deepseek",
                    "base_url": "https://api.deepseek.com/v1",
                    "model": "deepseek-chat",
                    "api_key": "",
                },
                {   # PAID, search-grounded — key: perplexity.ai/settings/api
                    "provider": "perplexity",
                    "base_url": "https://api.perplexity.ai",
                    "model": "sonar",
                    "api_key": "",
                },
            ],
        },
    },
    "voice": {
        "enabled": True,
        "wake_word": "jarvis",
        "continuous_listening": False,
        "stt_engine": "vosk",
        "vosk_model_path": "models/vosk-model-small-en-us-0.15",
        "speech_rate": 170,
        "speech_volume": 0.9,
        "speak_responses": True,
        "mic_device": None,
        # ElevenLabs voice (optional). Key from elevenlabs.io, paste into
        # config.json on your PC only. Empty api_key = local voice only.
        # Free tier has a limited character allowance per month.
        "elevenlabs": {
            "enabled": True,
            "api_key": "",
            "voice_id": "ZoiZ8fuDWInAcwPXaVeq",
            "model_id": "eleven_flash_v2_5",
            "stability": 0.5,
            "similarity_boost": 0.75,
            "timeout_seconds": 30,
        },
    },
    # Free messaging to Faizan's own phone (all optional, off until filled):
    # WhatsApp via CallMeBot (own number, text only), Telegram bot
    # (two-way, token from @BotFather), ntfy phone notifications.
    # Secrets stay in config.json on this PC only.
    "messaging": {
        "whatsapp": {"enabled": True, "phone": "", "api_key": ""},
        "telegram": {"enabled": True, "bot_token": "", "chat_id": ""},
        "ntfy": {"enabled": True, "topic": "", "server": "https://ntfy.sh"},
    },
    "security": {
        "require_confirmation_destructive": True,
        "require_confirmation_software": True,
        "require_confirmation_settings": True,
        "allowlist_apps": [
            "notepad.exe", "calc.exe", "explorer.exe", "code.exe",
            "chrome.exe", "msedge.exe", "firefox.exe", "mspaint.exe",
            "cmd.exe", "powershell.exe",
        ],
        "blocked_paths": ["C:\\Windows\\System32", "C:\\Program Files"],
        "allowed_roots": [],
        "screenshot_privacy_confirm": True,
        "log_everything": True,
    },
    "agent": {
        "max_steps": 8,
        "auto_select_agent": True,
        "step_timeout_seconds": 90,
    },
    "memory": {
        "db_path": "data/jarvis.db",
        "auto_remember_preferences": True,
    },
    "markets": {
        "paper_trading": True,
        "data_note": "Market data may be delayed or historical. Never real trades.",
    },
}


class Config:
    def __init__(self, path: Path = CONFIG_PATH):
        self.path = path
        self._lock = threading.RLock()
        self.data = copy.deepcopy(DEFAULT_CONFIG)
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            return
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
            self._merge(self.data, loaded)
        except Exception as exc:  # noqa: BLE001
            print(f"[config] Could not read {self.path}: {exc}. Using defaults.")

    def _merge(self, base: dict, incoming: dict) -> None:
        for key, value in incoming.items():
            if isinstance(value, dict) and isinstance(base.get(key), dict):
                self._merge(base[key], value)
            else:
                base[key] = value

    def save(self) -> bool:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self._lock:
                self.path.write_text(
                    json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8"
                )
            return True
        except Exception as exc:  # noqa: BLE001
            print(f"[config] Save failed: {exc}")
            return False

    def get(self, section: str, key: str, default=None):
        with self._lock:
            return self.data.get(section, {}).get(key, default)

    def set(self, section: str, key: str, value) -> None:
        with self._lock:
            self.data.setdefault(section, {})[key] = value

    def section(self, section: str) -> dict:
        with self._lock:
            return copy.deepcopy(self.data.get(section, {}))

    def all(self) -> dict:
        with self._lock:
            return copy.deepcopy(self.data)
