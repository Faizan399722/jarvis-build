"""Minimal Ollama HTTP client using only the standard library.

Availability/model-list results are cached for a few seconds: status
panels poll often, and re-asking Ollama on every poll used to add several
HTTP round-trips to every status refresh and every reply.
"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Callable

from ..config import Config


class OllamaClient:
    def __init__(self, config: Config):
        self.config = config
        self._cache_lock = threading.Lock()
        self._models_cache: list[str] | None = None
        self._models_at = 0.0

    @property
    def base(self) -> str:
        return str(self.config.get("ai", "ollama_url", "http://127.0.0.1:11434")).rstrip("/")

    @property
    def timeout(self) -> int:
        return int(self.config.get("ai", "timeout_seconds", 60))

    @property
    def _cache_ttl(self) -> float:
        try:
            return max(0.0, float(self.config.get("ai", "ollama_cache_seconds", 15)))
        except Exception:  # noqa: BLE001
            return 15.0

    def _post(self, path: str, payload: dict[str, Any], timeout: int | None = None) -> dict[str, Any]:
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self.base + path,
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout or self.timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))

    def _get(self, path: str, timeout: int = 5) -> Any:
        with urllib.request.urlopen(self.base + path, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))

    # ---------- cached discovery ----------
    def list_models(self, refresh: bool = False) -> list[str]:
        now = time.monotonic()
        with self._cache_lock:
            if (not refresh and self._models_cache is not None
                    and now - self._models_at < self._cache_ttl):
                return list(self._models_cache)
        try:
            data = self._get("/api/tags", timeout=3)
            models = [m.get("name", "") for m in data.get("models", []) if m.get("name")]
        except Exception:  # noqa: BLE001
            models = []
        with self._cache_lock:
            self._models_cache = list(models)
            self._models_at = time.monotonic()
        return models

    def invalidate_cache(self) -> None:
        with self._cache_lock:
            self._models_cache = None
            self._models_at = 0.0

    def available(self) -> bool:
        return bool(self.list_models())

    def has_model(self, model: str) -> bool:
        return model in self.list_models()

    def resolve_model(self, preferred: str | None = None) -> str | None:
        """Return preferred model if present, else fallback, else first local model."""
        models = self.list_models()
        if not models:
            return None
        pref = preferred or str(self.config.get("ai", "model", "qwen2.5:3b"))
        if pref in models:
            return pref
        fb = str(self.config.get("ai", "fallback_model", "qwen2.5:0.5b"))
        if fb in models:
            return fb
        base = pref.split(":")[0]
        for m in models:
            if m.split(":")[0] == base:
                return m
        return models[0]

    # ---------- generation ----------
    def _options(self) -> dict[str, Any]:
        return {
            "temperature": float(self.config.get("ai", "temperature", 0.3)),
            "num_predict": int(self.config.get("ai", "max_tokens", 512)),
        }

    def chat(self, messages: list[dict[str, str]], model: str | None = None) -> str:
        chosen = model or self.resolve_model()
        if not chosen:
            raise RuntimeError("No local Ollama model available")
        payload = {"model": chosen, "messages": messages, "stream": False,
                   "options": self._options()}
        try:
            result = self._post("/api/chat", payload)
        except Exception:
            self.invalidate_cache()
            raise
        return str(result.get("message", {}).get("content", "")).strip()

    def chat_stream(self, messages: list[dict[str, str]],
                    on_token: Callable[[str], None],
                    model: str | None = None) -> str:
        """Stream an Ollama chat reply token by token; returns full text."""
        chosen = model or self.resolve_model()
        if not chosen:
            raise RuntimeError("No local Ollama model available")
        payload = {"model": chosen, "messages": messages, "stream": True,
                   "options": self._options()}
        req = urllib.request.Request(
            self.base + "/api/chat",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        parts: list[str] = []
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                for raw in resp:
                    line = raw.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue
                    try:
                        data = json.loads(line)
                    except Exception:  # noqa: BLE001
                        continue
                    token = str((data.get("message") or {}).get("content") or "")
                    if token:
                        parts.append(token)
                        try:
                            on_token(token)
                        except Exception:  # noqa: BLE001
                            pass
                    if data.get("done"):
                        break
        except Exception:
            self.invalidate_cache()
            raise
        return "".join(parts).strip()

    def generate(self, prompt: str, model: str | None = None, system: str = "") -> str:
        chosen = model or self.resolve_model()
        if not chosen:
            raise RuntimeError("No local Ollama model available")
        payload = {"model": chosen, "prompt": prompt, "system": system,
                   "stream": False, "options": self._options()}
        try:
            result = self._post("/api/generate", payload)
        except Exception:
            self.invalidate_cache()
            raise
        return str(result.get("response", "")).strip()
