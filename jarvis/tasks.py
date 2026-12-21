"""Autonomous task execution: plan → select tools/agents → execute → verify → report."""
from __future__ import annotations

import json
import threading
import time
import uuid
from typing import Any, Callable

from .ai.brain import Brain
from .ai.intents import detect
from .db import Database
from .state import State


class TaskEngine:
    def __init__(self, db: Database, state: State, brain: Brain, services: dict[str, Any], dispatch: Callable[[dict[str, Any]], str]):
        self.db = db
        self.state = state
        self.brain = brain
        self.services = services
        self.dispatch = dispatch
        self._thread: threading.Thread | None = None

    def start(self, task: str, preferred_agent: str = "", async_: bool = True) -> str:
        if self.state.emergency_stop:
            return "Emergency stop is active. Reset the stop before starting new tasks."
        if self._thread and self._thread.is_alive():
            return "A task is already running. Cancel it first."
        clarify = self.brain.clarify_needed(task)
        if clarify:
            return clarify
        self.state.clear_cancel()
        self.state.set_task(
            id=uuid.uuid4().hex[:8], text=task, status="planning", progress=0.0, error="", steps=[]
        )
        self.state.emit("log", level="info", message=f"Task received: {task}")
        if async_:
            self._thread = threading.Thread(
                target=self._run, args=(task, preferred_agent), daemon=True, name="jarvis-task"
            )
            self._thread.start()
            return "Task started. Watch the Command Layer for live progress."
        return self._run(task, preferred_agent)

    def cancel(self) -> str:
        self.state.cancel()
        self.state.set_task(status="cancelled")
        return "Cancellation requested."

    def _run(self, task: str, preferred_agent: str) -> str:
        task_id = self.state.task.id or uuid.uuid4().hex[:8]
        steps = self.brain.plan(task, max_steps=int(self.services["config"].get("agent", "max_steps", 8)))
        agent_key = preferred_agent or self.brain.pick_agent(task)
        self.state.set_task(status="running", agent=agent_key, steps=steps, progress=0.05)
        outputs: list[str] = []
        try:
            for index, step in enumerate(steps, 1):
                if self.state.cancelled():
                    self.state.set_task(status="cancelled")
                    return "Task cancelled."
                self.state.set_task(
                    steps=[{**s, "status": "done" if i < index else ("running" if i == index else "pending")}
                           for i, s in enumerate(steps, 1)],
                    progress=round(index / max(len(steps), 1) * 0.9, 2),
                )
                step_text = step.get("step", "")
                self.state.emit("log", level="info", message=f"Step {index}/{len(steps)}: {step_text}")
                try:
                    out = self._execute_step(task, step, agent_key)
                except Exception as exc:  # noqa: BLE001
                    self.state.emit("log", level="warning", message=f"Step failed, retrying: {exc}")
                    try:
                        out = self.brain.respond(f"Recover from this failed step: {step_text}. Error: {exc}")
                    except Exception as exc2:  # noqa: BLE001
                        out = f"Step could not be completed: {exc2}"
                outputs.append(f"{index}. {step_text}\n   → {out}")
                self.state.set_task(steps=[
                    {**s, "status": "done" if i <= index else "pending", "result": out if i == index else s.get("result", "")}
                    for i, s in enumerate(steps, 1)
                ])

            final = self.brain.respond(
                f"Task: {task}\n\nExecution log:\n" + "\n".join(outputs) +
                "\n\nGive a concise final answer stating what was done and what was not done."
            )
            self.state.set_task(status="done", progress=1.0, steps=[
                {**s, "status": "done"} for s in steps
            ])
            self.db.insert("tasks", {
                "id": task_id, "text": task, "plan": json.dumps(steps),
                "status": "done", "agent": agent_key, "result": final, "created_at": time.time(),
            })
            self.state.emit("task_result", task=task, result=final)
            return final
        except Exception as exc:  # noqa: BLE001
            self.state.set_task(status="failed", error=str(exc))
            self.db.insert("tasks", {
                "id": task_id, "text": task, "plan": "[]", "status": "failed",
                "agent": agent_key, "result": str(exc), "created_at": time.time(),
            })
            self.state.emit("log", level="error", message=f"Task failed: {exc}")
            return f"Task failed: {exc}"

    def _execute_step(self, task: str, step: dict[str, Any], agent_key: str) -> str:
        tool = step.get("tool", "respond")
        text = step.get("step", "")
        services = self.services
        if tool == "pc":
            intent = detect(text)
            if intent["intent"] == "conversation":
                intent = detect(task)
            return self.dispatch(intent)
        if tool == "agent":
            return services["agents"].run(text or task, preferred=step.get("agent") or agent_key).output
        if tool == "research":
            return services["research"].report(text or task)
        if tool == "market":
            symbol = services["market"].extract_symbol(text or task)
            return services["market"].analyze(symbol)
        if tool == "media":
            return services["media"].assist(text or task)
        if tool == "marketing":
            return services["marketing"].generate(text or task)
        if tool == "calendar":
            return services["calendar"].meeting_assist(text or task)
        if tool == "memory":
            return services["memory"].context(text)
        return self.brain.respond(f"Task: {task}\nCurrent step: {text}")
