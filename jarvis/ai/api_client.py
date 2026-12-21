"""OpenAI-compatible cloud API client (standard library only).

Lets JARVIS attach API models (OpenRouter, Gemini, Groq, OpenAI/ChatGPT,
Claude, Grok, DeepSeek, Perplexity, or any custom OpenAI-compatible
endpoint) as its brain, with streaming replies and automatic fallback to
the next configured provider.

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

# Provider presets: default base URL + a sensible cheap/default model,
# whether a free tier exists, where to get a key, and a plain note.
# (Model names only — keys are always supplied by the user in config.json.)
# All presets speak OpenAI-style POST <base_url>/chat/completions.
PROVIDERS: dict[str, dict[str, str]] = {
    "openrouter": {
        "label": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "model": "nvidia/nemotron-3-ultra-550b-a55b:free",
        "plan": "FREE",
        "key_site": "openrouter.ai/keys",
        "note": "One key, many models (ChatGPT/Claude/Grok/DeepSeek/Llama…). "
                "Free (:free) models share ~50 requests/day; other models "
                "need paid credit on the account.",
    },
    "gemini": {
        "label": "Gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "model": "gemma-4-31b-it",
        "plan": "FREE",
        "key_site": "aistudio.google.com/apikey",
        "note": "Free tier with per-model daily quota (Gemma models get far "
                "more requests/day than the biggest Flash models).",
    },
    "groq": {
        "label": "Groq",
        "base_url": "https://api.groq.com/openai/v1",
        "model": "openai/gpt-oss-120b",
        "plan": "FREE",
        "key_site": "console.groq.com/keys",
        "note": "Free tier, rate-limited per model per day. Very fast replies; "
                "also hosts Meta Llama models.",
    },
    "openai": {
        "label": "ChatGPT (OpenAI)",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "plan": "PAID",
        "key_site": "platform.openai.com/api-keys",
        "note": "Paid API — a ChatGPT Plus subscription does not include API "
                "credit. gpt-4o-mini is the cheap default; change the model "
                "name for a bigger one.",
    },
    "anthropic": {
        "label": "Claude",
        "base_url": "https://api.anthropic.com/v1/",
        "model": "claude-haiku-4-5",
        "plan": "PAID",
        "key_site": "console.anthropic.com",
        "note": "Paid API via Anthropic's OpenAI-compatibility endpoint. "
                "claude-haiku-4-5 is the cheap/fast default.",
    },
    "xai": {
        "label": "Grok (xAI)",
        "base_url": "https://api.x.ai/v1",
        "model": "grok-4.3",
        "plan": "PAID",
        "key_site": "console.x.ai",
        "note": "Paid API (xAI sometimes grants signup/monthly credits). "
                "Older grok-3-mini / grok-4-fast names were retired and "
                "redirect; grok-4.3 is the current value default.",
    },
    "deepseek": {
        "label": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
        "plan": "PAID · cheap",
        "key_site": "platform.deepseek.com",
        "note": "Paid but very cheap per token. deepseek-chat is the "
                "general default.",
    },
    "perplexity": {
        "label": "Perplexity",
        "base_url": "https://api.perplexity.ai",
        "model": "sonar",
        "plan": "PAID",
        "key_site": "perplexity.ai/settings/api",
        "note": "Paid API. Sonar answers are search-grounded (it looks at "
                "the web before answering), so replies can cite sources.",
    },
    "custom": {
        "label": "Custom API", "base_url": "", "model": "",
        "plan": "", "key_site": "",
        "note": "Any OpenAI-compatible endpoint, set in config.json.",
    },
}

# Presets shown in Settings, in display order (custom stays config-only).
PRESET_ORDER = ("openrouter", "gemini", "groq", "openai", "anthropic",
                "xai", "deepseek", "perplexity")

# Brands with NO public API a user can attach — the HUD must say so plainly
# instead of offering a fake connect button.
NO_PUBLIC_API: dict[str, dict[str, str]] = {
    "copilot": {
        "label": "Copilot",
        "note": "No public API — use OpenRouter instead (one key reaches "
                "ChatGPT/Claude/Grok/DeepSeek models).",
    },
    "meta": {
        "label": "Meta AI",
        "note": "No public API — Meta Llama models are reachable via "
                "OpenRouter (meta-llama/…) or Groq instead.",
    },
}

# OpenRouter model-name prefixes that mean "this brand, via OpenRouter".
OPENROUTER_BRAND_PREFIXES: dict[str, tuple[str, ...]] = {
    "openai": ("openai/",),
    "anthropic": ("anthropic/",),
    "xai": ("x-ai/",),
    "deepseek": ("deepseek/",),
    "gemini": ("google/",),
    "meta": ("meta-llama/",),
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
    """Per-provider linked state for the HUD (masked keys only).

    LINKED means a key is really saved for that provider — or, for brands
    reachable through OpenRouter, the saved OpenRouter target's model name
    belongs to that brand (then ``via`` says "OpenRouter" so the HUD never
    pretends a direct key exists). Copilot/Meta AI have no public API and
    are reported honestly as such.
    """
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
            "plan": known.get("plan", ""),
            "key_site": known.get("key_site", ""),
            "note": known.get("note", ""),
            "via": "",
        }
    for name, info in NO_PUBLIC_API.items():
        status[name] = {
            "label": info["label"], "linked": False, "model": "",
            "key_hint": "", "primary": False, "plan": "NO PUBLIC API",
            "key_site": "", "note": info["note"], "via": "",
            "no_public_api": True,
        }
    # Brand-via-OpenRouter: e.g. OpenRouter key + model anthropic/claude-…
    # means Claude answers through OpenRouter, not a direct Anthropic key.
    for target in targets:
        if target.provider != "openrouter":
            continue
        model = target.model.lower()
        for brand, prefixes in OPENROUTER_BRAND_PREFIXES.items():
            if model.startswith(prefixes) and not status[brand]["linked"]:
                status[brand].update({
                    "linked": True, "model": target.model,
                    "key_hint": mask_key(target.api_key),
                    "primary": target is targets[0], "via": "OpenRouter",
                })
    for target in targets:  # custom-named providers from fallbacks
        if target.provider not in status:
            status[target.provider] = {
                "label": target.label, "linked": True, "model": target.model,
                "key_hint": mask_key(target.api_key),
                "primary": target is targets[0],
                "plan": "", "key_site": "", "note": "", "via": "",
            }
    return status


def target_for_provider(config: Config, provider: str) -> ApiTarget | None:
    """The configured target for one provider (for per-provider tests).

    Reads the saved entry even when it is only a fallback; returns None
    when no key is saved for that provider.
    """
    provider = (provider or "").strip().lower()
    cfg = api_config(config)
    for entry in [cfg] + [f for f in (cfg.get("fallbacks") or [])
                          if isinstance(f, dict)]:
        if str(entry.get("provider") or "").strip().lower() == provider:
            return _target_from(entry, cfg)
    return None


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
