"""HTML interface launcher + JS bridge for J.A.R.V.I.S.

The HUD itself lives in ``jarvis-hud.html`` next to this file (single
self-contained file, no external requests).  It is shown inside a pywebview
window; every value the HUD displays comes from the real Python backend
through :class:`JarvisBridge`.  Areas with no backend behind them (mailbox,
CRM, weather) are reported as not-connected by the bridge so the HUD can
show honest empty states instead of invented data.

pywebview is optional: importing this module never requires it.  Only
:func:`run_html_ui` imports it, and raises ImportError if it is missing so
``main.py`` can fall back to the Tkinter interface.
"""
from __future__ import annotations

import copy
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

HUD_PATH = Path(__file__).resolve().parent / "jarvis-hud.html"


def _jsonable(value: Any) -> Any:
    """Convert backend values into plain JSON-safe structures."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return str(value)


class JarvisBridge:
    """Methods exposed to JavaScript as ``window.pywebview.api.*``.

    pywebview runs each JS->Python call on its own thread and hands the
    return value back as a JS Promise, so a slow ``process()`` call never
    freezes the window.  A lock serialises commands so two submissions
    cannot interleave inside the backend.
    """

    def __init__(self, app: Any):
        self.app = app
        self._command_lock = threading.Lock()
        self._stats_cache: dict[str, Any] = {}
        self._stats_at = 0.0
        # Let destructive-action confirmations reach this UI (see State).
        try:
            app.state.ui_attached = True
        except Exception:  # noqa: BLE001 - mock apps in tests may differ
            pass

    # ---------- status / providers ----------
    def _provider_rows(self, status: dict[str, Any]) -> list[dict[str, Any]]:
        """LLM STATUS / chip rows. LINKED only where a key is really saved."""
        api_providers = status.get("api_providers")
        if not isinstance(api_providers, dict):
            try:
                from jarvis.ai.api_client import provider_status
                api_providers = provider_status(self.app.config)
            except Exception:  # noqa: BLE001
                api_providers = {}

        def api_row(name: str, label: str) -> dict[str, Any]:
            info = api_providers.get(name) or {}
            linked = bool(info.get("linked"))
            return {"name": label, "connected": linked,
                    "detail": (info.get("model") or "Linked") if linked else "Not linked",
                    "key_hint": info.get("key_hint", ""),
                    "primary": bool(info.get("primary"))}

        ollama_online = bool(status.get("ollama_online", status.get("online")))
        rows = [
            api_row("openrouter", "OpenRouter"),
            api_row("gemini", "Gemini"),
            api_row("groq", "Groq"),
            {"name": "Ollama (local)", "connected": ollama_online,
             "detail": status.get("ollama_model") or (
                 status.get("model") if ollama_online else "Not running"),
             "key_hint": "", "primary": status.get("brain_kind") == "ollama"},
            {"name": "Offline rules", "detail": "Built-in command engine",
             "connected": True, "key_hint": "",
             "primary": status.get("brain_kind") == "offline"},
            # No integration exists for these in this build — say so plainly.
            {"name": "ChatGPT", "detail": "Not linked", "connected": False},
            {"name": "Claude", "detail": "Not linked", "connected": False},
            {"name": "Copilot", "detail": "Not linked", "connected": False},
            {"name": "Grok", "detail": "Not linked", "connected": False},
            {"name": "DeepSeek", "detail": "Not linked", "connected": False},
            {"name": "Meta AI", "detail": "Not linked", "connected": False},
            {"name": "Perplexity", "detail": "Not linked", "connected": False},
        ]
        custom = api_providers.get("custom") or {}
        if custom.get("linked"):
            rows.insert(3, api_row("custom", "Custom API"))
        return rows

    def get_status(self) -> dict[str, Any]:
        app = self.app
        config = getattr(app, "config", None)

        def cfg(section: str, key: str, default: Any = None) -> Any:
            try:
                return config.get(section, key, default) if config else default
            except Exception:  # noqa: BLE001
                return default

        def backend_status() -> dict[str, Any]:
            try:
                return dict(app.status())
            except Exception as exc:  # noqa: BLE001
                return {"online": False, "model": "", "error": str(exc)}

        # Backend status (may probe Ollama) runs beside the config reads.
        with ThreadPoolExecutor(max_workers=2) as pool:
            future = pool.submit(backend_status)
            local = {
                "assistant_name": cfg("general", "assistant_name", "J.A.R.V.I.S."),
                "configured_model": cfg("ai", "model", ""),
                "fallback_model": cfg("ai", "fallback_model", ""),
                "ollama_url": cfg("ai", "ollama_url", ""),
            }
            status = future.result()

        from jarvis import APP_NAME, __version__

        status.update(local)
        status.update({
            "app_name": APP_NAME,
            "version": __version__,
            "providers": self._provider_rows(status),
            "security": {
                "confirm_destructive": bool(cfg("security", "require_confirmation_destructive", True)),
                "confirm_software": bool(cfg("security", "require_confirmation_software", True)),
                "confirm_settings": bool(cfg("security", "require_confirmation_settings", True)),
                "log_everything": bool(cfg("security", "log_everything", True)),
                "emergency_stop": bool(getattr(app.state, "emergency_stop", False)),
            },
            # No mailbox / CRM / weather backend exists in this project.
            "integrations": {"mailbox": False, "crm": False, "weather": False},
        })
        return _jsonable(status)

    # ---------- commands ----------
    def process_command(self, text: str, preferred_agent: str = "") -> dict[str, Any]:
        text = (text or "").strip()
        if not text:
            return {"ok": False, "reply": "Please provide a command."}

        def on_token(token: str) -> None:
            # Streamed reply tokens ride the existing event queue; the HUD
            # polls get_events and appends them as they arrive.
            try:
                self.app.state.emit("reply_token", token=token)
            except Exception:  # noqa: BLE001
                pass

        with self._command_lock:
            try:
                reply = self.app.process(
                    text, source="html",
                    preferred_agent=preferred_agent or "", on_token=on_token)
                brain = getattr(getattr(self.app, "brain", None), "last_brain", "")
                return {"ok": True, "reply": str(reply), "brain": brain}
            except Exception as exc:  # noqa: BLE001
                return {"ok": False, "reply": f"Command failed: {exc}"}

    # ---------- settings (API brain + ElevenLabs voice) ----------
    def get_settings(self) -> dict[str, Any]:
        """Masked settings for the HUD modal — full keys never leave Python."""
        from jarvis.ai.api_client import PROVIDERS, api_config, mask_key

        config = getattr(self.app, "config", None)
        api = api_config(config) if config is not None else {}
        entries: dict[str, dict[str, Any]] = {}
        primary = str(api.get("provider") or "openrouter").lower()
        all_entries = [api] + [f for f in (api.get("fallbacks") or [])
                               if isinstance(f, dict)]
        for entry in all_entries:
            name = str(entry.get("provider") or "").lower()
            if name in PROVIDERS and name not in entries:
                entries[name] = entry
        providers = []
        for name in ("openrouter", "gemini", "groq"):
            entry = entries.get(name) or {}
            providers.append({
                "provider": name,
                "label": PROVIDERS[name]["label"],
                "base_url": entry.get("base_url") or PROVIDERS[name]["base_url"],
                "model": entry.get("model") or PROVIDERS[name]["model"],
                "key_hint": mask_key(str(entry.get("api_key") or "")),
                "linked": bool(str(entry.get("api_key") or "").strip()),
                "primary": name == primary,
            })
        voice = {}
        try:
            raw_voice = config.get("voice", "elevenlabs", {}) if config else {}
            voice = raw_voice if isinstance(raw_voice, dict) else {}
        except Exception:  # noqa: BLE001
            voice = {}
        return _jsonable({
            "primary_provider": primary if primary in PROVIDERS else "openrouter",
            "api_enabled": api.get("enabled", True) is not False,
            "providers": providers,
            "elevenlabs": {
                "enabled": voice.get("enabled", True) is not False,
                "voice_id": voice.get("voice_id") or "ZoiZ8fuDWInAcwPXaVeq",
                "model_id": voice.get("model_id") or "eleven_flash_v2_5",
                "key_hint": mask_key(str(voice.get("api_key") or "")),
                "linked": bool(str(voice.get("api_key") or "").strip()),
            },
        })

    def save_settings(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Save keys/models from the HUD modal into config.json.

        Key fields are write-only: an empty field keeps the saved key, and
        ``clear_key`` removes it. Full keys are never returned.
        """
        from jarvis.ai.api_client import PROVIDERS, api_config

        if not isinstance(payload, dict):
            return {"ok": False, "error": "Invalid settings payload."}
        config = getattr(self.app, "config", None)
        if config is None:
            return {"ok": False, "error": "Config unavailable."}
        try:
            current = api_config(config)
            existing: dict[str, dict[str, Any]] = {}
            for entry in [current] + [f for f in (current.get("fallbacks") or [])
                                      if isinstance(f, dict)]:
                name = str(entry.get("provider") or "").lower()
                if name and name not in existing:
                    existing[name] = entry

            submitted = {}
            for row in payload.get("providers") or []:
                if isinstance(row, dict):
                    submitted[str(row.get("provider") or "").lower()] = row
            primary = str(payload.get("primary_provider") or "openrouter").lower()
            if primary not in ("openrouter", "gemini", "groq"):
                primary = "openrouter"

            def build(name: str) -> dict[str, Any]:
                row = submitted.get(name) or {}
                old = existing.get(name) or {}
                key = str(row.get("api_key") or "").strip()
                if row.get("clear_key"):
                    key = ""
                elif not key:
                    key = str(old.get("api_key") or "")
                return {
                    "provider": name,
                    "base_url": str(row.get("base_url")
                                    or old.get("base_url")
                                    or PROVIDERS[name]["base_url"]).strip(),
                    "model": str(row.get("model") or old.get("model")
                                 or PROVIDERS[name]["model"]).strip(),
                    "api_key": key,
                }

            order = [primary] + [n for n in ("openrouter", "gemini", "groq")
                                 if n != primary]
            built = [build(name) for name in order]
            for entry in built:
                if not entry["base_url"].startswith(("https://", "http://")):
                    return {"ok": False,
                            "error": f"{entry['provider']}: base URL must start with https://"}
                if not entry["model"]:
                    return {"ok": False, "error": f"{entry['provider']}: model is empty."}
            new_api = copy.deepcopy(current)
            new_api.update({
                "enabled": payload.get("api_enabled", True) is not False,
                "provider": built[0]["provider"],
                "base_url": built[0]["base_url"],
                "model": built[0]["model"],
                "api_key": built[0]["api_key"],
                "fallbacks": built[1:],
            })
            new_api.setdefault("timeout_seconds", 60)
            new_api.setdefault("first_token_timeout_seconds", 25)
            config.set("ai", "api", new_api)

            raw_voice = config.get("voice", "elevenlabs", {})
            voice = copy.deepcopy(raw_voice) if isinstance(raw_voice, dict) else {}
            el = payload.get("elevenlabs") or {}
            if isinstance(el, dict):
                el_key = str(el.get("api_key") or "").strip()
                if el.get("clear_key"):
                    el_key = ""
                elif not el_key:
                    el_key = str(voice.get("api_key") or "")
                voice.update({
                    "enabled": el.get("enabled", True) is not False,
                    "api_key": el_key,
                    "voice_id": str(el.get("voice_id")
                                    or voice.get("voice_id")
                                    or "ZoiZ8fuDWInAcwPXaVeq").strip(),
                    "model_id": str(el.get("model_id")
                                    or voice.get("model_id")
                                    or "eleven_flash_v2_5").strip(),
                })
                voice.setdefault("stability", 0.5)
                voice.setdefault("similarity_boost", 0.75)
                voice.setdefault("timeout_seconds", 30)
                config.set("voice", "elevenlabs", voice)

            if not config.save():
                return {"ok": False, "error": "Could not write config.json."}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"Save failed: {exc}"}
        brain = {}
        try:
            brain = self.app.brain.active_brain()
        except Exception:  # noqa: BLE001
            pass
        return {"ok": True, "settings": self.get_settings(), "brain": _jsonable(brain)}

    def test_connection(self, kind: str = "api") -> dict[str, Any]:
        """Minimal real request proving the saved key/model work."""
        try:
            if kind == "elevenlabs":
                return _jsonable(self.app.tts.test_connection())
            return _jsonable(self.app.brain.api.test_connection())
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)[:240]}

    def toggle_mic(self) -> dict[str, Any]:
        try:
            enabled = bool(self.app.toggle_mic())
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "mic": False, "error": str(exc)}
        return {"ok": True, "mic": enabled,
                "stt": bool(getattr(self.app.state, "mic_enabled", enabled))}

    def set_mode(self, mode: str) -> dict[str, Any]:
        try:
            return {"ok": True, "reply": str(self.app.set_mode(mode))}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "reply": str(exc)}

    # ---------- data panels ----------
    def get_system_stats(self) -> dict[str, Any]:
        now = time.time()
        if self._stats_cache and now - self._stats_at < 2.0:
            return dict(self._stats_cache)
        try:
            info = dict(self.app.pc.system_info())
        except Exception as exc:  # noqa: BLE001
            info = {"error": str(exc)}
        self._stats_cache = _jsonable(info)
        self._stats_at = now
        return dict(self._stats_cache)

    def get_tasks(self) -> dict[str, Any]:
        app = self.app
        current = {}
        try:
            current = app.state.snapshot_task()
        except Exception:  # noqa: BLE001
            pass
        recent: list[dict[str, Any]] = []
        try:
            recent = app.db.query(
                "SELECT id,text,status,agent,created_at FROM tasks "
                "ORDER BY created_at DESC LIMIT 12"
            )
        except Exception:  # noqa: BLE001
            pass
        return _jsonable({"current": current, "recent": recent})

    def get_memory_stats(self) -> dict[str, Any]:
        app = self.app
        stats: dict[str, Any] = {}
        try:
            stats = dict(app.memory.stats())
        except Exception:  # noqa: BLE001
            stats = {"total": 0, "categories": {}}
        conversations = 0
        try:
            row = app.db.one("SELECT COUNT(*) AS n FROM conversations")
            conversations = int(row["n"]) if row else 0
        except Exception:  # noqa: BLE001
            pass
        recent: list[dict[str, Any]] = []
        try:
            recent = app.memory.all()[:8]
        except Exception:  # noqa: BLE001
            pass
        stats.update({
            "conversations": conversations,
            "session_turns": len(getattr(app.state, "history", []) or []),
            "recent": [
                {"category": r.get("category", ""), "key": r.get("key", ""),
                 "value": str(r.get("value", ""))[:120]}
                for r in recent
            ],
        })
        return _jsonable(stats)

    def get_calendar(self) -> dict[str, Any]:
        app = self.app
        events: list[dict[str, Any]] = []
        notes: list[dict[str, Any]] = []
        try:
            events = app.calendar.events(upcoming_only=True)
        except Exception:  # noqa: BLE001
            pass
        try:
            notes = app.calendar.notes()
        except Exception:  # noqa: BLE001
            pass
        return _jsonable({"events": events[:20], "notes": notes[:10]})

    def get_agents(self) -> dict[str, Any]:
        app = self.app
        agents: list[dict[str, Any]] = []
        try:
            agents = app.agents.list()
        except Exception:  # noqa: BLE001
            pass
        activity = list(getattr(app.state, "agent_activity", []) or [])[:12]
        current = {}
        try:
            current = app.state.snapshot_task()
        except Exception:  # noqa: BLE001
            pass
        return _jsonable({"agents": agents, "activity": activity, "current_task": current})

    def get_feed(self) -> dict[str, Any]:
        """Live intelligence feed: real notifications, history and log rows."""
        app = self.app
        items: list[dict[str, Any]] = []
        for note in list(getattr(app.state, "notifications", []) or [])[:10]:
            items.append({
                "title": note.get("title", "Notification"),
                "detail": note.get("message", ""),
                "level": note.get("level", "info"),
                "time": note.get("time", 0),
            })
        try:
            rows = app.db.query(
                "SELECT level,action,details,created_at FROM activity_log "
                "ORDER BY id DESC LIMIT 12"
            )
            for row in rows:
                details = str(row.get("details", ""))
                action = str(row.get("action", "log"))
                # Generic "event" rows read better with the message as title.
                title = details[:64] if action in ("event", "log") and details else action
                items.append({
                    "title": title,
                    "detail": details[:140] if title != details[:64] else action,
                    "level": row.get("level", "info"),
                    "time": row.get("created_at", 0),
                })
        except Exception:  # noqa: BLE001
            pass
        items.sort(key=lambda i: float(i.get("time") or 0), reverse=True)
        history = list(getattr(app.state, "history", []) or [])[:10]
        return _jsonable({"items": items[:14], "history": history})

    def get_conversations(self) -> dict[str, Any]:
        rows: list[dict[str, Any]] = []
        try:
            rows = self.app.memory.recent_conversation(14)
        except Exception:  # noqa: BLE001
            pass
        return _jsonable({"conversations": rows})

    # ---------- events / confirmations ----------
    def get_events(self) -> list[dict[str, Any]]:
        """Drain pending state events (confirm requests, task updates...)."""
        try:
            events = self.app.state.drain_events(100)
        except Exception:  # noqa: BLE001
            return []
        return _jsonable(events)

    def resolve_confirmation(self, confirmation_id: str, approved: bool) -> dict[str, Any]:
        try:
            ok = bool(self.app.state.resolve_confirmation(str(confirmation_id), bool(approved)))
        except Exception:  # noqa: BLE001
            ok = False
        return {"ok": ok}


def hud_html() -> str:
    """Return the HUD markup (used by the launcher and by tests)."""
    return HUD_PATH.read_text(encoding="utf-8")


def run_html_ui(app: Any, title: str = "J.A.R.V.I.S. — Command Center") -> int:
    """Open the HUD in a pywebview window. Raises ImportError if unavailable."""
    import webview  # noqa: F401  (pywebview; optional dependency)

    bridge = JarvisBridge(app)
    window = webview.create_window(
        title,
        html=hud_html(),
        js_api=bridge,
        width=1600,
        height=900,
        min_size=(1100, 680),
        background_color="#030a16",
    )

    def _on_closed() -> None:
        try:
            app.state.ui_attached = False
        except Exception:  # noqa: BLE001
            pass
        try:
            app.shutdown()
        except Exception:  # noqa: BLE001
            pass

    try:
        window.events.closed += _on_closed
    except Exception:  # noqa: BLE001 - older pywebview without events API
        pass
    webview.start()
    return 0


__all__ = ["HUD_PATH", "JarvisBridge", "hud_html", "run_html_ui", "json"]
