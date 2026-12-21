"""Core test suite for J.A.R.V.I.S. (run: py -m unittest discover -s tests -v)."""
from __future__ import annotations

import datetime
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jarvis.ai.brain import Brain  # noqa: E402
from jarvis.ai.intents import detect  # noqa: E402
from jarvis.calendar_manager import CalendarManager  # noqa: E402
from jarvis.config import Config  # noqa: E402
from jarvis.db import Database  # noqa: E402
from jarvis.market import MarketEngine  # noqa: E402
from jarvis.media import MediaAssistant  # noqa: E402
from jarvis.memory import MemoryManager  # noqa: E402
from jarvis.pc.operations import PCOperations  # noqa: E402
from jarvis.product import ProductHunter  # noqa: E402
from jarvis.security import SecurityManager  # noqa: E402
from jarvis.state import State  # noqa: E402
from jarvis.tasks import TaskEngine  # noqa: E402


class FakeOllama:
    def __init__(self, online: bool = False):
        self._online = online

    def available(self) -> bool:
        return self._online

    def list_models(self) -> list[str]:
        return ["qwen2.5:3b"] if self._online else []

    def resolve_model(self, preferred=None) -> str | None:
        return "qwen2.5:3b" if self._online else None

    def has_model(self, model: str) -> bool:
        return self._online

    def chat(self, messages, model=None) -> str:
        return "fake answer"

    def generate(self, prompt, model=None, system="") -> str:
        return "fake generation"


class BaseCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.db = Database(self.dir / "test.db")
        self.addCleanup(self.db.close)
        self.state = State()
        self.config = Config(self.dir / "config.json")
        self.brain = Brain(self.config, FakeOllama(False), self.state)


class IntentTests(unittest.TestCase):
    def test_open_app(self):
        result = detect("open notepad")
        self.assertEqual(result["intent"], "open_app")
        self.assertEqual(result["app"], "notepad")

    def test_open_folder(self):
        result = detect(r"open folder C:\Users")
        self.assertEqual(result["intent"], "open_folder")
        self.assertEqual(result["path"], r"C:\Users")

    def test_screenshot(self):
        self.assertEqual(detect("take a screenshot")["intent"], "screenshot")

    def test_paper_trade(self):
        result = detect("paper trade 2 BTC")
        self.assertEqual(result["intent"], "paper_trade")
        self.assertEqual(result["qty"], 2.0)
        self.assertEqual(result["symbol"], "BTC")

    def test_mode(self):
        self.assertEqual(detect("switch to serious mode")["mode"], "serious")
        self.assertEqual(detect("switch to pc operator mode")["mode"], "pc_operator")

    def test_web_search(self):
        result = detect("search the web python asyncio")
        self.assertEqual(result["intent"], "web_search")
        self.assertEqual(result["query"], "python asyncio")

    def test_remember(self):
        result = detect("remember my editor is VS Code")
        self.assertEqual(result["intent"], "remember")
        self.assertIn("editor", result["text"])

    def test_run_command(self):
        result = detect("run command systeminfo")
        self.assertEqual(result["intent"], "run_command")
        self.assertEqual(result["command"], "systeminfo")

    def test_conversation_fallback(self):
        self.assertEqual(detect("tell me a joke")["intent"], "conversation")

    def test_emergency_priority(self):
        self.assertEqual(detect("emergency stop")["intent"], "emergency_stop")


class ConfigTests(BaseCase):
    def test_set_save_reload(self):
        self.config.set("ai", "model", "qwen2.5:3b")
        self.assertTrue(self.config.save())
        reloaded = Config(self.dir / "config.json")
        self.assertEqual(reloaded.get("ai", "model"), "qwen2.5:3b")
        self.assertEqual(reloaded.get("general", "mode"), "assistant")


class MemoryTests(BaseCase):
    def setUp(self):
        super().setUp()
        self.memory = MemoryManager(self.db, self.state)

    def test_crud(self):
        mid = self.memory.remember("editor", "VS Code", category="preference")
        self.assertGreater(mid, 0)
        rows = self.memory.search("editor")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["value"], "VS Code")
        self.assertTrue(self.memory.update(mid, value="Neovim"))
        self.assertEqual(self.memory.all()[0]["value"], "Neovim")
        self.assertTrue(self.memory.forget(mid))
        self.assertEqual(self.memory.all(), [])

    def test_context_fallback_when_no_match(self):
        self.memory.remember("name", "Faizan")
        context = self.memory.context("something unrelated")
        self.assertIn("Faizan", context)


class SecurityTests(BaseCase):
    def setUp(self):
        super().setUp()
        self.security = SecurityManager(self.config, self.db, self.state)

    def test_classification(self):
        self.assertEqual(SecurityManager.classify("delete file"), "destructive")
        self.assertEqual(SecurityManager.classify("install package"), "software")
        self.assertEqual(SecurityManager.classify("screenshot"), "privacy")
        self.assertEqual(SecurityManager.classify("open notepad"), "safe")

    def test_headless_approval(self):
        self.state.headless_confirm = lambda title, details: True
        self.assertTrue(self.security.confirm("delete_file", "C:/x.txt"))

    def test_headless_denial(self):
        self.state.headless_confirm = lambda title, details: False
        self.assertFalse(self.security.confirm("delete_file", "C:/x.txt"))

    def test_no_ui_defaults_to_deny(self):
        self.assertFalse(self.state.request_confirmation("Test", "details", timeout=0.1))

    def test_path_blocked(self):
        blocked = self.config.get("security", "blocked_paths")[0]
        ok, _reason = self.security.path_allowed(str(Path(blocked) / "x.txt"))
        self.assertFalse(ok)

    def test_allowlist(self):
        self.assertTrue(self.security.app_allowed("notepad.exe"))
        self.assertFalse(self.security.app_allowed("unknown_tool.exe"))


class BrainTests(BaseCase):
    def test_offline_response(self):
        text = self.brain.respond("who are you")
        self.assertIn("J.A.R.V.I.S.", text)

    def test_online_response(self):
        brain = Brain(self.config, FakeOllama(True), self.state)
        self.assertEqual(brain.respond("hello"), "fake answer")

    def test_heuristic_plan(self):
        plan = self.brain.plan("research the history of AI")
        self.assertGreaterEqual(len(plan), 3)
        self.assertEqual(plan[0]["tool"], "respond")
        self.assertIn("research", [step["tool"] for step in plan])

    def test_agent_pick(self):
        self.assertEqual(self.brain.pick_agent("analyze the stock market price"), "market_analyst")
        self.assertEqual(self.brain.pick_agent("write a python function"), "coding")

    def test_clarify(self):
        self.assertTrue(self.brain.clarify_needed("do it"))
        self.assertFalse(self.brain.clarify_needed("open notepad"))


class MarketTests(BaseCase):
    def setUp(self):
        super().setUp()
        self.market = MarketEngine(self.config, self.db, self.state)
        self.market.fetch_history = lambda symbol, days=180: (
            [100 + i * 0.5 + (i % 7) for i in range(120)], "unit-test synthetic data"
        )

    def test_sma(self):
        sma = MarketEngine.sma([1, 2, 3, 4], 2)
        self.assertIsNone(sma[0])
        self.assertEqual(sma[1], 1.5)
        self.assertEqual(sma[3], 3.5)

    def test_rsi_bounds(self):
        values = [float(i % 10) for i in range(60)]
        rsi = MarketEngine.rsi(values, 14)
        for value in rsi:
            if value is not None:
                self.assertGreaterEqual(value, 0)
                self.assertLessEqual(value, 100)

    def test_analyze(self):
        report = self.market.analyze("TEST")
        self.assertIn("Symbol: TEST", report)
        self.assertIn("SMA(20)", report)

    def test_backtest(self):
        result = self.market.backtest("TEST")
        for key in ("symbol", "ending_equity", "return_pct", "trades"):
            self.assertIn(key, result)

    def test_paper_trade(self):
        message = self.market.paper_trade("TEST", "buy", 2)
        self.assertIn("PAPER", message)
        journal = self.market.journal()
        self.assertEqual(len(journal), 1)
        self.assertIn("PAPER TRADE ONLY", journal[0]["note"])

    def test_symbol_extraction(self):
        self.assertEqual(MarketEngine.extract_symbol("price of bitcoin"), "BTC-USD")
        self.assertEqual(MarketEngine.extract_symbol("Analyze AAPL"), "AAPL")


class CalendarTests(BaseCase):
    def setUp(self):
        super().setUp()
        self.calendar = CalendarManager(self.db, self.state, self.brain)

    def tearDown(self):
        self.calendar._running = False

    def test_event_lifecycle(self):
        start = datetime.datetime.now() + datetime.timedelta(minutes=5)
        eid = self.calendar.add_event("Test event", start, reminder_minutes=1)
        self.assertGreater(eid, 0)
        events = self.calendar.events(upcoming_only=True)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["title"], "Test event")
        ics = self.dir / "calendar.ics"
        output = self.calendar.export_ics(str(ics))
        self.assertIn("exported", output.lower())
        self.assertIn("BEGIN:VEVENT", ics.read_text(encoding="utf-8"))
        self.assertTrue(self.calendar.delete_event(eid))

    def test_note_and_agenda_offline(self):
        nid = self.calendar.add_note("Standup", notes="discussed bugs")
        self.assertGreater(nid, 0)
        result = self.calendar.meeting_assist("agenda for sprint planning")
        self.assertIn("Agenda", result)


class PCTests(BaseCase):
    def setUp(self):
        super().setUp()
        self.security = SecurityManager(self.config, self.db, self.state)
        self.pc = PCOperations(self.config, self.db, self.state, self.security)

    def test_system_info(self):
        info = self.pc.system_info()
        for key in ("os", "cpu_percent", "ram_percent", "disk_percent", "disk_total_gb", "process_count"):
            self.assertIn(key, info)
        self.assertGreater(info["disk_total_gb"], 0)

    def test_processes(self):
        procs = self.pc.processes(5)
        self.assertLessEqual(len(procs), 5)
        if procs:
            self.assertIn("name", procs[0])

    def test_command_allowlist(self):
        self.assertTrue(self.security.command_allowed("systeminfo"))
        self.assertFalse(self.security.command_allowed("systeminfo | findstr x"))
        self.assertFalse(self.security.command_allowed("del /f something"))

    def test_find_files_in_temp(self):
        target = self.dir / "needle_jarvis_test.txt"
        target.write_text("hello", encoding="utf-8")
        found = self.pc.find_files("needle_jarvis", roots=[str(self.dir)])
        self.assertIn(str(target), found)

    def test_create_and_read_file(self):
        folder = self.dir / "jarvis_demo"
        self.assertIn("ready", self.pc.create_folder(str(folder)).lower())
        file = folder / "note.txt"
        file.write_text("JARVIS data", encoding="utf-8")
        self.assertIn("JARVIS data", self.pc.read_file(str(file)))

    def test_delete_requires_confirmation(self):
        target = self.dir / "delete_me.txt"
        target.write_text("x", encoding="utf-8")
        self.state.headless_confirm = lambda title, details: False
        result = self.pc.delete_path(str(target))
        self.assertIn("cancelled", result.lower())
        self.assertTrue(target.exists())


class TaskEngineTests(BaseCase):
    def test_emergency_blocks_tasks(self):
        engine = TaskEngine(self.db, self.state, self.brain, {"config": self.config},
                            lambda intent: "noop")
        self.state.emergency_stop = True
        result = engine.start("do something complex")
        self.assertIn("Emergency stop", result)

    def test_clarification(self):
        engine = TaskEngine(self.db, self.state, self.brain, {"config": self.config},
                            lambda intent: "noop")
        result = engine.start("do it")
        self.assertIn("specify", result.lower())


class ProductMediaTests(BaseCase):
    def test_profit_estimate(self):
        est = ProductHunter.estimate("cost 5 price 20 qty 100")
        self.assertEqual(est["unit_cost"], 5.0)
        self.assertEqual(est["gross_margin"], 15.0)
        self.assertEqual(est["gross_profit"], 1500.0)
        self.assertEqual(est["roi_pct"], 300.0)

    def test_default_estimate_is_labelled(self):
        hunter = ProductHunter(research=None, brain=self.brain)  # type: ignore[arg-type]
        text = hunter.quick_calc("a widget")
        self.assertIn("Estimate", text)
        self.assertIn("Excludes", text)

    def test_media_capabilities(self):
        media = MediaAssistant(self.config, self.db, self.state)
        caps = media.capabilities()
        self.assertIn("FFmpeg", caps)
        self.assertIn("Pillow", caps)

    def test_object_removal_is_honest(self):
        media = MediaAssistant(self.config, self.db, self.state)
        result = media.object_remove("x.png", 0, 0, 5)
        self.assertIn("Unavailable", result)


if __name__ == "__main__":
    unittest.main(verbosity=2)
