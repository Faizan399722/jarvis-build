"""Agent registry and task routing."""
from __future__ import annotations

from typing import Any

from .base import AgentResult
from .specialist import AGENT_CLASSES


class AgentManager:
    def __init__(self, context: dict[str, Any]):
        self.context = context
        self.agents = {cls.key: cls(context) for cls in AGENT_CLASSES}

    def get(self, key: str):
        return self.agents.get(key)

    def list(self) -> list[dict[str, str]]:
        return [
            {"key": a.key, "name": a.name, "role": a.role, "tools": ", ".join(a.tools)}
            for a in self.agents.values()
        ]

    def route(self, task: str, preferred: str = "") -> str:
        if preferred in self.agents:
            return preferred
        return self.context["brain"].pick_agent(task)

    def run(self, task: str, preferred: str = "") -> AgentResult:
        key = self.route(task, preferred)
        agent = self.agents[key]
        return agent.run(task)
