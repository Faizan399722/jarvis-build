"""Tests for the API-model brain, streaming, ElevenLabs voice and settings.

A local mock OpenAI-compatible server stands in for OpenRouter/Gemini/Groq:
no real keys, no network beyond 127.0.0.1.
"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jarvis.ai.api_client import (  # noqa: E402
    NO_PUBLIC_API, PRESET_ORDER, PROVIDERS, ApiClient, ApiError, mask_key,
    provider_status, target_for_provider, targets_from_config)
from jarvis.ai.brain import Brain  # noqa: E402
from jarvis.ai.ollama_client import OllamaClient  # noqa: E402
from jarvis.config import Config  # noqa: E402
from jarvis.state import State  # noqa: E402
from jarvis.ui.html_app import JarvisBridge, hud_html  # noqa: E402
from jarvis.voice.tts import TextToSpeech  # noqa: E402

SECRET = "sk-test-SECRETKEY-9876"


class MockApiHandler(BaseHTTPRequestHandler):
    requests: list[dict] = []

    def log_message(self, *args):  # noqa: D102 - keep test output clean
        pass

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(length) or b"{}")
        type(self).requests.append({
            "path": self.path, "payload": payload,
            "auth": self.headers.get("Authorization", ""),
        })
        model = payload.get("model", "")
        if model == "fail-model":
            body = json.dumps({"error": {"message":
                f"bad key {self.headers.get('Authorization', '')}"}}).encode()
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if payload.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for token in ("Hello", " from", " API"):
                chunk = {"choices": [{"delta": {"content": token}}]}
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                self.wfile.flush()
                time.sleep(0.08)
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            return
        body = json.dumps({"choices": [{"message": {
            "role": "assistant", "content": "mock answer"}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class MockServerCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), MockApiHandler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        MockApiHandler.requests = []
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.config = Config(Path(self.tmp.name) / "config.json")
        self.base = f"http://127.0.0.1:{self.port}/v1"

    def set_api(self, model="ok-model", fallbacks=None, key=SECRET):
        self.config.set("ai", "api", {
            "enabled": True, "provider": "openrouter", "base_url": self.base,
            "model": model, "api_key": key, "timeout_seconds": 10,
            "first_token_timeout_seconds": 5, "fallbacks": fallbacks or [],
        })


class FakeOllama:
    def __init__(self, online=False):
        self._online = online

    def available(self):
        return self._online

    def list_models(self):
        return ["qwen2.5:3b"] if self._online else []

    def resolve_model(self, preferred=None):
        return "qwen2.5:3b" if self._online else None

    def has_model(self, model):
        return self._online

    def chat(self, messages, model=None):
        return "ollama answer"

    def chat_stream(self, messages, on_token, model=None):
        on_token("ollama answer")
        return "ollama answer"

    def generate(self, prompt, model=None, system=""):
        return "ollama generation"


class ApiClientTests(MockServerCase):
    def test_non_streaming_chat_and_auth_header(self):
        self.set_api()
        result = ApiClient(self.config).chat([{"role": "user", "content": "hi"}])
        self.assertEqual(result.text, "mock answer")
        self.assertEqual(result.provider, "openrouter")
        self.assertEqual(MockApiHandler.requests[0]["auth"], f"Bearer {SECRET}")
        self.assertTrue(MockApiHandler.requests[0]["path"].endswith("/chat/completions"))

    def test_streaming_tokens_arrive_incrementally(self):
        self.set_api(model="stream-model")
        tokens, stamps = [], []
        started = time.monotonic()
        result = ApiClient(self.config).chat(
            [{"role": "user", "content": "hi"}],
            on_token=lambda t: (tokens.append(t),
                                stamps.append(time.monotonic() - started)))
        self.assertEqual(tokens, ["Hello", " from", " API"])
        self.assertEqual(result.text, "Hello from API")
        self.assertIsNotNone(result.first_token_ms)
        # First token well before the full reply finished streaming.
        self.assertLess(stamps[0], stamps[-1])
        self.assertLess(result.first_token_ms, result.latency_ms)

    def test_fallback_to_next_provider_on_error(self):
        self.set_api(model="fail-model", fallbacks=[{
            "provider": "groq", "base_url": self.base,
            "model": "ok-model", "api_key": "gsk-fallback-1111"}])
        result = ApiClient(self.config).chat([{"role": "user", "content": "hi"}])
        self.assertEqual(result.provider, "groq")
        self.assertEqual(result.text, "mock answer")
        self.assertEqual(len(MockApiHandler.requests), 2)

    def test_error_never_contains_key(self):
        self.set_api(model="fail-model")
        with self.assertRaises(ApiError) as ctx:
            ApiClient(self.config).chat([{"role": "user", "content": "hi"}])
        self.assertNotIn(SECRET, str(ctx.exception))
        self.assertIn(mask_key(SECRET), str(ctx.exception))

    def test_targets_skip_empty_keys_and_respect_disabled(self):
        self.set_api(key="", fallbacks=[{
            "provider": "gemini", "base_url": self.base,
            "model": "gemma-4-31b-it", "api_key": ""}])
        self.assertEqual(targets_from_config(self.config), [])
        self.set_api()
        api = dict(self.config.get("ai", "api"))
        api["enabled"] = False
        self.config.set("ai", "api", api)
        self.assertEqual(targets_from_config(self.config), [])

    def test_provider_status_masked(self):
        self.set_api()
        status = provider_status(self.config)
        self.assertTrue(status["openrouter"]["linked"])
        self.assertTrue(status["openrouter"]["primary"])
        self.assertEqual(status["openrouter"]["key_hint"], "••••9876")
        self.assertFalse(status["gemini"]["linked"])
        self.assertNotIn(SECRET, json.dumps(status))

    def test_test_connection(self):
        self.set_api()
        result = ApiClient(self.config).test_connection()
        self.assertTrue(result["ok"])
        self.assertEqual(result["model"], "ok-model")
        self.assertNotIn(SECRET, json.dumps(result))


class BrainRoutingTests(MockServerCase):
    def brain(self, ollama_online=False):
        return Brain(self.config, FakeOllama(ollama_online), State())

    def test_api_primary_over_ollama(self):
        self.set_api()
        brain = self.brain(ollama_online=True)
        self.assertEqual(brain.respond("hello there"), "mock answer")
        self.assertEqual(brain.last_brain, "api:openrouter")

    def test_api_failure_falls_to_ollama_then_rules(self):
        self.set_api(model="fail-model")
        brain = self.brain(ollama_online=True)
        self.assertEqual(brain.respond("hello there"), "ollama answer")
        brain2 = self.brain(ollama_online=False)
        self.assertIn("offline rules", brain2.respond("hello there"))
        self.assertEqual(brain2.last_brain, "offline-rules")

    def test_streaming_through_brain(self):
        self.set_api(model="stream-model")
        tokens = []
        answer = self.brain().respond_stream(
            "hello", on_token=tokens.append)
        self.assertEqual("".join(tokens), "Hello from API")
        self.assertEqual(answer, "Hello from API")

    def test_fast_local_time_skips_api(self):
        self.set_api()
        answer = self.brain().respond("what time is it?")
        self.assertIn("Local time is", answer)
        self.assertEqual(MockApiHandler.requests, [])

    def test_status_reports_active_brain_without_key(self):
        self.set_api()
        status = self.brain().status()
        self.assertEqual(status["brain_kind"], "api")
        self.assertEqual(status["provider_label"], "OpenRouter")
        self.assertEqual(status["model"], "ok-model")
        self.assertNotIn(SECRET, json.dumps(status))

    def test_status_offline_when_nothing_attached(self):
        status = self.brain().status()
        self.assertEqual(status["brain_kind"], "offline")
        self.assertFalse(status["online"])


class OllamaCacheTests(unittest.TestCase):
    def test_model_list_cached(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        client = OllamaClient(Config(Path(tmp.name) / "config.json"))
        calls = {"n": 0}

        def fake_get(path, timeout=5):
            calls["n"] += 1
            return {"models": [{"name": "qwen2.5:3b"}]}

        client._get = fake_get  # type: ignore[method-assign]
        self.assertTrue(client.available())
        self.assertEqual(client.list_models(), ["qwen2.5:3b"])
        self.assertEqual(client.resolve_model(), "qwen2.5:3b")
        self.assertTrue(client.has_model("qwen2.5:3b"))
        self.assertEqual(calls["n"], 1)  # one HTTP probe, rest from cache


class ElevenLabsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.config = Config(Path(self.tmp.name) / "config.json")
        self.state = State()
        self.config.set("voice", "speak_responses", True)

    def link(self, key="el-secret-4321"):
        voice = dict(self.config.get("voice", "elevenlabs"))
        voice["api_key"] = key
        self.config.set("voice", "elevenlabs", voice)

    def test_status_masked_and_backend(self):
        tts = TextToSpeech(self.config, self.state)
        self.assertFalse(tts.elevenlabs_status()["linked"])
        self.link()
        status = tts.elevenlabs_status()
        self.assertTrue(status["linked"])
        self.assertEqual(status["key_hint"], "••••4321")
        self.assertEqual(tts.backend, "elevenlabs")
        self.assertNotIn("el-secret-4321", json.dumps(status))

    def test_elevenlabs_preferred_then_local_fallback(self):
        self.link()
        tts = TextToSpeech(self.config, self.state)
        played = []
        tts._fetch_elevenlabs_audio = lambda text, gen: b"mp3-bytes"  # type: ignore
        tts._play_audio_file = lambda path, gen: played.append(path)  # type: ignore
        tts.speak("hello sir", async_=False)
        self.assertEqual(len(played), 1)

        def boom(text, gen):
            raise RuntimeError("quota")

        tts._fetch_elevenlabs_audio = boom  # type: ignore
        local = []
        tts._local_speak = lambda text: local.append(text)  # type: ignore
        tts.speak("hello again", async_=False)
        self.assertEqual(local, ["hello again"])

    def test_request_shape_and_key_header(self):
        self.link()
        tts = TextToSpeech(self.config, self.state)
        captured = {}

        class FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, size=-1):
                return b"audio" if not captured.get("read") else b""

        def fake_urlopen(req, timeout=None):
            captured["url"] = req.full_url
            captured["headers"] = dict(req.header_items())
            captured["body"] = json.loads(req.data.decode())
            captured["read"] = False
            resp = FakeResp()
            orig_read = resp.read

            def read(size=-1):
                if captured["read"]:
                    return b""
                captured["read"] = True
                return b"audio"

            resp.read = read  # type: ignore
            return resp

        with patch("jarvis.voice.tts.urllib.request.urlopen", fake_urlopen):
            audio = tts._fetch_elevenlabs_audio("hello", tts._generation)
        self.assertEqual(audio, b"audio")
        self.assertIn("/text-to-speech/ZoiZ8fuDWInAcwPXaVeq/stream", captured["url"])
        self.assertEqual(captured["headers"].get("Xi-api-key"), "el-secret-4321")
        self.assertEqual(captured["body"]["model_id"], "eleven_flash_v2_5")
        self.assertEqual(captured["body"]["text"], "hello")

    def test_stop_interrupts_generation(self):
        self.link()
        tts = TextToSpeech(self.config, self.state)
        generation = tts._generation
        tts.stop()
        self.assertGreater(tts._generation, generation)
        self.assertTrue(tts._stop.is_set())


class SettingsBridgeTests(MockServerCase):
    def make_bridge(self):
        state = State()
        brain = Brain(self.config, FakeOllama(False), state)
        app = SimpleNamespace(
            config=self.config, state=state, brain=brain,
            tts=TextToSpeech(self.config, state),
            status=lambda: brain.status(),
            process=lambda *a, **k: "ok",
        )
        return JarvisBridge(app)

    def payload(self, key=SECRET):
        return {
            "primary_provider": "openrouter",
            "providers": [
                {"provider": "openrouter", "base_url": self.base,
                 "model": "ok-model", "api_key": key},
                {"provider": "gemini", "base_url": "", "model": "", "api_key": ""},
                {"provider": "groq", "base_url": "", "model": "", "api_key": ""},
            ],
            "elevenlabs": {"api_key": "el-secret-4321",
                           "voice_id": "ZoiZ8fuDWInAcwPXaVeq"},
        }

    def test_save_get_masked_and_persisted(self):
        bridge = self.make_bridge()
        result = bridge.save_settings(self.payload())
        self.assertTrue(result["ok"], result)
        self.assertNotIn(SECRET, json.dumps(result))
        settings = bridge.get_settings()
        openrouter = settings["providers"][0]
        self.assertTrue(openrouter["linked"])
        self.assertEqual(openrouter["key_hint"], "••••9876")
        self.assertTrue(settings["elevenlabs"]["linked"])
        saved = json.loads((Path(self.tmp.name) / "config.json").read_text())
        self.assertEqual(saved["ai"]["api"]["api_key"], SECRET)
        self.assertEqual(saved["voice"]["elevenlabs"]["api_key"], "el-secret-4321")

    def test_empty_key_keeps_saved_and_clear_removes(self):
        bridge = self.make_bridge()
        bridge.save_settings(self.payload())
        bridge.save_settings(self.payload(key=""))
        self.assertTrue(bridge.get_settings()["providers"][0]["linked"])
        payload = self.payload(key="")
        payload["providers"][0]["clear_key"] = True
        bridge.save_settings(payload)
        self.assertFalse(bridge.get_settings()["providers"][0]["linked"])

    def test_status_rows_linked_only_with_key(self):
        bridge = self.make_bridge()
        rows = {p["name"]: p for p in bridge.get_status()["providers"]}
        self.assertFalse(rows["OpenRouter"]["connected"])
        bridge.save_settings(self.payload())
        rows = {p["name"]: p for p in bridge.get_status()["providers"]}
        self.assertTrue(rows["OpenRouter"]["connected"])
        self.assertEqual(rows["OpenRouter"]["detail"], "ok-model")
        self.assertFalse(rows["Gemini"]["connected"])
        self.assertFalse(rows["ChatGPT"]["connected"])

    def test_bridge_test_connection_real_request(self):
        bridge = self.make_bridge()
        bridge.save_settings(self.payload())
        result = bridge.test_connection("api")
        self.assertTrue(result["ok"], result)
        self.assertNotIn(SECRET, json.dumps(result))

    def test_hud_settings_and_streaming_markers(self):
        html = hud_html()
        for marker in ("settings-modal", "get_settings", "save_settings",
                       "test_connection", "reply_token", "ElevenLabs voice",
                       "Test connection"):
            self.assertIn(marker, html, marker)
        self.assertNotIn("https://", html)


class ProviderPresetTests(MockServerCase):
    def test_preset_registry_shape_and_defaults(self):
        self.assertEqual(PRESET_ORDER, (
            "openrouter", "gemini", "groq", "openai", "anthropic",
            "xai", "deepseek", "perplexity"))
        for name in PRESET_ORDER:
            known = PROVIDERS[name]
            self.assertTrue(known["base_url"].startswith("https://"), name)
            self.assertTrue(known["model"], name)
            self.assertTrue(known["plan"], name)
            self.assertTrue(known["key_site"], name)
            self.assertTrue(known["note"], name)
        self.assertEqual(PROVIDERS["openai"]["base_url"],
                         "https://api.openai.com/v1")
        self.assertEqual(PROVIDERS["openai"]["model"], "gpt-4o-mini")
        self.assertEqual(PROVIDERS["anthropic"]["base_url"],
                         "https://api.anthropic.com/v1/")
        self.assertEqual(PROVIDERS["anthropic"]["model"], "claude-haiku-4-5")
        self.assertEqual(PROVIDERS["xai"]["base_url"], "https://api.x.ai/v1")
        self.assertEqual(PROVIDERS["deepseek"]["base_url"],
                         "https://api.deepseek.com/v1")
        self.assertEqual(PROVIDERS["deepseek"]["model"], "deepseek-chat")
        self.assertEqual(PROVIDERS["perplexity"]["base_url"],
                         "https://api.perplexity.ai")
        self.assertEqual(PROVIDERS["perplexity"]["model"], "sonar")
        for name in ("openrouter", "gemini", "groq"):
            self.assertEqual(PROVIDERS[name]["plan"], "FREE", name)
        for name in ("openai", "anthropic", "xai", "perplexity"):
            self.assertTrue(PROVIDERS[name]["plan"].startswith("PAID"), name)
        # Copilot / Meta AI: no preset, no fake connect — honest note only.
        self.assertNotIn("copilot", PROVIDERS)
        self.assertNotIn("meta", PROVIDERS)
        self.assertIn("No public API", NO_PUBLIC_API["copilot"]["note"])
        self.assertIn("No public API", NO_PUBLIC_API["meta"]["note"])

    def test_new_preset_routing_with_mock_server(self):
        # Claude primary fails, ChatGPT fallback answers — order preserved.
        self.config.set("ai", "api", {
            "enabled": True, "provider": "anthropic", "base_url": self.base,
            "model": "fail-model", "api_key": SECRET, "fallbacks": [
                {"provider": "openai", "base_url": self.base,
                 "model": "gpt-4o-mini", "api_key": SECRET},
                {"provider": "deepseek", "base_url": self.base,
                 "model": "deepseek-chat", "api_key": ""},
            ]})
        targets = targets_from_config(self.config)
        self.assertEqual([t.provider for t in targets],
                         ["anthropic", "openai"])  # empty DeepSeek key skipped
        result = ApiClient(self.config).chat([{"role": "user", "content": "hi"}])
        self.assertEqual(result.provider, "openai")
        self.assertEqual(result.text, "mock answer")
        self.assertEqual([r["payload"]["model"]
                          for r in MockApiHandler.requests],
                         ["fail-model", "gpt-4o-mini"])
        self.assertIsNotNone(target_for_provider(self.config, "anthropic"))
        self.assertIsNone(target_for_provider(self.config, "deepseek"))

    def test_via_openrouter_brand_honesty(self):
        self.set_api(model="anthropic/claude-sonnet-4-5")
        status = provider_status(self.config)
        self.assertTrue(status["anthropic"]["linked"])
        self.assertEqual(status["anthropic"]["via"], "OpenRouter")
        self.assertFalse(status["openai"]["linked"])
        self.assertFalse(status["copilot"]["linked"])
        self.assertTrue(status["copilot"]["no_public_api"])
        self.set_api(model="meta-llama/llama-4-maverick:free")
        status = provider_status(self.config)
        self.assertTrue(status["meta"]["linked"])
        self.assertEqual(status["meta"]["via"], "OpenRouter")
        self.assertFalse(status["anthropic"]["linked"])


class PresetSettingsTests(MockServerCase):
    def make_bridge(self):
        state = State()
        brain = Brain(self.config, FakeOllama(), state)
        app = SimpleNamespace(
            config=self.config, state=state, brain=brain,
            tts=TextToSpeech(self.config, state),
            status=lambda: brain.status(),
            process=lambda *a, **k: "ok",
        )
        return JarvisBridge(app)

    def payload(self):
        providers = []
        for name in PRESET_ORDER:
            row = {"provider": name, "base_url": "", "model": "",
                   "api_key": ""}
            if name in ("anthropic", "deepseek"):
                row.update(base_url=self.base, api_key=SECRET)
            providers.append(row)
        return {"primary_provider": "anthropic", "providers": providers,
                "elevenlabs": {"api_key": "", "voice_id": ""}}

    def test_save_get_masked_new_providers(self):
        bridge = self.make_bridge()
        result = bridge.save_settings(self.payload())
        self.assertTrue(result["ok"], result)
        self.assertNotIn(SECRET, json.dumps(result))
        settings = bridge.get_settings()
        self.assertEqual(settings["primary_provider"], "anthropic")
        self.assertEqual([p["provider"] for p in settings["providers"]],
                         list(PRESET_ORDER))
        by_name = {p["provider"]: p for p in settings["providers"]}
        self.assertTrue(by_name["anthropic"]["linked"])
        self.assertTrue(by_name["anthropic"]["primary"])
        self.assertEqual(by_name["anthropic"]["key_hint"], "••••9876")
        self.assertEqual(by_name["anthropic"]["plan"], "PAID")
        self.assertEqual(by_name["openai"]["model"], "gpt-4o-mini")
        self.assertEqual(by_name["perplexity"]["key_site"],
                         "perplexity.ai/settings/api")
        self.assertFalse(by_name["xai"]["linked"])
        self.assertEqual(
            [p["provider"] for p in settings["no_public_api"]],
            ["copilot", "meta"])
        saved = json.loads((Path(self.tmp.name) / "config.json").read_text())
        self.assertEqual(saved["ai"]["api"]["provider"], "anthropic")
        self.assertEqual(
            [f["provider"] for f in saved["ai"]["api"]["fallbacks"]],
            [n for n in PRESET_ORDER if n != "anthropic"])

    def test_per_provider_test_connection(self):
        bridge = self.make_bridge()
        bridge.save_settings(self.payload())
        result = bridge.test_connection("deepseek")
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["provider"], "deepseek")
        self.assertNotIn(SECRET, json.dumps(result))
        no_key = bridge.test_connection("xai")
        self.assertFalse(no_key["ok"])
        self.assertIn("No Grok", no_key["error"])
        no_api = bridge.test_connection("copilot")
        self.assertFalse(no_api["ok"])
        self.assertIn("No public API", no_api["error"])

    def test_status_rows_and_hud_preset_markers(self):
        bridge = self.make_bridge()
        bridge.save_settings(self.payload())
        rows = {p["name"]: p for p in bridge.get_status()["providers"]}
        self.assertTrue(rows["Claude"]["connected"])
        self.assertTrue(rows["DeepSeek"]["connected"])
        self.assertFalse(rows["ChatGPT"]["connected"])
        self.assertFalse(rows["Copilot"]["connected"])
        self.assertEqual(rows["Copilot"]["detail"], "No public API")
        self.assertEqual(rows["Meta AI"]["detail"], "No public API")
        html = hud_html()
        for marker in ("ChatGPT (OpenAI)", "gpt-4o-mini", "claude-haiku-4-5",
                       "grok-4.3", "deepseek-chat", "sonar",
                       "platform.openai.com/api-keys", "console.anthropic.com",
                       "console.x.ai", "platform.deepseek.com",
                       "perplexity.ai/settings/api", "NO PUBLIC API",
                       "No public API", "testProvider", "set-test",
                       "VIA "):
            self.assertIn(marker, html, marker)
        self.assertNotIn("https://", html)


if __name__ == "__main__":
    unittest.main()
