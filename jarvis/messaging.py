"""Free messaging channels: WhatsApp (CallMeBot), Telegram bot, ntfy.

All three are free and stdlib-only (urllib):

- WhatsApp via CallMeBot: text messages to Faizan's OWN number only.
  He messages the CallMeBot bot "I allow callmebot to send me messages"
  once, gets an API key, and pastes phone + key in Settings. One-way
  (no replies), no unofficial WhatsApp automation, no ban-risk tricks.
- Telegram bot: two-way. Outgoing sendMessage / sendVoice (ElevenLabs
  MP3 voice note when voice is configured); incoming long-poll
  getUpdates, only from the configured chat_id, routed into
  JarvisApp.process and answered on Telegram. Token from @BotFather.
- ntfy: POST to a topic on ntfy.sh (or own server); phone app subscribes.

Secrets (keys, token, phone, topic) live only in config.json on the PC,
are masked in every status/UI/log path, and are scrubbed from errors.
Sending to Faizan's own configured destinations is pre-authorized by
that config; sending to anyone else still goes through the existing
confirmation gate in communication.py.
"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any, Callable

CALLMEBOT_URL = "https://api.callmebot.com/whatsapp.php"
TELEGRAM_API = "https://api.telegram.org"
DEFAULT_NTFY_SERVER = "https://ntfy.sh"
CHANNELS = ("whatsapp", "telegram", "ntfy")
MAX_TEXT = 3500  # Telegram hard limit is 4096; keep headroom.


def mask_secret(value: str) -> str:
    value = (value or "").strip()
    if not value:
        return ""
    if len(value) <= 4:
        return "••••"
    return "••••" + value[-4:]


def mask_phone(phone: str) -> str:
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    if not digits:
        return ""
    return "••••" + digits[-3:] if len(digits) > 3 else "••••"


class Messaging:
    """Fan-out + per-channel senders. All network I/O is mockable via
    ``_request``; disabled/unconfigured channels never touch the network."""

    def __init__(self, config: Any, state: Any = None, db: Any = None,
                 process_fn: Callable[..., str] | None = None,
                 voice_fn: Callable[[str], bytes | None] | None = None):
        self.config = config
        self.state = state
        self.db = db
        self.process_fn = process_fn
        self.voice_fn = voice_fn
        self._stop = threading.Event()
        self._poll_thread: threading.Thread | None = None
        self._offset = 0
        self._poll_lock = threading.Lock()

    # ---------- config ----------
    def _cfg(self, channel: str) -> dict[str, Any]:
        try:
            raw = self.config.get("messaging", channel, {})
        except Exception:  # noqa: BLE001
            raw = {}
        return raw if isinstance(raw, dict) else {}

    def _enabled(self, channel: str) -> bool:
        return self._cfg(channel).get("enabled", True) is not False

    def channel_status(self) -> dict[str, dict[str, Any]]:
        wa, tg, nt = self._cfg("whatsapp"), self._cfg("telegram"), self._cfg("ntfy")
        return {
            "whatsapp": {
                "enabled": self._enabled("whatsapp"),
                "linked": bool(str(wa.get("phone") or "").strip()
                               and str(wa.get("api_key") or "").strip()),
                "phone_hint": mask_phone(str(wa.get("phone") or "")),
                "key_hint": mask_secret(str(wa.get("api_key") or "")),
            },
            "telegram": {
                "enabled": self._enabled("telegram"),
                "linked": bool(str(tg.get("bot_token") or "").strip()),
                "chat_id_set": bool(str(tg.get("chat_id") or "").strip()),
                "token_hint": mask_secret(str(tg.get("bot_token") or "")),
                "polling": bool(self._poll_thread and self._poll_thread.is_alive()),
            },
            "ntfy": {
                "enabled": self._enabled("ntfy"),
                "linked": bool(str(nt.get("topic") or "").strip()),
                "topic_hint": mask_secret(str(nt.get("topic") or "")),
                "server": str(nt.get("server") or DEFAULT_NTFY_SERVER),
            },
        }

    def any_enabled(self) -> bool:
        status = self.channel_status()
        return any(s["enabled"] and s["linked"] for s in status.values())

    # ---------- HTTP (single mockable seam) ----------
    def _request(self, url: str, data: bytes | None = None,
                 headers: dict[str, str] | None = None,
                 timeout: float = 20.0) -> tuple[int, bytes]:
        req = urllib.request.Request(url, data=data, headers=headers or {},
                                     method="POST" if data is not None else "GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return int(resp.status), resp.read(65536)
        except urllib.error.HTTPError as exc:
            return int(exc.code), exc.read(4096)

    def _scrub(self, text: str) -> str:
        """Remove any configured secret that leaked into an error string."""
        out = str(text)
        secrets = []
        for channel in CHANNELS:
            cfg = self._cfg(channel)
            for key in ("api_key", "bot_token", "phone", "topic"):
                value = str(cfg.get(key) or "").strip()
                if len(value) >= 4:
                    secrets.append(value)
        for secret in secrets:
            out = out.replace(secret, "••••")
            out = out.replace(urllib.parse.quote(secret, safe=""), "••••")
        return out[:240]

    def _result(self, channel: str, ok: bool, error: str = "") -> dict[str, Any]:
        result: dict[str, Any] = {"ok": ok, "channel": channel}
        if error:
            result["error"] = self._scrub(error)
        if self.db is not None:
            try:
                self.db.log("info" if ok else "warning", "message_send",
                            f"channel={channel} ok={ok}"
                            + (f" error={result.get('error', '')}" if not ok else ""),
                            approved=True)
            except Exception:  # noqa: BLE001
                pass
        return result

    # ---------- WhatsApp (CallMeBot, own number, text only) ----------
    def send_whatsapp(self, text: str) -> dict[str, Any]:
        cfg = self._cfg("whatsapp")
        phone = "".join(ch for ch in str(cfg.get("phone") or "") if ch.isdigit())
        api_key = str(cfg.get("api_key") or "").strip()
        if not self._enabled("whatsapp"):
            return self._result("whatsapp", False, "WhatsApp is turned off in Settings.")
        if not phone or not api_key:
            return self._result(
                "whatsapp", False,
                "WhatsApp not set up yet — add your number and CallMeBot key "
                "in Settings (⚙).")
        query = urllib.parse.urlencode(
            {"phone": phone, "text": (text or "")[:MAX_TEXT], "apikey": api_key})
        try:
            status, body = self._request(f"{CALLMEBOT_URL}?{query}")
        except Exception as exc:  # noqa: BLE001
            return self._result("whatsapp", False, f"WhatsApp send failed: {exc}")
        if status != 200:
            return self._result("whatsapp", False,
                                f"CallMeBot answered HTTP {status}.")
        return self._result("whatsapp", True)

    # ---------- Telegram ----------
    def _telegram_url(self, method: str) -> str:
        token = str(self._cfg("telegram").get("bot_token") or "").strip()
        return f"{TELEGRAM_API}/bot{token}/{method}"

    def _telegram_ready(self) -> str:
        """Empty string when ready, else a plain reason."""
        cfg = self._cfg("telegram")
        if not self._enabled("telegram"):
            return "Telegram is turned off in Settings."
        if not str(cfg.get("bot_token") or "").strip():
            return ("Telegram not set up yet — create a bot with @BotFather "
                    "and paste its token in Settings (⚙).")
        return ""

    def send_telegram(self, text: str, chat_id: str | None = None) -> dict[str, Any]:
        reason = self._telegram_ready()
        if reason:
            return self._result("telegram", False, reason)
        target = str(chat_id or self._cfg("telegram").get("chat_id") or "").strip()
        if not target:
            return self._result(
                "telegram", False,
                "Telegram chat_id not set — message your bot /start once, "
                "it will reply with your chat_id to paste in Settings.")
        payload = json.dumps({"chat_id": target,
                              "text": (text or "")[:MAX_TEXT]}).encode("utf-8")
        try:
            status, body = self._request(
                self._telegram_url("sendMessage"), data=payload,
                headers={"Content-Type": "application/json"})
        except Exception as exc:  # noqa: BLE001
            return self._result("telegram", False, f"Telegram send failed: {exc}")
        return self._telegram_result(status, body)

    def send_telegram_voice(self, audio: bytes, caption: str = "",
                            chat_id: str | None = None) -> dict[str, Any]:
        reason = self._telegram_ready()
        if reason:
            return self._result("telegram", False, reason)
        target = str(chat_id or self._cfg("telegram").get("chat_id") or "").strip()
        if not target:
            return self._result("telegram", False,
                                "Telegram chat_id not set — send /start to your bot first.")
        if not audio:
            return self._result("telegram", False, "No voice audio to send.")
        boundary = "jarvis-" + uuid.uuid4().hex
        parts: list[bytes] = []

        def field(name: str, value: str) -> None:
            parts.append(
                f"--{boundary}\r\nContent-Disposition: form-data; "
                f'name="{name}"\r\n\r\n{value}\r\n'.encode("utf-8"))

        field("chat_id", target)
        if caption:
            field("caption", caption[:1000])
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; "
            'name="voice"; filename="jarvis.mp3"\r\n'
            "Content-Type: audio/mpeg\r\n\r\n".encode("utf-8"))
        parts.append(audio)
        parts.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
        try:
            status, body = self._request(
                self._telegram_url("sendVoice"), data=b"".join(parts),
                headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
                timeout=60.0)
        except Exception as exc:  # noqa: BLE001
            return self._result("telegram", False, f"Telegram voice failed: {exc}")
        return self._telegram_result(status, body)

    def _telegram_result(self, status: int, body: bytes) -> dict[str, Any]:
        try:
            parsed = json.loads(body.decode("utf-8", errors="replace"))
        except Exception:  # noqa: BLE001
            parsed = {}
        if status == 200 and parsed.get("ok"):
            return self._result("telegram", True)
        detail = str(parsed.get("description") or f"HTTP {status}")
        return self._result("telegram", False, f"Telegram: {detail}")

    # Telegram incoming (long poll; only when enabled + token set)
    def start(self) -> bool:
        """Start the Telegram poll thread if configured. Safe to re-call."""
        with self._poll_lock:
            if self._poll_thread and self._poll_thread.is_alive():
                return True
            if self._telegram_ready():
                return False
            self._stop.clear()
            self._poll_thread = threading.Thread(
                target=self._poll_loop, daemon=True, name="jarvis-telegram")
            self._poll_thread.start()
            return True

    def stop(self) -> None:
        self._stop.set()
        thread = self._poll_thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        self._poll_thread = None

    def refresh(self) -> bool:
        """Restart polling after Settings change."""
        self.stop()
        return self.start()

    def _poll_loop(self) -> None:
        while not self._stop.is_set():
            try:
                query = urllib.parse.urlencode(
                    {"offset": self._offset, "timeout": 10,
                     "allowed_updates": json.dumps(["message"])})
                status, body = self._request(
                    f"{self._telegram_url('getUpdates')}?{query}", timeout=20.0)
                if status == 200:
                    parsed = json.loads(body.decode("utf-8", errors="replace"))
                    for update in parsed.get("result") or []:
                        self.handle_update(update)
                else:
                    self._stop.wait(5.0)  # bad token etc: back off, don't spin
            except Exception:  # noqa: BLE001 - network down: retry quietly
                self._stop.wait(5.0)

    def handle_update(self, update: dict[str, Any]) -> None:
        """One Telegram update. Only the configured chat_id gets answers;
        /start always replies with the sender's own chat_id (setup help)."""
        try:
            self._offset = max(self._offset, int(update.get("update_id", 0)) + 1)
        except Exception:  # noqa: BLE001
            pass
        message = update.get("message") or {}
        chat = message.get("chat") or {}
        chat_id = str(chat.get("id") or "").strip()
        text = str(message.get("text") or "").strip()
        if not chat_id or not text:
            return
        configured = str(self._cfg("telegram").get("chat_id") or "").strip()
        if text.startswith("/start"):
            if configured and chat_id == configured:
                self.send_telegram(
                    "Assalam-o-Alaikum Sir, J.A.R.V.I.S. connected hai. "
                    "Command bhejein, main jawab dunga.", chat_id=chat_id)
            else:
                self.send_telegram(
                    f"Sir, aap ka chat_id hai: {chat_id}\n"
                    "Ye number JARVIS Settings (⚙) mein Telegram chat_id "
                    "mein paste kar dein, phir main sirf aap ki commands "
                    "sununga.", chat_id=chat_id)
            return
        if not configured or chat_id != configured:
            return  # strangers get silence
        if self.process_fn is None:
            self.send_telegram("J.A.R.V.I.S. core is not attached right now.",
                               chat_id=chat_id)
            return
        try:
            reply = str(self.process_fn(text, source="telegram"))
        except Exception as exc:  # noqa: BLE001
            reply = f"Command failed: {self._scrub(str(exc))}"
        self.send_telegram(reply or "(no reply)", chat_id=chat_id)

    # ---------- ntfy ----------
    def send_ntfy(self, title: str, message: str) -> dict[str, Any]:
        cfg = self._cfg("ntfy")
        topic = str(cfg.get("topic") or "").strip().strip("/")
        if not self._enabled("ntfy"):
            return self._result("ntfy", False, "Phone notifications are turned off in Settings.")
        if not topic:
            return self._result(
                "ntfy", False,
                "ntfy not set up yet — install the ntfy app, subscribe to a "
                "topic, and paste that topic in Settings (⚙).")
        server = str(cfg.get("server") or DEFAULT_NTFY_SERVER).strip().rstrip("/")
        if not server.startswith(("https://", "http://")):
            return self._result("ntfy", False, "ntfy server must start with https://")
        safe_title = (title or "J.A.R.V.I.S.").encode("ascii", "ignore").decode() \
            .strip() or "J.A.R.V.I.S."
        body = (message or "")[:MAX_TEXT]
        if title and title.strip() != safe_title:
            body = f"{title}\n{body}"
        try:
            status, _ = self._request(
                f"{server}/{urllib.parse.quote(topic, safe='')}",
                data=body.encode("utf-8"),
                headers={"Title": safe_title, "Priority": "default",
                         "Tags": "robot"})
        except Exception as exc:  # noqa: BLE001
            return self._result("ntfy", False, f"ntfy send failed: {exc}")
        if status != 200:
            return self._result("ntfy", False, f"ntfy answered HTTP {status}.")
        return self._result("ntfy", True)

    # ---------- unified fan-out ----------
    def notify(self, title: str, message: str, voice: bool = False) -> dict[str, Any]:
        """Send to every enabled+configured channel. No channel = no-op."""
        text = f"{title}\n{message}".strip() if title else (message or "")
        results: dict[str, Any] = {}
        status = self.channel_status()
        if status["whatsapp"]["enabled"] and status["whatsapp"]["linked"]:
            results["whatsapp"] = self.send_whatsapp(text)
        if status["telegram"]["enabled"] and status["telegram"]["linked"] \
                and status["telegram"]["chat_id_set"]:
            sent_voice = False
            if voice and self.voice_fn is not None:
                try:
                    audio = self.voice_fn(message or title)
                except Exception:  # noqa: BLE001
                    audio = None
                if audio:
                    results["telegram"] = self.send_telegram_voice(
                        audio, caption=text[:1000])
                    sent_voice = bool(results["telegram"].get("ok"))
            if not sent_voice:
                results["telegram"] = self.send_telegram(text)
        if status["ntfy"]["enabled"] and status["ntfy"]["linked"]:
            results["ntfy"] = self.send_ntfy(title or "J.A.R.V.I.S.", message or "")
        return {"ok": bool(results) and all(r.get("ok") for r in results.values()),
                "channels": results}

    def send_channel(self, channel: str, text: str) -> dict[str, Any]:
        """Direct send for chat commands ('whatsapp par bhejo: ...')."""
        channel = (channel or "").strip().lower()
        if channel == "whatsapp":
            return self.send_whatsapp(text)
        if channel == "telegram":
            return self.send_telegram(text)
        if channel == "ntfy":
            return self.send_ntfy("J.A.R.V.I.S.", text)
        return {"ok": False, "channel": channel,
                "error": f"Unknown channel: {channel or '(empty)'}"}

    def test_channel(self, channel: str) -> dict[str, Any]:
        channel = (channel or "").strip().lower()
        started = time.time()
        result = self.send_channel(
            channel, "J.A.R.V.I.S. test message — connection theek hai, Sir.")
        result["latency_ms"] = int((time.time() - started) * 1000)
        result["label"] = {"whatsapp": "WhatsApp", "telegram": "Telegram",
                           "ntfy": "ntfy"}.get(channel, channel)
        return result


__all__ = ["Messaging", "CHANNELS", "mask_secret", "mask_phone"]
