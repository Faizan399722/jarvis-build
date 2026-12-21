"""Thread-safe shared application state and event bus.

All three interfaces read/write the same State instance so they stay in sync.
"""
from __future__ import annotations

import queue
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class TaskState:
    id: str = ""
    text: str = ""
    status: str = "idle"  # idle|planning|running|waiting_approval|done|failed|cancelled
    agent: str = ""
    steps: list[dict[str, Any]] = field(default_factory=list)
    progress: float = 0.0
    error: str = ""
    started_at: float = 0.0


class State:
    def __init__(self):
        self._lock = threading.RLock()
        self._events: queue.Queue[dict[str, Any]] = queue.Queue()
        self._subscribers: list[Callable[[dict[str, Any]], None]] = []
        self._confirmations: dict[str, dict[str, Any]] = {}
        self._stop = threading.Event()

        self.mode = "assistant"
        self.ai_status = "offline"
        self.model = ""
        self.mic_enabled = False
        self.mic_status = "off"
        self.listening = False
        self.speaking = False
        self.task = TaskState()
        self.history: list[dict[str, str]] = []
        self.notifications: list[dict[str, str]] = []
        self.agent_activity: list[dict[str, str]] = []
        self.metrics: dict[str, Any] = {}
        self.emergency_stop = False
        self.ui_attached = False
        self.headless_confirm: Callable[[str, str], bool] | None = None

    # ---------- events ----------
    def subscribe(self, fn: Callable[[dict[str, Any]], None]) -> None:
        with self._lock:
            if fn not in self._subscribers:
                self._subscribers.append(fn)

    def emit(self, event_type: str, **payload: Any) -> dict[str, Any]:
        event = {"type": event_type, "time": time.time(), **payload}
        with self._lock:
            subscribers = list(self._subscribers)
        for fn in subscribers:
            try:
                fn(event)
            except Exception as exc:  # noqa: BLE001
                print(f"[state] subscriber error: {exc}")
        self._events.put(event)
        return event

    def drain_events(self, limit: int = 200) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        while len(out) < limit:
            try:
                out.append(self._events.get_nowait())
            except queue.Empty:
                break
        return out

    # ---------- confirmations ----------
    def request_confirmation(
        self, title: str, details: str, timeout: float = 120.0
    ) -> bool:
        """Ask every UI via 'confirm_request' and block for a resolution.

        If no UI is attached, the default is DENY for destructive actions which
        is the safe behaviour.
        """
        if not self.ui_attached:
            if self.headless_confirm is not None:
                approved = bool(self.headless_confirm(title, details))
                self.emit("log", level="info",
                          message=f"Headless confirmation {'approved' if approved else 'denied'}: {title}")
                return approved
            self.emit("log", level="warning",
                      message=f"No UI attached to confirm '{title}'. Action denied for safety.")
            return False
        cid = uuid.uuid4().hex[:8]
        gate = threading.Event()
        box: dict[str, Any] = {"approved": False, "resolved": False}
        self._confirmations[cid] = {"event": gate, "box": box, "title": title}
        self.emit("confirm_request", id=cid, title=title, details=details)
        gate.wait(timeout)
        self._confirmations.pop(cid, None)
        if not box["resolved"]:
            self.emit("log", level="warning", message=f"Confirmation timed out/denied: {title}")
            return False
        self.emit("log", level="info", message=f"Confirmation {'approved' if box['approved'] else 'denied'}: {title}")
        return bool(box["approved"])

    def resolve_confirmation(self, cid: str, approved: bool) -> bool:
        with self._lock:
            entry = self._confirmations.get(cid)
        if not entry:
            return False
        entry["box"]["approved"] = approved
        entry["box"]["resolved"] = True
        entry["event"].set()
        return True

    def has_pending_confirmations(self) -> bool:
        with self._lock:
            return bool(self._confirmations)

    # ---------- misc ----------
    def cancel(self) -> None:
        self._stop.set()

    def clear_cancel(self) -> None:
        self._stop.clear()

    def cancelled(self) -> bool:
        return self._stop.is_set() or self.emergency_stop

    def notify(self, title: str, message: str, level: str = "info") -> None:
        item = {"title": title, "message": message, "level": level, "time": time.time()}
        with self._lock:
            self.notifications.insert(0, item)
            del self.notifications[50:]
        self.emit("notification", **item)

    def add_history(self, user: str, response: str, source: str = "text") -> None:
        with self._lock:
            self.history.insert(0, {"user": user, "response": response, "source": source, "time": time.time()})
            del self.history[200:]

    def add_agent_activity(self, agent: str, action: str, status: str = "info") -> None:
        with self._lock:
            self.agent_activity.insert(0, {"agent": agent, "action": action, "status": status, "time": time.time()})
            del self.agent_activity[100:]
        self.emit("agent_activity", agent=agent, action=action, status=status)

    def set_task(self, **kwargs: Any) -> None:
        with self._lock:
            for key, value in kwargs.items():
                if hasattr(self.task, key):
                    setattr(self.task, key, value)
        self.emit("task_update", task=self.snapshot_task())

    def snapshot_task(self) -> dict[str, Any]:
        with self._lock:
            t = self.task
            return {
                "id": t.id, "text": t.text, "status": t.status, "agent": t.agent,
                "steps": list(t.steps), "progress": t.progress, "error": t.error,
            }
