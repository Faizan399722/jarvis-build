"""Base class shared by all specialist agents."""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any


@dataclass
class AgentResult:
    agent: str
    task: str
    output: str
    ok: bool = True
    error: str = ""


class BaseAgent:
    key = "base"
    name = "Base Agent"
    role = "General assistant"
    instructions = "Complete the task accurately and report what you did."
    tools: list[str] = []

    def __init__(self, context: dict[str, Any]):
        self.context = context
        self.db = context["db"]
        self.state = context["state"]
        self.brain = context["brain"]

    def log_activity(self, action: str, status: str = "info") -> None:
        self.state.add_agent_activity(self.name, action, status)

    def think(self, task: str, extra: str = "") -> str:
        prompt = (
            f"[{self.name}] Role: {self.role}\nInstructions: {self.instructions}\n"
            f"Available tools: {', '.join(self.tools) or 'none'}\n"
            f"{extra}\nTask: {task}\n\nProvide the delivered result directly."
        )
        return self.brain.respond(prompt)

    def run(self, task: str) -> AgentResult:
        self.log_activity(f"Working on: {task[:90]}", "running")
        try:
            output = self.think(task)
        except Exception as exc:  # noqa: BLE001
            output = f"Agent error: {exc}"
            result = AgentResult(self.key, task, output, ok=False, error=str(exc))
        else:
            result = AgentResult(self.key, task, output)
        self.db.insert("agent_history", {
            "agent": self.key, "task": task, "output": output, "created_at": time.time(),
        })
        self.log_activity("Completed" if result.ok else "Failed", "done" if result.ok else "error")
        return result

    def history(self, limit: int = 10) -> list[dict[str, Any]]:
        return self.db.query(
            "SELECT task,output,created_at FROM agent_history WHERE agent=? ORDER BY id DESC LIMIT ?",
            (self.key, limit),
        )
