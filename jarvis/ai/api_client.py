"""OpenAI-compatible cloud API client (standard library only).

Lets JARVIS attach API models (OpenRouter, Gemini, Groq, or any custom
OpenAI-compatible endpoint) as its brain, with streaming replies and
automatic fallback to the next configured provider.

Keys come from ``ai.api`` in the user's own ``config.json`` on their PC.
They are never hard-coded, logged, or returned in status output (only a
masked ``••••1234`` hint is ever shown).
"""
from __future__ import annotations

import http.client
import json
import ssl
import threading
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, Callable

from ..config import Config

# Known providers: default base URL + a sensible free model name.
# (Model names only — keys are always supplied by the user in config.json.)
PROVIDERS: dict[str, dict[str, str]] = {
    "openrouter": {
        "label": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "model": "nvidia/nemotron-3-ultra-550b-a55b:free",
    },
    "gemini": {
        "label": "Gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "model": "gemma-4-31b-it",
    },
    "groq": {
        "label": "Groq",
        "base_url": "https://api.groq.com/openai/v1",
        "model": "openai/gpt-oss-120b",
    },
    "custom": {"label": "Custom API", "base_url": "", "model": ""},
}


def mask_key(key: str) -> str:
    """Masked hint for display, e.g. '••••1234'. Never returns the key."""
    key = (key or "").strip()
    if not key:
        return ""
    if len(key) <= 4:
        return "••••"
    return "••••" + key[-4:]


class ApiError(RuntimeError):
    """API failure with a key-free, user-readable message."""


@dataclass
class ApiTarget:
    provider: str
    base_url: str
    model: str
    api_key: str = field(repr=False)
    timeout_seconds: float = 60.0
    first_token_timeout_seconds: float = 25.0

    @property
    def label(self) -> str:
        return PROVIDERS.get(self.provider, {}).get("label", self.provider.title())

    def public(self) -> dict[str, Any]:
        """Status-safe view: no key, only a masked hint."""
        return {
            "provider": self.provider,
            "label": self.label,
            "model": self.model,
            "base_url": self.base_url,
            "key_hint": mask_key(self.api_key),
        }


@dataclass
class ChatResult:
    text: str
    provider: str
    model: str
    latency_ms: int = 0
    first_token_ms: int | None = None


def _target_from(raw: Any, defaults: dict[str, Any]) -> ApiTarget | None:
    if not isinstance(raw, dict):
        return None
    provider = str(raw.get("provider") or defaults.get("provider") or "custom").strip().lower()
    known = PROVIDERS.get(provider, {})
    base_url = str(raw.get("base_url") or known.get("base_url") or "").strip()
    model = str(raw.get("model") or known.get("model") or "").strip()
    api_key = str(raw.get("api_key") or "").strip()
    if not (base_url and model and api_key):
        return None
    return ApiTarget(
        provider=provider,
        base_url=base_url,
        model=model,
        api_key=api_key,
        timeout_seconds=float(raw.get("timeout_seconds") or defaults.get("timeout_seconds") or 60),
        first_token_timeout_seconds=float(
            raw.get("first_token_timeout_seconds")
            or defaults.get("first_token_timeout_seconds") or 25),
    )


def api_config(config: Config) -> dict[str, Any]:
    raw = config.get("ai", "api", {})
    return raw if isinstance(raw, dict) else {}


def targets_from_config(config: Config) -> list[ApiTarget]:
    """Configured API targets in routing order (primary, then fallbacks).

    Only entries with a key, base URL and model count — an empty key means
    that provider is simply not attached.
    """
    cfg = api_config(config)
    if cfg.get("enabled", True) is False:
        return []
    targets: list[ApiTarget] = []
    primary = _target_from(cfg, cfg)
    if primary:
        targets.append(primary)
    for raw in cfg.get("fallbacks") or []:
        target = _target_from(raw, cfg)
        if target and all(
            (t.provider, t.model, t.base_url) != (target.provider, target.model, target.base_url)
            for t in targets
        ):
            targets.append(target)
    return targets


def provider_status(config: Config) -> dict[str, dict[str, Any]]:
    """Per-provider linked state for the HUD (masked keys only)."""
    targets = targets_from_config(config)
    status: dict[str, dict[str, Any]] = {}
    for name, known in PROVIDERS.items():
        match = next((t for t in targets if t.provider == name), None)
        status[name] = {
            "label": known["label"],
            "linked": match is not None,
            "model": match.model if match else "",
            "key_hint": mask_key(match.api_key) if match else "",
            "primary": bool(targets and match is targets[0]),
        }
    for target in targets:  # custom-named providers from fallbacks
        if target.provider not in status:
            status[target.provider] = {
                "label": target.label, "linked": True, "model": target.model,
                "key_hint": mask_key(target.api_key),
                "primary": target is targets[0],
            }
    return status


class ApiClient:
    """Chat-completions client with keep-alive reuse and SSE streaming."""

    def __init__(self, config: Config):
        self.config = config
        self._pool: dict[tuple[str, str, int], http.client.HTTPConnection] = {}
        self._pool_lock = threading.Lock()

    # ---------- configuration ----------
    def targets(self) -> list[ApiTarget]:
        return targets_from_config(self.config)

    def configured(self) -> bool:
        return bool(self.targets())

    def primary(self) -> ApiTarget | None:
        targets = self.targets()
        return targets[0] if targets else None

    # ---------- connection pool (keep-alive) ----------
    def _connection(self, target: ApiTarget, timeout: float):
        parts = urllib.parse.urlsplit(target.base_url)
        scheme = parts.scheme or "https"
        host = parts.hostname or ""
        port = parts.port or (443 if scheme == "https" else 80)
        key = (scheme, host, port)
        with self._pool_lock:
            conn = self._pool.pop(key, None)
        reused = conn is not None
        if conn is None:
            if scheme == "https":
                conn = http.client.HTTPSConnection(
                    host, port, timeout=timeout, context=ssl.create_default_context())
            else:
                conn = http.client.HTTPConnection(host, port, timeout=timeout)
        else:
            conn.timeout = timeout
            if conn.sock is not None:
                conn.sock.settimeout(timeout)
        path = (parts.path or "").rstrip("/")
        if not path.endswith("/chat/completions"):
            path += "/chat/completions"
        if parts.query:
            path += "?" + parts.query
        return key, conn, path, reused

    def _release(self, key, conn, reusable: bool) -> None:
        if not reusable:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
            return
        with self._pool_lock:
            old = self._pool.get(key)
            self._pool[key] = conn
        if old is not None and old is not conn:
            try:
                old.close()
            except Exception:  # noqa: BLE001
                pass

    # ---------- one request ----------
    def _request(self, target: ApiTarget, messages: list[dict[str, str]],
                 on_token: Callable[[str], None] | None,
                 max_tokens: int, temperature: float) -> ChatResult:
        stream = on_token is not None
        payload = {
            "model": target.model,
            "messages": messages,
            "stream": stream,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        body = json.dumps(payload).encode("utf-8")
        headers = {
            "Authorization": f"Bearer {target.api_key}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream" if stream else "application/json",
            "Connection": "keep-alive",
            "User-Agent": "JARVIS/1.0",
        }
        if target.provider == "openrouter":
            headers["X-Title"] = "JARVIS"
        first_timeout = max(1.0, target.first_token_timeout_seconds)
        started = time.monotonic()
        deadline = started + max(first_timeout, target.timeout_seconds)

        for attempt in (0, 1):  # second attempt only for a stale pooled socket
            key, conn, path, reused = self._connection(target, first_timeout)
            try:
                conn.request("POST", path, body=body, headers=headers)
                resp = conn.getresponse()
            except (http.client.RemoteDisconnected, BrokenPipeError,
                    ConnectionResetError) as exc:
                self._release(key, conn, reusable=False)
                if reused and attempt == 0:
                    continue
                raise ApiError(f"{target.label}: connection failed ({exc})") from exc
            except Exception as exc:  # noqa: BLE001 - timeouts, DNS, TLS...
                self._release(key, conn, reusable=False)
                raise ApiError(f"{target.label}: {self._clean(str(exc), target)}") from exc

            reusable = not resp.will_close
            try:
                if resp.status >= 400:
                    detail = self._error_detail(resp, target)
                    raise ApiError(f"{target.label} HTTP {resp.status}: {detail}")
                if stream:
                    text, first_ms = self._read_stream(
                        resp, conn, on_token, started, deadline, target)
                else:
                    text = self._read_json(resp, conn, deadline, target)
                    first_ms = None
            except ApiError:
                self._release(key, conn, reusable=False)
                raise
            except Exception as exc:  # noqa: BLE001
                self._release(key, conn, reusable=False)
                raise ApiError(f"{target.label}: {self._clean(str(exc), target)}") from exc
            self._release(key, conn, reusable=reusable)
            return ChatResult(
                text=text.strip(), provider=target.provider, model=target.model,
                latency_ms=int((time.monotonic() - started) * 1000),
                first_token_ms=first_ms,
            )
        raise ApiError(f"{target.label}: connection failed")  # pragma: no cover

    @staticmethod
    def _clean(text: str, target: ApiTarget) -> str:
        if target.api_key:
            text = text.replace(target.api_key, mask_key(target.api_key))
        return text[:300]

    def _error_detail(self, resp, target: ApiTarget) -> str:
        try:
            raw = resp.read(8192).decode("utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            return "request rejected"
        try:
            data = json.loads(raw)
            err = data.get("error") or {}
            message = err.get("message") if isinstance(err, dict) else str(err)
            if message:
                return self._clean(str(message), target)
        except Exception:  # noqa: BLE001
            pass
        return self._clean(raw.strip() or "request rejected", target)

    def _read_json(self, resp, conn, deadline: float, target: ApiTarget) -> str:
        chunks: list[bytes] = []
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ApiError(f"{target.label}: timed out after "
                               f"{target.timeout_seconds:.0f}s")
            if conn.sock is not None:
                conn.sock.settimeout(max(0.1, remaining))
            chunk = resp.read(65536)
            if not chunk:
                break
            chunks.append(chunk)
        try:
            data = json.loads(b"".join(chunks).decode("utf-8", errors="replace"))
        except Exception as exc:  # noqa: BLE001
            raise ApiError(f"{target.label}: unreadable response") from exc
        choices = data.get("choices") or []
        if not choices:
            raise ApiError(f"{target.label}: empty response")
        message = choices[0].get("message") or {}
        return str(message.get("content") or "")

    def _read_stream(self, resp, conn, on_token, started: float,
                     deadline: float, target: ApiTarget) -> tuple[str, int | None]:
        parts: list[str] = []
        first_ms: int | None = None
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ApiError(f"{target.label}: timed out after "
                               f"{target.timeout_seconds:.0f}s")
            if conn.sock is not None:
                # Before the first token the first-token timeout (already set
                # on the socket) governs; afterwards allow up to the deadline.
                if first_ms is not None:
                    conn.sock.settimeout(max(0.1, remaining))
            line = resp.readline(1 << 20)
            if not line:
                break
            text = line.decode("utf-8", errors="replace").strip()
            if not text or text.startswith(":"):
                continue
            if text.startswith("data:"):
                text = text[5:].strip()
            if text == "[DONE]":
                break
            try:
                data = json.loads(text)
            except Exception:  # noqa: BLE001 - keep-alive / partial lines
                continue
            if isinstance(data.get("error"), dict):
                raise ApiError(f"{target.label}: "
                               f"{self._clean(str(data['error'].get('message', 'stream error')), target)}")
            choices = data.get("choices") or []
            if not choices:
                continue
            delta = choices[0].get("delta") or choices[0].get("message") or {}
            token = str(delta.get("content") or "")
            if token:
                if first_ms is None:
                    first_ms = int((time.monotonic() - started) * 1000)
                parts.append(token)
                try:
                    on_token(token)
                except Exception:  # noqa: BLE001 - UI callback must not kill stream
                    pass
        return "".join(parts), first_ms

    # ---------- public API ----------
    def chat(self, messages: list[dict[str, str]],
             on_token: Callable[[str], None] | None = None,
             max_tokens: int | None = None,
             temperature: float | None = None) -> ChatResult:
        """Try each configured target in order until one answers.

        Streaming falls back only if nothing was emitted yet — once tokens
        reached the UI, a mid-stream failure is reported, not replayed.
        """
        targets = self.targets()
        if not targets:
            raise ApiError("No API model configured (add a key in Settings or config.json)")
        max_tokens = int(max_tokens or self.config.get("ai", "max_tokens", 512))
        temperature = float(
            self.config.get("ai", "temperature", 0.3) if temperature is None else temperature)
        emitted = {"any": False}

        def tracking(token: str) -> None:
            emitted["any"] = True
            if on_token:
                on_token(token)

        errors: list[str] = []
        for target in targets:
            try:
                result = self._request(
                    target, messages, tracking if on_token else None,
                    max_tokens, temperature)
                if result.text:
                    return result
                errors.append(f"{target.label}: empty reply")
            except ApiError as exc:
                errors.append(str(exc))
                if emitted["any"]:
                    raise
        raise ApiError("; ".join(errors))

    def generate(self, prompt: str, system: str = "") -> str:
        messages = ([{"role": "system", "content": system}] if system else []) + [
            {"role": "user", "content": prompt}]
        return self.chat(messages).text

    def test_connection(self, target: ApiTarget | None = None) -> dict[str, Any]:
        """Minimal real request to prove key/model work. Never echoes the key."""
        target = target or self.primary()
        if target is None:
            return {"ok": False, "provider": "", "model": "",
                    "error": "No API key configured yet."}
        started = time.monotonic()
        try:
            result = self._request(
                target, [{"role": "user", "content": "Reply with: OK"}],
                None, max_tokens=8, temperature=0.0)
            return {"ok": True, "provider": target.provider, "label": target.label,
                    "model": target.model,
                    "latency_ms": int((time.monotonic() - started) * 1000),
                    "reply": result.text[:60]}
        except ApiError as exc:
            return {"ok": False, "provider": target.provider, "label": target.label,
                    "model": target.model,
                    "latency_ms": int((time.monotonic() - started) * 1000),
                    "error": str(exc)}
