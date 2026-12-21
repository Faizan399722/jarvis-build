"""Product hunting: discovery, competitors, suppliers and transparent estimates."""
from __future__ import annotations

import re
from typing import Any

from .ai.brain import Brain
from .research import ResearchEngine


class ProductHunter:
    def __init__(self, research: ResearchEngine, brain: Brain):
        self.research = research
        self.brain = brain

    @staticmethod
    def estimate(numbers: str) -> dict[str, float]:
        """Parse simple 'cost 5 price 20 qty 100' style assumptions."""
        def grab(label: str, default: float) -> float:
            m = re.search(rf"(?:{label})\s*[:=]?\s*\$?(\d+(?:\.\d+)?)", numbers, re.I)
            return float(m.group(1)) if m and m.group(1) else default
        cost = grab("cost", 5.0)
        price = grab("price", 20.0)
        qty = grab("qty|quantity|units", 100.0)
        return {
            "unit_cost": cost,
            "unit_price": price,
            "quantity": qty,
            "gross_margin": price - cost,
            "gross_profit": (price - cost) * qty,
            "roi_pct": ((price - cost) / cost * 100) if cost else 0.0,
        }

    def opportunity_report(self, idea: str) -> str:
        trends = self.research.search(f"{idea} trending products 2026", limit=6)
        competitors = self.research.search(f"{idea} competitors products", limit=6)
        suppliers = self.research.search(f"{idea} supplier wholesale", limit=6)
        est = self.estimate(idea)

        verified = []
        for label, rows in (("Trend sources", trends), ("Competitors", competitors), ("Suppliers", suppliers)):
            verified.append(f"### {label}")
            verified.append(self.research.sources_text(rows) or "(No verified sources retrieved.)")

        prompt = (
            f"Product opportunity: {idea}\n\n"
            f"Search result snippets (trends): {[r['snippet'] for r in trends]}\n"
            f"Search result snippets (competitors): {[r['snippet'] for r in competitors]}\n"
            "Write a concise opportunity analysis: demand signals, market gaps, differentiation ideas, "
            "and risks. Only use information supported by the snippets; mark guesses as assumptions."
        )
        if self.brain.online:
            analysis = self.brain.respond(prompt)
        else:
            analysis = (
                "(Ollama is offline, so no AI narrative was generated. "
                "Review the retrieved sources above; the profit figures below are assumptions only.)"
            )

        return (
            f"# Product Opportunity: {idea}\n\n"
            f"## Assumptions (EDIT THESE — these are estimates, not verified facts)\n"
            f"- Unit cost: ${est['unit_cost']}\n- Unit price: ${est['unit_price']}\n"
            f"- Quantity: {est['quantity']:.0f}\n- Gross margin/unit: ${est['gross_margin']:.2f}\n"
            f"- Estimated gross profit: ${est['gross_profit']:.2f}\n"
            f"- Estimated ROI: {est['roi_pct']:.1f}%\n"
            f"_Default values used when you don't provide numbers (e.g. 'cost 5 price 20 qty 100'). "
            f"Shipping, ads, returns and taxes are NOT included._\n\n"
            f"## Analysis (AI-generated, review critically)\n{analysis}\n\n"
            f"## Verified / Retrieved Information\n" + "\n".join(verified) + "\n\n"
            "Supplier claims above are only search results, not validated quotes. "
            "Contact suppliers directly to verify pricing, MOQs and shipping."
        )

    def quick_calc(self, text: str) -> str:
        e = self.estimate(text)
        return (
            f"Estimate (assumptions only): cost ${e['unit_cost']}, price ${e['unit_price']}, "
            f"units {e['quantity']:.0f} → margin ${e['gross_margin']:.2f}/unit, "
            f"gross profit ${e['gross_profit']:.2f}, ROI {e['roi_pct']:.1f}%. "
            "Excludes shipping, fees, ads, returns and taxes."
        )
