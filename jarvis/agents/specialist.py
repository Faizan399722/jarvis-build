"""Seven specialist agents with distinct roles, tools and task history."""
from __future__ import annotations

from .base import AgentResult, BaseAgent


class ResearchAgent(BaseAgent):
    key = "research"
    name = "Research Agent"
    role = "Investigates topics, verifies information and produces sourced reports."
    instructions = "Collect real sources, never fabricate citations, flag uncertainty, and summarise clearly."
    tools = ["web_search", "source_collection", "summarization", "report_generation"]

    def run(self, task: str) -> AgentResult:
        self.log_activity(f"Researching: {task[:80]}", "running")
        research = self.context.get("research")
        if not research:
            return super().run(task)
        try:
            result = research.research(task)
            report = self.think(
                task,
                f"Collected sources:\n{result.get('sources_text', '(none)')}\n\nRaw findings:\n{result.get('raw', '')[:5000]}",
            )
            out = f"## Research Report\n\n{report}\n\n### Sources\n{result.get('sources_text', '(none found)')}"
            self.db.insert("agent_history", {"agent": self.key, "task": task, "output": out})
            self.log_activity("Research report delivered", "done")
            return AgentResult(self.key, task, out)
        except Exception as exc:  # noqa: BLE001
            self.log_activity("Research failed", "error")
            return AgentResult(self.key, task, f"Research failed: {exc}", ok=False, error=str(exc))


class MarketAnalyst(BaseAgent):
    key = "market_analyst"
    name = "Market Analyst"
    role = "Analyses stocks and crypto with historical data, indicators and risk notes."
    instructions = "Label all data as delayed/historical. Never claim real trades. Include disclaimers."
    tools = ["market_data", "sma", "rsi", "backtest", "paper_trading", "news_sentiment"]

    def run(self, task: str) -> AgentResult:
        self.log_activity(f"Analysing market task: {task[:80]}", "running")
        market = self.context.get("market")
        if not market:
            return super().run(task)
        symbol = market.extract_symbol(task)
        try:
            data = market.analyze(symbol)
            narrative = self.think(task, f"Computed indicators: {data}") if self.brain.online else "(AI narrative unavailable offline.)"
            out = f"## Market Analysis — {symbol}\n\n{data}\n\n### Assistant notes\n{narrative}\n\n_Data is delayed or historical. Not investment advice._"
            self.db.insert("agent_history", {"agent": self.key, "task": task, "output": out})
            self.log_activity("Analysis delivered", "done")
            return AgentResult(self.key, task, out)
        except Exception as exc:  # noqa: BLE001
            return AgentResult(self.key, task, f"Market analysis failed: {exc}", ok=False, error=str(exc))


class ProductHunter(BaseAgent):
    key = "product_hunter"
    name = "Product Hunter"
    role = "Discovers product opportunities, competitors and market gaps."
    instructions = "Separate verified supplier facts from estimates. Show cost/profit assumptions explicitly."
    tools = ["trend_research", "competitor_research", "supplier_research", "profit_calculator"]

    def run(self, task: str) -> AgentResult:
        self.log_activity(f"Hunting product: {task[:80]}", "running")
        product = self.context.get("product")
        if not product:
            return super().run(task)
        try:
            report = product.opportunity_report(task)
            self.db.insert("agent_history", {"agent": self.key, "task": task, "output": report})
            self.log_activity("Opportunity report delivered", "done")
            return AgentResult(self.key, task, report)
        except Exception as exc:  # noqa: BLE001
            return AgentResult(self.key, task, f"Product research failed: {exc}", ok=False, error=str(exc))


class MarketingAgent(BaseAgent):
    key = "marketing"
    name = "Marketing Agent"
    role = "Creates strategies, ad copy, social posts and content calendars."
    instructions = "Ground strategy in the supplied product/audience. Label assumptions. Provide ready-to-use copy."
    tools = ["strategy", "ad_copy", "content_calendar", "audience_research", "competitor_research"]

    def run(self, task: str) -> AgentResult:
        self.log_activity(f"Drafting marketing: {task[:80]}", "running")
        marketing = self.context.get("marketing")
        if not marketing:
            return super().run(task)
        out = marketing.generate(task)
        self.db.insert("agent_history", {"agent": self.key, "task": task, "output": out})
        self.log_activity("Marketing package delivered", "done")
        return AgentResult(self.key, task, out)


class MediaAgent(BaseAgent):
    key = "media"
    name = "Media Agent"
    role = "Assists with video/audio editing, images and captions using FFmpeg and Pillow."
    instructions = "Check dependencies before each operation. Never claim a feature works when its tool is missing."
    tools = ["ffmpeg", "pillow", "subtitles", "thumbnail", "resize"]

    def run(self, task: str) -> AgentResult:
        self.log_activity(f"Media task: {task[:80]}", "running")
        media = self.context.get("media")
        if not media:
            return super().run(task)
        out = media.assist(task)
        self.db.insert("agent_history", {"agent": self.key, "task": task, "output": out})
        self.log_activity("Media task processed", "done" if not out.startswith("Unavailable") else "warning")
        return AgentResult(self.key, task, out, ok=not out.startswith("Unavailable"))


class MeetingAgent(BaseAgent):
    key = "meeting"
    name = "Meeting Agent"
    role = "Manages agendas, meeting notes, summaries and calendar events."
    instructions = "Produce concise structured notes and clear action items. Never invent attendee statements."
    tools = ["calendar", "notes", "summaries", "agendas", "ics_export"]

    def run(self, task: str) -> AgentResult:
        self.log_activity(f"Meeting task: {task[:80]}", "running")
        calendar = self.context.get("calendar")
        low = task.lower()
        if calendar and ("agenda" in low or "note" in low or "summar" in low or "meeting" in low):
            out = calendar.meeting_assist(task)
        else:
            out = self.think(task)
        self.db.insert("agent_history", {"agent": self.key, "task": task, "output": out})
        self.log_activity("Meeting task delivered", "done")
        return AgentResult(self.key, task, out)


class CodingAgent(BaseAgent):
    key = "coding"
    name = "Coding Agent"
    role = "Writes, analyses, debugs and improves code inside the JARVIS project."
    instructions = "Prefer minimal safe changes. Explain risks. Never overwrite core files without approval."
    tools = ["source_inspection", "syntax_check", "patch_proposal", "tests"]

    def run(self, task: str) -> AgentResult:
        self.log_activity(f"Code task: {task[:80]}", "running")
        improve = self.context.get("self_improve")
        if improve and any(w in task.lower() for w in ("bug", "improve", "review", "audit", "suggest")):
            out = improve.summary()
        else:
            out = self.think(task, "You may inspect the local project only through the provided tools.")
        self.db.insert("agent_history", {"agent": self.key, "task": task, "output": out})
        self.log_activity("Coding task delivered", "done")
        return AgentResult(self.key, task, out)


AGENT_CLASSES = [
    ResearchAgent, MarketAnalyst, ProductHunter, MarketingAgent,
    MediaAgent, MeetingAgent, CodingAgent,
]
