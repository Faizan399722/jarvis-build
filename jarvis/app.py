"""Central controller that wires every module into one shared application state."""
from __future__ import annotations

import datetime
import re
import time
from typing import Any

from .agents.manager import AgentManager
from .ai.brain import Brain
from .ai.intents import detect
from .ai.ollama_client import OllamaClient
from .calendar_manager import CalendarManager
from .communication import Communication
from .config import Config
from .db import Database
from .market import MarketEngine
from .marketing import MarketingAssistant
from .media import MediaAssistant
from .memory import MemoryManager
from .messaging import Messaging
from .pc.operations import PCOperations
from .product import ProductHunter
from .research import ResearchEngine
from .security import SecurityManager
from .self_improve import SelfImprovement
from .state import State
from .tasks import TaskEngine
from .voice.stt import VoiceListener
from .voice.tts import TextToSpeech


class JarvisApp:
    COMPLEX_INTENTS = {
        "research", "web_search", "market_analysis", "product_research",
        "marketing", "media_edit", "meeting_notes",
    }

    def __init__(self, config: Config | None = None):
        self.config = config or Config()
        self.state = State()
        self.state.mode = str(self.config.get("general", "mode", "assistant"))
        self.db = Database()
        self.security = SecurityManager(self.config, self.db, self.state)
        self.memory = MemoryManager(self.db, self.state)
        self.ollama = OllamaClient(self.config)
        self.brain = Brain(self.config, self.ollama, self.state)
        self.pc = PCOperations(self.config, self.db, self.state, self.security)
        self.tts = TextToSpeech(self.config, self.state)
        self.voice = VoiceListener(self.config, self.state, self.handle_voice_text)
        self.research = ResearchEngine(self.config, self.db, self.state, self.brain)
        self.market = MarketEngine(self.config, self.db, self.state)
        self.product = ProductHunter(self.research, self.brain)
        self.marketing = MarketingAssistant(self.brain, self.research)
        self.calendar = CalendarManager(self.db, self.state, self.brain)
        self.communication = Communication(self.config, self.db, self.state, self.security, self.brain)
        # Free messaging to Faizan's own phone. Telegram polling starts
        # only when enabled + token set; otherwise zero network activity.
        self.messaging = Messaging(
            self.config, self.state, self.db,
            process_fn=lambda text, source="telegram": self.process(text, source=source),
            voice_fn=self.tts.synthesize)
        self.communication.messaging = self.messaging
        self.messaging.start()
        self.self_improve = SelfImprovement(self.db, self.state, self.security)
        self.media = MediaAssistant(self.config, self.db, self.state)

        context: dict[str, Any] = {
            "config": self.config, "db": self.db, "state": self.state,
            "brain": self.brain, "research": self.research, "market": self.market,
            "product": self.product, "marketing": self.marketing, "media": self.media,
            "calendar": self.calendar, "memory": self.memory, "security": self.security,
            "self_improve": self.self_improve, "pc": self.pc,
        }
        self.agents = AgentManager(context)
        self.tasks = TaskEngine(self.db, self.state, self.brain, context, self.execute_intent)
        self.state.subscribe(self._on_event)
        self.state.emit("log", level="info", message="J.A.R.V.I.S. core initialized")

    # ---------- events ----------
    def _on_event(self, event: dict[str, Any]) -> None:
        if event["type"] == "log":
            self.db.log(
                str(event.get("level", "info")), "event", str(event.get("message", "")), approved=True
            )
        elif event["type"] == "notification":
            # Reminders/alerts also go to enabled phone channels (once,
            # in a thread so the calendar loop never blocks on network).
            # No channel configured = PC notification only, as before.
            messaging = getattr(self, "messaging", None)
            if messaging is not None and messaging.any_enabled():
                import threading
                threading.Thread(
                    target=messaging.notify,
                    args=(str(event.get("title", "J.A.R.V.I.S.")),
                          str(event.get("message", ""))),
                    daemon=True, name="jarvis-notify-fanout").start()
        elif event["type"] == "task_result":
            result = str(event.get("result", ""))
            self.state.add_history(str(event.get("task", "")), result, source="task")
            self.speak(result)

    # ---------- public API ----------
    def status(self) -> dict[str, Any]:
        ai = self.brain.status()
        ai.update({
            "voice": self.tts.available,
            "voice_backend": getattr(self.tts, "backend", ""),
            "elevenlabs": self.tts.elevenlabs_status()
            if hasattr(self.tts, "elevenlabs_status") else {"linked": False},
            "stt": self.voice.available,
            "stt_diagnosis": self.voice.diagnose(),
            "ffmpeg": self.media.ffmpeg is not None,
            "mic": self.state.mic_enabled,
            "mode": self.state.mode,
            "messaging": self.messaging.channel_status(),
        })
        return ai

    def speak(self, text: str) -> None:
        self.tts.speak(text)

    def process(self, text: str, source: str = "text", preferred_agent: str = "",
                on_token=None) -> str:
        """Run one command. Deterministic intents execute instantly with no
        LLM round-trip; conversation streams tokens to ``on_token`` if given."""
        text = (text or "").strip()
        if not text:
            return "Please provide a command."
        intent = detect(text)
        self.memory.add_conversation("user", text, source)
        self.state.emit("log", level="info", message=f"Command [{source}]: {text}")

        if intent["intent"] in self.COMPLEX_INTENTS:
            reply = self.tasks.start(text, preferred_agent=preferred_agent, async_=True)
            self.state.add_history(text, reply, source=source)
            self.speak(reply)
            return reply

        # History is only needed for free-form conversation — fetching it for
        # every "open notepad" was pure latency.
        history = []
        if intent["intent"] == "conversation":
            history = [
                {"role": c["role"], "content": c["content"]}
                for c in self.memory.recent_conversation(6)
            ]
        reply = self.execute_intent(intent, history=history, on_token=on_token)
        self.state.add_history(text, reply, source=source)
        self.memory.add_conversation("assistant", reply, source)
        self.speak(reply)
        return reply

    def handle_voice_text(self, text: str) -> None:
        if text == "__WAKE__":
            self.speak("Yes, I'm listening.")
            self.state.emit("log", level="info", message="Wake word detected")
        elif text == "__STOP_SPEAKING__":
            self.tts.stop()
        else:
            self.process(text, source="voice")

    def toggle_mic(self) -> bool:
        if self.state.mic_enabled:
            self.voice.stop()
            return False
        ok = self.voice.start()
        return ok

    def set_mode(self, mode: str) -> str:
        if mode not in ("assistant", "serious", "pc_operator"):
            return "Unknown mode. Choose assistant, serious, or pc_operator."
        self.state.mode = mode
        self.config.set("general", "mode", mode)
        self.config.save()
        self.state.emit("log", level="info", message=f"Mode changed to {mode}")
        return f"Mode set to {mode}."

    # ---------- intent execution ----------
    def execute_intent(self, intent: dict[str, Any], history: list[dict[str, str]] | None = None,
                       on_token=None) -> str:
        name = intent["intent"]
        handlers = {
            "system_status": lambda: self._status_text(),
            "open_app": lambda: self.pc.open_app(intent.get("app", "")),
            "open_folder": lambda: self.pc.open_path(intent.get("path", "")),
            "open_file": lambda: self.pc.open_path(intent.get("path", "")),
            "find_file": lambda: self._list_result(self.pc.find_files(intent.get("query", ""))),
            "create_folder": lambda: self.pc.create_folder(intent.get("path", "")),
            "delete_file": lambda: self.pc.delete_path(intent.get("path", "")),
            "read_file": lambda: self.pc.read_file(intent.get("path", "")),
            "screenshot": lambda: self.pc.screenshot(),
            "ocr_screen": lambda: self.pc.ocr_screen(),
            "reminder": lambda: self._reminder(intent.get("text", "")),
            "note": lambda: self._note(intent.get("text", "")),
            "market_price": lambda: self.market.analyze(intent.get("symbol", "BTC-USD")),
            "market_analysis": lambda: self.market.analyze(intent.get("symbol", "BTC-USD")),
            "paper_trade": lambda: self.market.paper_trade(intent.get("symbol", "BTC-USD"), "buy", intent.get("qty", 1)),
            "run_command": lambda: self.pc.run_command(intent.get("command", "")),
            "mouse_click": lambda: self.pc.click(int(intent.get("x", 0)), int(intent.get("y", 0))),
            "type_text": lambda: self.pc.type_text(intent.get("text", "")),
            "set_mode": lambda: self.set_mode(intent.get("mode", "assistant")),
            "remember": lambda: self._remember(intent.get("text", "")),
            "forget": lambda: self._forget(intent.get("text", "")),
            "list_memory": lambda: self._memory_text(),
            "list_agents": lambda: self._agents_text(),
            "delegate": lambda: self._delegate(intent),
            "help": lambda: self._help_text(),
            "toggle_mic": lambda: "Microphone enabled." if self.toggle_mic() else "Microphone disabled or unavailable.",
            "stop_speaking": lambda: self._stop_speaking(),
            "emergency_stop": lambda: self._emergency(),
            "cancel_task": lambda: self.tasks.cancel(),
            "product_research": lambda: self.product.opportunity_report(intent.get("text", "new product")),
            "marketing": lambda: self.marketing.generate(intent.get("text", "new product")),
            "media_edit": lambda: self.media.assist(intent.get("text", "")),
            "web_search": lambda: self._search_text(intent.get("query", "")),
            "research": lambda: self.research.report(intent.get("topic", "")),
            "meeting_notes": lambda: self.calendar.meeting_assist(intent.get("raw", "meeting notes")),
            "send_whatsapp": lambda: self._send_channel("whatsapp", intent.get("text", "")),
            "send_telegram": lambda: self._send_channel("telegram", intent.get("text", "")),
            "send_ntfy": lambda: self._send_channel("ntfy", intent.get("text", "")),
        }
        handler = handlers.get(name)
        if handler:
            try:
                return handler()
            except Exception as exc:  # noqa: BLE001
                self.state.emit("log", level="error", message=f"Handler {name} failed: {exc}")
                return f"Could not complete '{name}': {exc}"
        raw = intent.get("raw", "")
        return self.brain.respond_stream(
            raw, memory_context=self.memory.context(raw),
            history=history or [], on_token=on_token)

    # ---------- helpers ----------
    def _status_text(self) -> str:
        info = self.pc.system_info()
        active = self.brain.active_brain()
        gpu = info.get("gpu", "not detected")
        return (
            f"System status — {info.get('os', 'unknown')}\n"
            f"CPU: {info.get('cpu_percent', 0)}% ({info.get('cpu_cores', '?')} threads)\n"
            f"RAM: {info.get('ram_percent', 0)}% ({info.get('ram_used_gb', '?')}/{info.get('ram_total_gb', '?')} GB)\n"
            f"Disk: {info.get('disk_percent', 0)}% ({info.get('disk_free_gb', '?')} GB free)\n"
            f"GPU: {str(gpu)[:200]}\n"
            f"Processes: {info.get('process_count', '?')}\n"
            f"AI: {'online' if active['kind'] != 'offline' else 'offline-rules'} "
            f"| brain: {active['label']} | model: {active['model'] or 'none'}\n"
            f"Mode: {self.state.mode}"
        )

    @staticmethod
    def _list_result(items: list[str]) -> str:
        if not items:
            return "No matching files found."
        return "Found:\n" + "\n".join(f"- {p}" for p in items[:25])

    def _reminder(self, text: str) -> str:
        delay = 10
        m = re.search(r"in\s+(\d+)\s*(minute|hour|second)s?", text, re.I)
        if m:
            amount = int(m.group(1))
            unit = m.group(2).lower()
            delay = amount * (3600 if unit == "hour" else 1 if unit == "second" else 60)
            text = re.sub(r"in\s+\d+\s*(minute|hour|second)s?", "", text, flags=re.I).strip()
        start = datetime.datetime.now() + datetime.timedelta(seconds=delay)
        eid = self.calendar.add_event(text or "Reminder", start, reminder_minutes=0)
        return f"Reminder #{eid} set for {start:%I:%M %p}: {text or 'Reminder'}"

    def _note(self, text: str) -> str:
        if not text:
            return "Nothing to note."
        self.calendar.add_note("Quick note", notes=text)
        self.memory.remember("note_" + str(int(time.time())), text, category="note")
        return f"Note saved: {text}"

    def _remember(self, text: str) -> str:
        if not text:
            return "Nothing to remember."
        key, value = (text.split(" is ", 1) + [text])[:2] if " is " in text else ("preference", text)
        self.memory.remember(key.strip(), value.strip(), category="preference")
        return f"Remembered: {key.strip()} = {value.strip()}"

    def _forget(self, text: str) -> str:
        rows = self.memory.search(text)
        if not rows:
            return f"No memory matching '{text}' found."
        for row in rows:
            self.memory.forget(int(row["id"]))
        return f"Removed {len(rows)} matching memory item(s)."

    def _memory_text(self) -> str:
        rows = self.memory.all()
        if not rows:
            return "Memory is empty."
        return "Stored memories:\n" + "\n".join(
            f"#{r['id']} [{r['category']}] {r['key']}: {r['value']}" for r in rows[:25]
        )

    def _agents_text(self) -> str:
        return "Specialist agents:\n" + "\n".join(
            f"- {a['name']} ({a['key']}): {a['role']}" for a in self.agents.list()
        )

    def _delegate(self, intent: dict[str, Any]) -> str:
        key = str(intent.get("agent", "")).lower()
        aliases = {"market": "market_analyst", "research": "research", "product": "product_hunter",
                   "marketing": "marketing", "media": "media", "meeting": "meeting", "coding": "coding"}
        key = aliases.get(key, key)
        return self.agents.run(intent.get("task", ""), preferred=key).output

    def _help_text(self) -> str:
        return (
            "J.A.R.V.I.S. commands (all local/offline-capable):\n"
            "• system status • open notepad • open folder <path> • find file <name>\n"
            "• create folder <path> • read file <path> • delete file <path> (confirmation)\n"
            "• take a screenshot • read text from screen • remind me in 10 minutes <task>\n"
            "• search the web <query> • research <topic> • price of bitcoin\n"
            "• analyze AAPL • paper trade 2 BTC • run command systeminfo\n"
            "• remember X is Y • show my memory • list agents • ask coding agent <task>\n"
            "• switch to serious mode • switch to pc operator mode • emergency stop\n"
            "whatsapp par bhejo: <message> - telegram par bhejo: <message> - phone par notification bhejo: <message> (free, setup in Settings)\n"
            "Voice: 'jarvis' wake word, 'stop listening', 'stop speaking' (needs Vosk model)."
        )

    def _search_text(self, query: str) -> str:
        hits = self.research.search(query)
        if not hits:
            return "Web search unavailable — no results retrieved. No sources will be invented."
        return f"Search results for '{query}':\n{self.research.sources_text(hits)}"

    def _send_channel(self, channel: str, text: str) -> str:
        text = (text or "").strip()
        if not text:
            return "Message khaali hai, Sir — kya bhejun?"
        result = self.messaging.send_channel(channel, text)
        label = {"whatsapp": "WhatsApp", "telegram": "Telegram",
                 "ntfy": "Phone notification"}.get(channel, channel)
        if result.get("ok"):
            return f"{label} par message bhej diya, Sir."
        return f"{label} par message nahi gaya: {result.get('error', 'unknown error')}"

    def _stop_speaking(self) -> str:
        self.tts.stop()
        return "Speech stopped."

    def _emergency(self) -> str:
        self.security.emergency_stop()
        return "EMERGENCY STOP: all autonomous actions halted."

    def shutdown(self) -> None:
        self.messaging.stop()
        self.voice.stop()
        self.tts.stop()
        self.db.close()
