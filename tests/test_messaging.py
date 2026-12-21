"""Free messaging tests: CallMeBot WhatsApp, Telegram bot, ntfy.

Network is mocked at Messaging._request — no real request ever leaves.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jarvis.ai.intents import detect  # noqa: E402
from jarvis.config import Config  # noqa: E402
from jarvis.messaging import Messaging, mask_phone, mask_secret  # noqa: E402
from jarvis.ui.html_app import JarvisBridge, hud_html  # noqa: E402

PHONE = "923001234567"
WA_KEY = "123456"
TG_TOKEN = "111222:AAHfake-token-value"
CHAT_ID = "987654321"
TOPIC = "jarvis-faizan-7x9k2"


def make_config(tmp: str, messaging: dict | None = None) -> Config:
    path = Path(tmp) / "config.json"
    if messaging is not None:
        path.write_text(json.dumps({"messaging": messaging}), encoding="utf-8")
    return Config(path)


FULL = {
    "whatsapp": {"enabled": True, "phone": PHONE, "api_key": WA_KEY},
    "telegram": {"enabled": True, "bot_token": TG_TOKEN, "chat_id": CHAT_ID},
    "ntfy": {"enabled": True, "topic": TOPIC, "server": "https://ntfy.sh"},
}


class FakeTransport:
    """Records requests; replies like the real services."""

    def __init__(self, fail: bool = False):
        self.calls: list[dict] = []
        self.fail = fail

    def __call__(self, url, data=None, headers=None, timeout=20.0):
        self.calls.append({"url": url, "data": data, "headers": headers or {}})
        if self.fail:
            raise OSError(f"boom {url}")
        if "api.telegram.org" in url:
            return 200, json.dumps({"ok": True, "result": {}}).encode()
        return 200, b"Message queued."


class MessagingTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def build(self, messaging=FULL, **kwargs):
        config = make_config(self._tmp.name, messaging)
        msg = Messaging(config, **kwargs)
        msg._request = FakeTransport()  # type: ignore[method-assign]
        return msg

    # ---------- WhatsApp ----------
    def test_whatsapp_url_encoded_own_number(self):
        msg = self.build()
        result = msg.send_whatsapp("Assalam-o-Alaikum Sir! Reminder: class 9 baje & test?")
        self.assertTrue(result["ok"])
        call = msg._request.calls[0]
        parsed = urllib.parse.urlparse(call["url"])
        self.assertEqual(parsed.netloc, "api.callmebot.com")
        query = urllib.parse.parse_qs(parsed.query)
        self.assertEqual(query["phone"], [PHONE])
        self.assertEqual(query["apikey"], [WA_KEY])
        self.assertIn("class 9 baje & test?", query["text"][0])

    def test_whatsapp_unconfigured_and_disabled_no_request(self):
        msg = self.build({})
        self.assertFalse(msg.send_whatsapp("hi")["ok"])
        self.assertEqual(msg._request.calls, [])
        off = dict(FULL, whatsapp={"enabled": False, "phone": PHONE, "api_key": WA_KEY})
        msg = self.build(off)
        self.assertFalse(msg.send_whatsapp("hi")["ok"])
        self.assertEqual(msg._request.calls, [])

    def test_secrets_masked_and_scrubbed_from_errors(self):
        msg = self.build()
        msg._request = FakeTransport(fail=True)  # error embeds full URL+key
        result = msg.send_whatsapp("hi")
        self.assertFalse(result["ok"])
        self.assertNotIn(WA_KEY, result["error"])
        self.assertNotIn(PHONE, result["error"])
        status = msg.channel_status()
        blob = json.dumps(status)
        for secret in (PHONE, WA_KEY, TG_TOKEN, TOPIC):
            self.assertNotIn(secret, blob)
        self.assertEqual(mask_secret("abcdef1234"), "••••1234")
        self.assertEqual(mask_phone(PHONE), "••••567")

    # ---------- Telegram ----------
    def test_telegram_send_message(self):
        msg = self.build()
        self.assertTrue(msg.send_telegram("hello Sir")["ok"])
        call = msg._request.calls[0]
        self.assertIn("/sendMessage", call["url"])
        payload = json.loads(call["data"].decode())
        self.assertEqual(payload, {"chat_id": CHAT_ID, "text": "hello Sir"})

    def test_telegram_voice_multipart(self):
        msg = self.build()
        self.assertTrue(msg.send_telegram_voice(b"FAKEMP3", caption="reminder")["ok"])
        call = msg._request.calls[0]
        self.assertIn("/sendVoice", call["url"])
        self.assertIn("multipart/form-data", call["headers"]["Content-Type"])
        self.assertIn(b"FAKEMP3", call["data"])
        self.assertIn(b'name="voice"; filename="jarvis.mp3"', call["data"])
        self.assertIn(CHAT_ID.encode(), call["data"])

    def test_telegram_no_chat_id_plain_reason(self):
        cfg = dict(FULL, telegram={"enabled": True, "bot_token": TG_TOKEN, "chat_id": ""})
        msg = self.build(cfg)
        result = msg.send_telegram("hi")
        self.assertFalse(result["ok"])
        self.assertIn("/start", result["error"])
        self.assertEqual(msg._request.calls, [])

    def test_telegram_start_replies_chat_id(self):
        cfg = dict(FULL, telegram={"enabled": True, "bot_token": TG_TOKEN, "chat_id": ""})
        msg = self.build(cfg)
        msg.handle_update({"update_id": 5, "message": {
            "chat": {"id": 555000111}, "text": "/start"}})
        self.assertEqual(len(msg._request.calls), 1)
        payload = json.loads(msg._request.calls[0]["data"].decode())
        self.assertEqual(payload["chat_id"], "555000111")
        self.assertIn("555000111", payload["text"])
        self.assertEqual(msg._offset, 6)

    def test_telegram_only_configured_chat_gets_answers(self):
        seen = []
        msg = self.build(process_fn=lambda text, source="telegram":
                         seen.append((text, source)) or "jawab hai")
        msg.handle_update({"update_id": 1, "message": {
            "chat": {"id": 111}, "text": "system status"}})  # stranger
        self.assertEqual(seen, [])
        self.assertEqual(msg._request.calls, [])
        msg.handle_update({"update_id": 2, "message": {
            "chat": {"id": int(CHAT_ID)}, "text": "system status"}})
        self.assertEqual(seen, [("system status", "telegram")])
        payload = json.loads(msg._request.calls[0]["data"].decode())
        self.assertEqual(payload["text"], "jawab hai")

    def test_telegram_polling_only_when_configured(self):
        msg = self.build({})
        self.assertFalse(msg.start())
        self.assertIsNone(msg._poll_thread)
        off = dict(FULL, telegram={"enabled": False, "bot_token": TG_TOKEN,
                                   "chat_id": CHAT_ID})
        msg = self.build(off)
        self.assertFalse(msg.start())

    # ---------- ntfy ----------
    def test_ntfy_post_title_and_topic(self):
        msg = self.build()
        self.assertTrue(msg.send_ntfy("Calendar Reminder", "Class at 9")["ok"])
        call = msg._request.calls[0]
        self.assertEqual(call["url"], f"https://ntfy.sh/{TOPIC}")
        self.assertEqual(call["headers"]["Title"], "Calendar Reminder")
        self.assertEqual(call["data"].decode(), "Class at 9")

    def test_ntfy_unconfigured_no_request(self):
        msg = self.build({})
        self.assertFalse(msg.send_ntfy("t", "m")["ok"])
        self.assertEqual(msg._request.calls, [])

    # ---------- fan-out ----------
    def test_notify_fans_out_to_enabled_only(self):
        msg = self.build()
        result = msg.notify("Reminder", "Class 9 baje")
        self.assertTrue(result["ok"])
        self.assertEqual(set(result["channels"]), {"whatsapp", "telegram", "ntfy"})
        self.assertEqual(len(msg._request.calls), 3)

    def test_notify_no_channels_is_noop(self):
        msg = self.build({})
        result = msg.notify("Reminder", "Class")
        self.assertFalse(result["ok"])
        self.assertEqual(result["channels"], {})
        self.assertEqual(msg._request.calls, [])
        self.assertFalse(msg.any_enabled())

    def test_notify_voice_uses_telegram_voice_note(self):
        msg = self.build(voice_fn=lambda text: b"VOICEBYTES")
        result = msg.notify("Reminder", "Class 9 baje", voice=True)
        self.assertTrue(result["ok"])
        urls = [c["url"] for c in msg._request.calls]
        self.assertTrue(any("/sendVoice" in u for u in urls))
        self.assertFalse(any("/sendMessage" in u for u in urls))

    def test_test_channel(self):
        msg = self.build()
        result = msg.test_channel("whatsapp")
        self.assertTrue(result["ok"])
        self.assertEqual(result["label"], "WhatsApp")
        self.assertIn("latency_ms", result)
        self.assertFalse(msg.test_channel("sms")["ok"])


class IntentTests(unittest.TestCase):
    def test_messaging_intents_roman_urdu_and_english(self):
        cases = [
            ("whatsapp par bhejo: kal class hai", "send_whatsapp", "kal class hai"),
            ("whatsapp par message bhejo hello Sir", "send_whatsapp", "hello Sir"),
            ("send a whatsapp message: hi", "send_whatsapp", "hi"),
            ("telegram par bhejo: system theek hai", "send_telegram", "system theek hai"),
            ("send message on telegram: hi", "send_telegram", "hi"),
            ("phone par notification bhejo: uth jao", "send_ntfy", "uth jao"),
            ("notification bhejo: test", "send_ntfy", "test"),
        ]
        for text, intent, payload in cases:
            with self.subTest(text=text):
                result = detect(text)
                self.assertEqual(result["intent"], intent)
                self.assertEqual(result["text"], payload)

    def test_open_whatsapp_still_opens_app(self):
        self.assertEqual(detect("open whatsapp")["intent"], "open_app")


class SettingsBridgeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.config = make_config(self._tmp.name, FULL)
        app = MagicMock()
        app.config = self.config
        app.messaging = Messaging(self.config)
        app.messaging._request = FakeTransport()  # type: ignore[method-assign]
        app.brain.active_brain.return_value = {"label": "Offline rules", "model": ""}
        self.bridge = JarvisBridge(app)

    def test_get_settings_masks_messaging_secrets(self):
        settings = self.bridge.get_settings()
        blob = json.dumps(settings)
        for secret in (PHONE, WA_KEY, TG_TOKEN, TOPIC):
            self.assertNotIn(secret, blob)
        msg = settings["messaging"]
        self.assertTrue(msg["whatsapp"]["linked"])
        self.assertTrue(msg["telegram"]["linked"])
        self.assertEqual(msg["telegram"]["chat_id"], CHAT_ID)
        self.assertTrue(msg["ntfy"]["linked"])

    def test_save_settings_write_only_and_clear(self):
        payload = {"providers": [], "messaging": {
            "whatsapp": {"enabled": True, "phone": "", "api_key": ""},  # keep
            "telegram": {"enabled": False, "bot_token": "999:NEWTOKEN",
                         "chat_id": "4242"},
            "ntfy": {"enabled": True, "topic": "", "clear_topic": True,
                     "server": "ntfy.sh"},
        }}
        result = self.bridge.save_settings(payload)
        self.assertTrue(result["ok"], result)
        wa = self.config.get("messaging", "whatsapp", {})
        self.assertEqual(wa["phone"], PHONE)       # kept
        self.assertEqual(wa["api_key"], WA_KEY)    # kept
        tg = self.config.get("messaging", "telegram", {})
        self.assertEqual(tg["bot_token"], "999:NEWTOKEN")
        self.assertEqual(tg["chat_id"], "4242")
        self.assertFalse(tg["enabled"])
        nt = self.config.get("messaging", "ntfy", {})
        self.assertEqual(nt["topic"], "")          # cleared
        self.assertEqual(nt["server"], "https://ntfy.sh")
        # Persisted to disk, secrets intact there (his PC only).
        reloaded = Config(Path(self._tmp.name) / "config.json")
        self.assertEqual(reloaded.get("messaging", "telegram", {})["bot_token"],
                         "999:NEWTOKEN")

    def test_save_without_messaging_section_preserves(self):
        result = self.bridge.save_settings({"providers": []})
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.config.get("messaging", "whatsapp", {})["api_key"],
                         WA_KEY)

    def test_bridge_test_connection_channels(self):
        for kind in ("whatsapp", "telegram", "ntfy"):
            with self.subTest(kind=kind):
                self.assertTrue(self.bridge.test_connection(kind)["ok"])

    def test_hud_messaging_markers_self_contained(self):
        html = hud_html()
        for marker in ("FREE MESSAGING", "CallMeBot", "BotFather", "ntfy",
                       "I allow callmebot to send me messages",
                       'data-msg-test="whatsapp"', 'data-msg-test="telegram"',
                       'data-msg-test="ntfy"', "wa-phone", "tg-token",
                       "nt-topic", "settings-messaging"):
            self.assertIn(marker, html)
        self.assertNotIn("https://", html)
        self.assertNotIn("http://", html)


if __name__ == "__main__":
    unittest.main()
