"""Headless tests for the HTML interface bridge, HUD file and CLI flags."""
from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jarvis.ui.html_app import HUD_PATH, JarvisBridge, hud_html  # noqa: E402


def mock_app() -> MagicMock:
    app = MagicMock()
    app.status.return_value = {
        "online": False, "model": "", "models": [], "mode": "assistant",
        "fallback": False, "voice": True, "stt": False, "mic": False,
    }
    app.config.get.side_effect = lambda section, key, default=None: {
        ("general", "assistant_name"): "J.A.R.V.I.S.",
        ("ai", "model"): "qwen2.5:3b",
        ("ai", "fallback_model"): "qwen2.5:0.5b",
        ("ai", "ollama_url"): "http://127.0.0.1:11434",
        ("security", "require_confirmation_destructive"): True,
        ("security", "require_confirmation_software"): True,
        ("security", "require_confirmation_settings"): True,
        ("security", "log_everything"): True,
    }.get((section, key), default)
    app.state.emergency_stop = False
    app.state.history = [{"user": "hi", "response": "hello"}]
    app.state.notifications = [
        {"title": "Reminder", "message": "Stretch", "level": "info", "time": 1.0}
    ]
    app.state.agent_activity = []
    app.state.snapshot_task.return_value = {
        "id": "t1", "text": "", "status": "idle", "agent": "",
        "steps": [], "progress": 0.0, "error": "",
    }
    app.state.drain_events.return_value = [
        {"type": "log", "level": "info", "message": "ready", "time": 1.0}
    ]
    app.state.resolve_confirmation.return_value = True
    app.process.return_value = "System status — OK"
    app.toggle_mic.return_value = False
    app.set_mode.return_value = "Mode set to serious."
    app.pc.system_info.return_value = {
        "os": "Windows-11", "cpu_percent": 15.0, "cpu_cores": 8,
        "ram_percent": 54.0, "ram_used_gb": 8.6, "ram_total_gb": 16.0,
        "disk_percent": 40.0, "disk_free_gb": 300.0, "disk_total_gb": 500.0,
        "process_count": 120,
    }
    app.memory.stats.return_value = {"total": 3, "categories": {"note": 3}}
    app.memory.all.return_value = [
        {"category": "note", "key": "note_1", "value": "buy milk"}
    ]
    app.memory.recent_conversation.return_value = [
        {"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}
    ]
    app.calendar.events.return_value = [
        {"id": 1, "title": "Standup", "start_time": 1893456000.0,
         "end_time": 1893459600.0, "location": "", "description": ""}
    ]
    app.calendar.notes.return_value = [
        {"id": 1, "title": "Quick note", "notes": "remember this"}
    ]
    app.agents.list.return_value = [
        {"key": "coding", "name": "Coding Agent", "role": "Writes code", "tools": "files"}
    ]
    app.db.query.side_effect = lambda sql, params=(): (
        [{"id": "t1", "text": "research x", "status": "done", "agent": "research",
          "created_at": 1.0}]
        if "FROM tasks" in sql else
        [{"level": "info", "action": "event", "details": "boot", "created_at": 1.0}]
    )
    app.db.one.return_value = {"n": 42}
    return app


class BridgeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.app = mock_app()
        self.bridge = JarvisBridge(self.app)

    def test_ui_attached_for_confirmations(self) -> None:
        self.assertTrue(self.app.state.ui_attached)

    def test_get_status_shape_and_honest_providers(self) -> None:
        st = self.bridge.get_status()
        self.assertEqual(st["configured_model"], "qwen2.5:3b")
        self.assertIn("version", st)
        providers = {p["name"]: p for p in st["providers"]}
        self.assertFalse(providers["ChatGPT"]["connected"])
        self.assertEqual(providers["ChatGPT"]["detail"], "Not linked")
        self.assertTrue(providers["Offline rules"]["connected"])
        self.assertFalse(st["integrations"]["mailbox"])
        self.assertFalse(st["integrations"]["crm"])
        self.assertTrue(st["security"]["confirm_destructive"])

    def test_process_command(self) -> None:
        res = self.bridge.process_command("system status")
        self.assertTrue(res["ok"])
        self.assertIn("OK", res["reply"])
        args, kwargs = self.app.process.call_args
        self.assertEqual(args, ("system status",))
        self.assertEqual(kwargs["source"], "html")
        self.assertEqual(kwargs["preferred_agent"], "")
        self.assertTrue(callable(kwargs["on_token"]))

    def test_process_command_empty_and_agent(self) -> None:
        self.assertFalse(self.bridge.process_command("  ")["ok"])
        self.bridge.process_command("fix bug", "coding")
        args, kwargs = self.app.process.call_args
        self.assertEqual(args, ("fix bug",))
        self.assertEqual(kwargs["preferred_agent"], "coding")

    def test_process_command_failure_is_reported(self) -> None:
        self.app.process.side_effect = RuntimeError("boom")
        res = self.bridge.process_command("hi")
        self.assertFalse(res["ok"])
        self.assertIn("boom", res["reply"])

    def test_system_stats_cached(self) -> None:
        first = self.bridge.get_system_stats()
        second = self.bridge.get_system_stats()
        self.assertEqual(first["cpu_percent"], 15.0)
        self.assertEqual(first, second)
        self.assertEqual(self.app.pc.system_info.call_count, 1)

    def test_data_panels(self) -> None:
        self.assertEqual(self.bridge.get_tasks()["recent"][0]["status"], "done")
        mem = self.bridge.get_memory_stats()
        self.assertEqual(mem["total"], 3)
        self.assertEqual(mem["conversations"], 42)
        self.assertEqual(mem["recent"][0]["key"], "note_1")
        cal = self.bridge.get_calendar()
        self.assertEqual(cal["events"][0]["title"], "Standup")
        self.assertEqual(cal["notes"][0]["title"], "Quick note")
        agents = self.bridge.get_agents()
        self.assertEqual(agents["agents"][0]["key"], "coding")
        feed = self.bridge.get_feed()
        self.assertTrue(any(i["title"] == "Reminder" for i in feed["items"]))
        conv = self.bridge.get_conversations()
        self.assertEqual(len(conv["conversations"]), 2)

    def test_toggle_mic_and_mode(self) -> None:
        self.assertFalse(self.bridge.toggle_mic()["mic"])
        self.assertIn("serious", self.bridge.set_mode("serious")["reply"])

    def test_events_and_confirmation(self) -> None:
        events = self.bridge.get_events()
        self.assertEqual(events[0]["type"], "log")
        self.assertTrue(self.bridge.resolve_confirmation("abc", True)["ok"])


class HudFileTests(unittest.TestCase):
    def test_hud_exists_and_self_contained(self) -> None:
        self.assertTrue(HUD_PATH.exists())
        html = hud_html()
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)
        self.assertNotIn("<script src", html)
        self.assertNotIn("<link", html)

    def test_hud_has_three_screens_and_bridge_calls(self) -> None:
        html = hud_html()
        for marker in ("Command Center", "AI COMMAND LAYER", "AI OPERATING SYSTEM",
                       "TALK TO JARVIS", "LIVE INTELLIGENCE FEED", "MISSION TIMELINE",
                       "TRUST &amp; GOVERNANCE", "COMMAND TERMINAL",
                       "get_status", "process_command", "get_system_stats",
                       "toggle_mic", "resolve_confirmation"):
            self.assertIn(marker, html, marker)

    def test_hud_no_fake_demo_facts(self) -> None:
        html = hud_html()
        for fake in ("Bhimber", "28°C", "Acme", "3,380", "98%", "Q2 Roadmap"):
            self.assertNotIn(fake, html, fake)


class SectionTests(unittest.TestCase):
    """Every sidebar item must open a real section panel (no dead buttons)."""

    SECTIONS = ("ai_core", "agents", "tasks", "calendar", "memory",
                "conversations", "knowledge_base", "tools", "workflows",
                "notifications")

    def setUp(self) -> None:
        self.app = mock_app()
        self.bridge = JarvisBridge(self.app)

    def test_every_section_returns_real_rows(self) -> None:
        for name in self.SECTIONS:
            data = self.bridge.get_section(name)
            self.assertTrue(data["ok"], name)
            self.assertEqual(data["section"], name)
            self.assertTrue(data["title"], name)
            self.assertIsInstance(data["rows"], list, name)
            for row in data["rows"]:
                self.assertIn("title", row, name)
                self.assertIn("detail", row, name)
                self.assertIn("meta", row, name)

    def test_section_content_comes_from_backend(self) -> None:
        agents = self.bridge.get_section("agents")
        self.assertTrue(any("Coding Agent" in r["title"] for r in agents["rows"]))
        tasks = self.bridge.get_section("tasks")
        self.assertTrue(any("research x" in r["title"] for r in tasks["rows"]))
        cal = self.bridge.get_section("calendar")
        self.assertTrue(any("Standup" in r["title"] for r in cal["rows"]))
        mem = self.bridge.get_section("memory")
        self.assertTrue(any("note_1" in r["title"] for r in mem["rows"]))
        conv = self.bridge.get_section("conversations")
        self.assertTrue(any("hello" in r["detail"] for r in conv["rows"]))
        tools = self.bridge.get_section("tools")
        self.assertTrue(any("files" in r["title"] for r in tools["rows"]))
        flow = self.bridge.get_section("workflows")
        self.assertTrue(any("not connected" in r["meta"] for r in flow["rows"]))

    def test_unknown_section_is_honest_error(self) -> None:
        data = self.bridge.get_section("nope")
        self.assertFalse(data["ok"])
        self.assertIn("Unknown section", data["error"])

    def test_hud_sidebar_items_all_wired(self) -> None:
        html = hud_html()
        for name in self.SECTIONS:
            if name == "notifications":
                continue  # bell button, not a sidebar item
            self.assertIn(f'data-section="{name}"', html, name)
        for marker in ("get_section", "openSection", "section-modal",
                       "Knowledge Base", "AI Core"):
            self.assertIn(marker, html, marker)
        # Sidebar must not fall back to fire-and-forget chat commands.
        self.assertNotIn('data-cmd="list agents"', html)
        self.assertNotIn('data-cmd="show my memory"', html)


class MainFlagTests(unittest.TestCase):
    def _load_main(self):
        spec = importlib.util.spec_from_file_location("jarvis_main", ROOT / "main.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_default_flags(self) -> None:
        args = self._load_main().parse_args([])
        self.assertFalse(args.tk)
        self.assertFalse(args.cli)
        self.assertFalse(args.check)

    def test_tk_cli_check_flags(self) -> None:
        main = self._load_main()
        self.assertTrue(main.parse_args(["--tk"]).tk)
        self.assertTrue(main.parse_args(["--cli"]).cli)
        self.assertTrue(main.parse_args(["--check"]).check)


if __name__ == "__main__":
    unittest.main()
