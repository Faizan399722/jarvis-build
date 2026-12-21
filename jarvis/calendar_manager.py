"""Local calendar, reminders, meeting agendas/notes and ICS export."""
from __future__ import annotations

import datetime
import threading
import time
from typing import Any

from .ai.brain import Brain
from .db import Database
from .state import State


class CalendarManager:
    def __init__(self, db: Database, state: State, brain: Brain):
        self.db = db
        self.state = state
        self.brain = brain
        self._running = True
        self._thread = threading.Thread(target=self._reminder_loop, daemon=True, name="jarvis-reminders")
        self._thread.start()
        self._fired: set[int] = set()

    def add_event(
        self, title: str, start: datetime.datetime, end: datetime.datetime | None = None,
        description: str = "", location: str = "", reminder_minutes: int = 10,
    ) -> int:
        end = end or start + datetime.timedelta(hours=1)
        return self.db.insert("calendar_events", {
            "title": title,
            "start_time": start.timestamp(),
            "end_time": end.timestamp(),
            "description": description,
            "location": location,
            "reminder_minutes": reminder_minutes,
            "created_at": time.time(),
        })

    def events(self, upcoming_only: bool = True) -> list[dict[str, Any]]:
        if upcoming_only:
            return self.db.query(
                "SELECT * FROM calendar_events WHERE start_time>=? ORDER BY start_time LIMIT 50", (time.time(),)
            )
        return self.db.query("SELECT * FROM calendar_events ORDER BY start_time DESC LIMIT 50")

    def delete_event(self, event_id: int) -> bool:
        return self.db.delete("calendar_events", "id=?", (event_id,)) > 0

    def add_note(self, title: str, agenda: str = "", notes: str = "", summary: str = "") -> int:
        return self.db.insert("meeting_notes", {
            "title": title, "agenda": agenda, "notes": notes,
            "summary": summary, "created_at": time.time(),
        })

    def notes(self) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM meeting_notes ORDER BY id DESC LIMIT 50")

    def meeting_assist(self, request: str) -> str:
        low = request.lower()
        if "agenda" in low:
            topic = request.split("agenda", 1)[-1].strip(" :-") or "Team meeting"
            if self.brain.online:
                body = self.brain.respond(
                    f"Create a concise, practical meeting agenda for: {topic}. Include objectives, "
                    "discussion points, decisions needed and time boxes. Do not invent attendees."
                )
            else:
                body = (
                    f"Topic: {topic}\n\n"
                    "1. Welcome & objectives (5 min)\n2. Status updates (10 min)\n"
                    "3. Discussion points (20 min)\n4. Decisions needed (10 min)\n"
                    "5. Action items & owners (5 min)\n\n"
                    "_Offline template: Ollama is not connected, so this agenda was not AI-tailored._"
                )
            self.add_note(topic, agenda=body)
            return f"## Agenda — {topic}\n\n{body}"
        if "summar" in low:
            body = self.brain.respond(
                f"Summarize these meeting notes with decisions and action items. "
                f"Do not invent anything:\n{request}"
            )
            return f"## Meeting Summary\n\n{body}"
        return self.brain.respond(
            f"Create structured meeting notes for: {request}. Include agenda, notes template, "
            "decisions and action items."
        )

    def export_ics(self, path: str = "") -> str:
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent.parent
        path = path or str(root / "calendar.ics")
        lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//JARVIS//Local Calendar//EN"]
        for ev in self.events(upcoming_only=False):
            start = datetime.datetime.fromtimestamp(ev["start_time"]).strftime("%Y%m%dT%H%M%S")
            end = datetime.datetime.fromtimestamp(ev["end_time"]).strftime("%Y%m%dT%H%M%S")
            lines += [
                "BEGIN:VEVENT", f"UID:{ev['id']}@jarvis-local", f"DTSTART:{start}", f"DTEND:{end}",
                f"SUMMARY:{ev['title']}", f"DESCRIPTION:{ev['description'] or ''}", "END:VEVENT",
            ]
        lines.append("END:VCALENDAR")
        try:
            Path(path).write_text("\r\n".join(lines), encoding="utf-8")
            return f"Calendar exported: {path}"
        except Exception as exc:  # noqa: BLE001
            return f"Export failed: {exc}"

    def _reminder_loop(self) -> None:
        while self._running:
            now = time.time()
            for ev in self.events(upcoming_only=True):
                lead = int(ev["reminder_minutes"] or 0) * 60
                due = ev["start_time"] - lead
                if ev["id"] not in self._fired and now >= due:
                    self._fired.add(ev["id"])
                    msg = f"Reminder: {ev['title']} at {datetime.datetime.fromtimestamp(ev['start_time']):%I:%M %p}"
                    self.state.notify("Calendar Reminder", msg)
                    self.state.emit("log", level="info", message=msg)
            time.sleep(15)
