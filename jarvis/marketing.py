"""Marketing assistant: strategies, copy, posts, calendars and research-backed plans."""
from __future__ import annotations

import datetime
from typing import Any

from .ai.brain import Brain
from .research import ResearchEngine


class MarketingAssistant:
    def __init__(self, brain: Brain, research: ResearchEngine | None = None):
        self.brain = brain
        self.research = research

    def generate(self, brief: str) -> str:
        context = ""
        sources = ""
        if self.research and ("competitor" in brief.lower() or "audience" in brief.lower() or "research" in brief.lower()):
            hits = self.research.search(f"{brief} audience competitors", limit=5)
            context = "\n".join(h["snippet"] for h in hits)
            sources = self.research.sources_text(hits)
        prompt = (
            f"Marketing brief: {brief}\n\nCollected context (may be empty): {context}\n\n"
            "Deliver: (1) positioning statement, (2) target audience, (3) 3 ad copy variants, "
            "(4) 3 social posts, (5) 2-week content calendar, (6) metrics to track. "
            "Label assumptions. Do not invent customer results or statistics."
        )
        if self.brain.online:
            body = self.brain.respond(prompt)
        else:
            body = (
                "AI copywriting is offline (Ollama not connected). Structured worksheet:\n\n"
                f"Brief: {brief}\n\n"
                "## Positioning statement (fill in)\n- For [audience] who [need], [product] is a [category] that [benefit].\n\n"
                "## Target audience\n- Primary: \n- Secondary: \n\n"
                "## Ad copy (fill in)\n1. Headline: \n   Body: \n   CTA: \n"
                "2. Headline: \n   Body: \n   CTA: \n"
                "3. Headline: \n   Body: \n   CTA: \n\n"
                "## Social posts\n- Post 1: \n- Post 2: \n- Post 3: \n\n"
                "## Metrics to track\n- Reach, engagement rate, click-through rate, conversions, cost per acquisition."
            )
        today = datetime.date.today()
        calendar = "\n".join(
            f"- Day {i+1} ({today + datetime.timedelta(days=i)}): [to be filled — AI draft above]"
            for i in range(14)
        )
        return (
            f"# Marketing Package\n\n{body}\n\n## 2-Week Content Calendar\n{calendar}\n\n"
            f"## Sources (only if research was requested)\n{sources or '(none requested)'}"
        )

    def content_calendar(self, topic: str, days: int = 14) -> str:
        start = datetime.date.today()
        return "\n".join(
            f"{start + datetime.timedelta(days=i)}: {topic} — post idea #{i+1} "
            f"(draft with 'marketing {topic}')"
            for i in range(days)
        )
