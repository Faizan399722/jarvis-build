"""The AI brain: persona, reasoning, planning, agent selection, and graceful offline mode.

Routing order for a conversational reply:
  1. instant local answers for trivial facts (time/date) — no round-trip
  2. configured cloud API models (primary, then fallbacks, streamed)
  3. local Ollama model
  4. offline rules engine
Deterministic PC/system commands never reach here at all: app.py routes
them straight to their handlers.
"""
from __future__ import annotations

import datetime
import json
import re
from typing import Any, Callable

from ..config import Config
from ..state import State
from .api_client import ApiClient, ApiError, provider_status
from .intents import detect
from .ollama_client import OllamaClient

MODE_DESCRIPTIONS = {
    "assistant": "Everyday assistance: Q&A, voice conversation, reminders and simple tasks.",
    "serious": "Deep research: multi-step investigation, source collection, fact-checking and detailed reports.",
    "pc_operator": "Computer control: applications, files, approved automation and task execution.",
}

AGENT_KEYWORDS = {
    "research": ("research", "investigate", "source", "verify", "report", "web"),
    "market_analyst": ("stock", "crypto", "market", "price", "trading", "chart", "rsi", "sma"),
    "product_hunter": ("product", "opportunity", "supplier", "competitor", "niche", "trend"),
    "marketing": ("marketing", "advert", "campaign", "social media", "copy", "audience"),
    "media": ("video", "image", "thumbnail", "audio", "subtitle", "edit media", "crop"),
    "meeting": ("meeting", "agenda", "notes", "summary", "calendar", "event"),
    "coding": ("code", "bug", "python", "script", "debug", "function", "program"),
}


class Brain:
    def __init__(self, config: Config, ollama: OllamaClient, state: State,
                 api_client: ApiClient | None = None):
        self.config = config
        self.ollama = ollama
        self.state = state
        self.api = api_client or ApiClient(config)
        self._offline_reason = ""
        self.last_brain = ""  # e.g. "api:openrouter", "ollama", "offline-rules"

    # ---------- status ----------
    @property
    def api_configured(self) -> bool:
        return self.api.configured()

    @property
    def online(self) -> bool:
        # API-configured counts as online without touching Ollama at all.
        return self.api_configured or self.ollama.available()

    def active_brain(self) -> dict[str, Any]:
        """Which brain will actually answer right now (honest, key-free)."""
        primary = self.api.primary()
        if primary is not None:
            return {"kind": "api", "provider": primary.provider,
                    "label": primary.label, "model": primary.model,
                    "key_hint": primary.public()["key_hint"]}
        model = self.ollama.resolve_model()
        if model:
            return {"kind": "ollama", "provider": "ollama",
                    "label": "Ollama (local)", "model": model, "key_hint": ""}
        return {"kind": "offline", "provider": "offline",
                "label": "Offline rules", "model": "", "key_hint": ""}

    def status(self) -> dict[str, Any]:
        active = self.active_brain()
        online = active["kind"] != "offline"
        ollama_models = self.ollama.list_models()
        self.state.ai_status = "online" if online else "offline-rules"
        self.state.model = active["model"]
        return {
            "online": online,
            "model": active["model"],
            "models": ollama_models,
            "mode": self.state.mode,
            "fallback": str(self.config.get("ai", "fallback_model", "qwen2.5:0.5b")) in ollama_models,
            # Which brain is really active + what is attached (masked keys).
            "brain": active,
            "brain_kind": active["kind"],
            "provider": active["provider"],
            "provider_label": active["label"],
            "api_configured": self.api_configured,
            "api_providers": provider_status(self.config),
            "ollama_online": bool(ollama_models),
            "ollama_model": self.ollama.resolve_model() or "",
        }

    # ---------- prompting ----------
    def system_prompt(self, memory_context: str = "") -> str:
        mode = self.state.mode
        active = self.active_brain()
        if active["kind"] == "api":
            runtime = (f"You run on the user's own PC, thinking via the "
                       f"{active['label']} API model {active['model']}.")
        elif active["kind"] == "ollama":
            runtime = "You run on the user's own PC using a local Ollama model."
        else:
            runtime = "You run on the user's own PC in offline rules mode."
        return (
            "You are J.A.R.V.I.S. (Just A Rather Very Intelligent System), a precise, "
            f"calm and capable AI desktop assistant. {runtime} "
            "Be concise but thorough. Explain what you do.\n"
            f"Current operating mode: {mode}. {MODE_DESCRIPTIONS.get(mode, '')}\n"
            "Rules:\n"
            "- Never fabricate sources, prices, quotes or facts. If unsure, say so.\n"
            "- Clearly label estimates, delayed/historical data and assumptions.\n"
            "- Ask for clarification when a request is ambiguous or destructive.\n"
            "- Prefer actionable steps the local tools can actually perform.\n"
            "- When planning, output valid JSON only if explicitly asked for JSON.\n"
            f"Stored user memory:\n{memory_context}\n"
            f"Current date: {datetime.date.today().isoformat()}"
        )

    def _messages(self, text: str, memory_context: str, history: list[dict[str, str]]) -> list[dict[str, str]]:
        messages = [{"role": "system", "content": self.system_prompt(memory_context)}]
        for item in history[-int(self.config.get("ai", "context_messages", 8)):]:
            messages.append({"role": item["role"], "content": item["content"]})
        messages.append({"role": "user", "content": text})
        return messages

    # ---------- response ----------
    @staticmethod
    def _fast_local(text: str) -> str:
        """Instant answers for trivial facts — never worth an LLM round-trip."""
        low = text.lower().strip().rstrip("?.! ")
        if low in ("what time is it", "what is the time", "current time", "time",
                   "what's the time", "tell me the time"):
            return f"Local time is {datetime.datetime.now():%I:%M %p}."
        if low in ("what is the date", "what's the date", "today's date",
                   "what day is it", "current date", "date"):
            return f"Today's date is {datetime.date.today():%A, %B %d, %Y}."
        return ""

    def respond(self, text: str, memory_context: str = "",
                history: list[dict[str, str]] | None = None) -> str:
        return self.respond_stream(text, memory_context, history, on_token=None)

    def respond_stream(self, text: str, memory_context: str = "",
                       history: list[dict[str, str]] | None = None,
                       on_token: Callable[[str], None] | None = None) -> str:
        """Answer, streaming tokens to ``on_token`` when the brain supports it.

        Order: fast local fact → API models (primary + fallbacks) → Ollama
        → offline rules. A failure before any token falls through quietly;
        the user always gets an answer from *some* brain.
        """
        fast = self._fast_local(text)
        if fast:
            self.last_brain = "local-fast"
            if on_token:
                on_token(fast)
            return fast
        messages = self._messages(text, memory_context, history or [])
        emitted = {"any": False}

        def tracking(token: str) -> None:
            emitted["any"] = True
            if on_token:
                on_token(token)

        # 1) Cloud API models.
        if self.api_configured:
            try:
                result = self.api.chat(messages, on_token=tracking if on_token else None)
                if result.text:
                    self.last_brain = f"api:{result.provider}"
                    return result.text
            except ApiError as exc:
                self._offline_reason = str(exc)
                self.state.emit("log", level="warning",
                                message=f"API brain failed, falling back: {exc}")
                if emitted["any"]:
                    return ""  # partial reply already shown; do not duplicate
        # 2) Local Ollama.
        if self.ollama.available():
            try:
                if on_token and hasattr(self.ollama, "chat_stream"):
                    answer = self.ollama.chat_stream(messages, tracking)
                else:
                    answer = self.ollama.chat(messages)
                    if answer and on_token and not emitted["any"]:
                        on_token(answer)
                if answer:
                    self.last_brain = "ollama"
                    return answer
            except Exception as exc:  # noqa: BLE001
                self._offline_reason = str(exc)
                self.state.emit("log", level="warning",
                                message=f"Ollama error, using local rules: {exc}")
                if emitted["any"]:
                    return ""
        # 3) Offline rules.
        self.last_brain = "offline-rules"
        answer = self._local_response(text)
        if on_token and not emitted["any"]:
            on_token(answer)
        return answer

    def _generate(self, prompt: str, system: str = "") -> str:
        """Single-shot generation via API → Ollama. Raises if neither works."""
        messages = ([{"role": "system", "content": system}] if system else []) + [
            {"role": "user", "content": prompt}]
        if self.api_configured:
            try:
                return self.api.chat(messages).text
            except ApiError as exc:
                self.state.emit("log", level="warning",
                                message=f"API brain failed, falling back: {exc}")
        return self.ollama.generate(prompt, system=system)

    def _local_response(self, text: str) -> str:
        low = text.lower().strip()
        if any(w in low for w in ("who are you", "what are you", "introduce yourself")):
            return (
                "I am J.A.R.V.I.S. — Just A Rather Very Intelligent System. "
                "A local-first desktop assistant running on this PC. "
                "I can monitor your system, control approved applications, remember preferences, "
                "research the web, manage files, and coordinate specialist agents. "
                "I'm currently in offline rules mode; attach an API model key in Settings or install Ollama with a Qwen 2.5 model for full conversational intelligence."
            )
        if any(w in low for w in ("what can you do", "help", "capabilities")):
            return (
                "Available now (offline): system status, open apps/folders/files, find files, create folders, "
                "read files, screenshots, OCR, reminders, notes, safe terminal commands, web search, "
                "research, market lookups, paper trading, media and marketing assistance, memory, "
                "and seven specialist agents. Voice and deeper reasoning activate when their optional "
                "dependencies and models are installed."
            )
        if "time" in low and ("what" in low or "current" in low):
            return f"Local time is {datetime.datetime.now():%I:%M %p}."
        if "date" in low and ("what" in low or "today" in low):
            return f"Today's date is {datetime.date.today():%A, %B %d, %Y}."
        if "offline" in low or "ollama" in low:
            return (
                "No API model is attached and Ollama is not reachable. Add a free API key "
                "in Settings (OpenRouter, Gemini or Groq), or start Ollama and run "
                "`ollama pull qwen2.5:3b`. I keep working in offline rules mode meanwhile."
            )
        return (
            f"I received: \"{text}\". I'm in offline rules mode, so I can execute direct commands "
            "but cannot generate a free-form answer yet. Try a command like 'system status', "
            "'open notepad', 'remind me ...', 'search the web ...', or ask 'what can you do?'. "
            "Attach an API model in Settings or connect Ollama for full reasoning."
        )

    # ---------- planning ----------
    def plan(self, task: str, max_steps: int = 8) -> list[dict[str, Any]]:
        """Create an executable plan. Uses the LLM when available, heuristics otherwise."""
        if self.online:
            try:
                prompt = (
                    "Create a short step-by-step plan for this task. "
                    "Return ONLY a JSON array of objects with keys: step (short instruction), "
                    "tool (one of: pc, research, market, media, marketing, calendar, memory, agent, respond), "
                    "agent (optional agent key). No markdown.\n\n"
                    f"Task: {task}"
                )
                raw = self._generate(prompt, system=self.system_prompt(""))
                steps = self._parse_plan(raw)
                if steps:
                    return steps[:max_steps]
            except Exception as exc:  # noqa: BLE001
                self.state.emit("log", level="warning", message=f"Planning fell back to rules: {exc}")
        return self._heuristic_plan(task, max_steps)

    @staticmethod
    def _parse_plan(raw: str) -> list[dict[str, Any]]:
        try:
            match = re.search(r"\[.*\]", raw, re.DOTALL)
            if not match:
                return []
            data = json.loads(match.group(0))
            if not isinstance(data, list):
                return []
            clean = []
            for item in data:
                if not isinstance(item, dict):
                    continue
                clean.append({
                    "step": str(item.get("step", "")).strip(),
                    "tool": str(item.get("tool", "respond")).strip(),
                    "agent": str(item.get("agent", "")).strip(),
                    "status": "pending",
                })
            return [c for c in clean if c["step"]]
        except Exception:  # noqa: BLE001
            return []

    def _heuristic_plan(self, task: str, max_steps: int) -> list[dict[str, Any]]:
        intent = detect(task)
        name = intent["intent"]
        agent = self.pick_agent(task)
        plan_map: dict[str, list[tuple[str, str, str]]] = {
            "research": [
                ("Clarify research objective and scope", "respond", ""),
                ("Search the web and collect sources", "research", "research"),
                ("Verify and summarize findings", "agent", "research"),
                ("Deliver the research report", "respond", ""),
            ],
            "web_search": [
                ("Search the web for the query", "research", "research"),
                ("Summarize collected sources", "respond", ""),
            ],
            "market_analysis": [
                ("Fetch historical market data (labelled delayed/historical)", "market", "market_analyst"),
                ("Compute technical indicators and risk notes", "market", "market_analyst"),
                ("Present analysis with disclaimers", "respond", ""),
            ],
            "product_research": [
                ("Research product trends and competitors", "research", "product_hunter"),
                ("Identify gaps and estimate costs/profit (labelled estimates)", "agent", "product_hunter"),
                ("Write opportunity report", "respond", ""),
            ],
            "marketing": [
                ("Research audience and competitors", "research", "marketing"),
                ("Draft marketing strategy and copy", "agent", "marketing"),
                ("Present deliverables", "respond", ""),
            ],
            "media_edit": [
                ("Validate required dependency and input file", "media", "media"),
                ("Perform requested media operation", "media", "media"),
                ("Report output path", "respond", ""),
            ],
            "system_status": [("Collect CPU, RAM, disk and GPU telemetry", "pc", "")],
            "screenshot": [("Capture a screenshot to the screenshots folder", "pc", "")],
            "ocr_screen": [("Capture the screen", "pc", ""), ("Run OCR on the image", "pc", "")],
        }
        raw = plan_map.get(name, [
            ("Understand the objective", "respond", ""),
            (f"Assign to {agent} specialist", "agent", agent),
            ("Execute permitted steps with confirmations", "pc", ""),
            ("Verify the result and report", "respond", ""),
        ])
        return [{"step": s, "tool": tool, "agent": a, "status": "pending"} for s, tool, a in raw[:max_steps]]

    def pick_agent(self, task: str) -> str:
        low = task.lower()
        best, score = "", 0
        for key, words in AGENT_KEYWORDS.items():
            hits = sum(1 for w in words if w in low)
            if hits > score:
                best, score = key, hits
        return best or "research"

    def clarify_needed(self, task: str) -> str:
        low = task.lower().strip()
        if low in ("it", "that", "do it", "this", "continue") or len(low) < 4:
            return "Could you specify what you'd like me to do?"
        if "it" in low and not any(k in low for k in ("open", "find", "delete", "run", "search")):
            return "What does 'it' refer to?"
        return ""

    def explain(self, step: str) -> str:
        if self.online:
            try:
                return self._generate(
                    f"In one sentence, explain what this step does and why it is safe: {step}",
                    system=self.system_prompt(""),
                )
            except Exception:  # noqa: BLE001
                pass
        return f"Executing '{step}' using only permitted tools; destructive steps require your approval."
