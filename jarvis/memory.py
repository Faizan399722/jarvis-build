"""Long-term persistent memory with user-controlled inspect/edit/delete."""
from __future__ import annotations

import time
from typing import Any

from .db import Database
from .state import State


class MemoryManager:
    def __init__(self, db: Database, state: State):
        self.db = db
        self.state = state

    def remember(
        self,
        key: str,
        value: str,
        category: str = "general",
        source: str = "user",
        tags: str = "",
        confidence: float = 1.0,
    ) -> int:
        now = time.time()
        existing = self.db.one("SELECT id FROM memories WHERE key=? AND category=?", (key, category))
        if existing:
            self.db.update(
                "memories",
                {"value": value, "updated_at": now, "source": source, "confidence": confidence, "tags": tags},
                "id=?", (existing["id"],),
            )
            mid = existing["id"]
        else:
            mid = self.db.insert("memories", {
                "key": key, "value": value, "category": category, "source": source,
                "confidence": confidence, "tags": tags, "created_at": now, "updated_at": now,
            })
        self.state.emit("log", level="info", message=f"Memory saved: {key}")
        return int(mid)

    def forget(self, memory_id: int) -> bool:
        return self.db.delete("memories", "id=?", (memory_id,)) > 0

    def update(self, memory_id: int, **fields: Any) -> bool:
        allowed = {"key", "value", "category", "tags", "confidence", "source"}
        clean = {k: v for k, v in fields.items() if k in allowed}
        if not clean:
            return False
        clean["updated_at"] = time.time()
        return self.db.update("memories", clean, "id=?", (memory_id,)) > 0

    def all(self, category: str | None = None) -> list[dict[str, Any]]:
        if category:
            return self.db.query("SELECT * FROM memories WHERE category=? ORDER BY updated_at DESC", (category,))
        return self.db.query("SELECT * FROM memories ORDER BY updated_at DESC")

    def search(self, query: str) -> list[dict[str, Any]]:
        q = f"%{query.lower()}%"
        return self.db.query(
            "SELECT * FROM memories WHERE lower(key) LIKE ? OR lower(value) LIKE ? OR lower(tags) LIKE ? "
            "ORDER BY updated_at DESC LIMIT 30",
            (q, q, q),
        )

    def context(self, query: str = "", limit: int = 12) -> str:
        rows = self.search(query) if query else []
        if not rows:
            rows = self.all()[:limit]
        if not rows:
            return "(no stored memories yet)"
        return "\n".join(f"- {r['category']}/{r['key']}: {r['value']}" for r in rows[:limit])

    def preferences(self) -> str:
        rows = self.all("preference")
        return "\n".join(f"- {r['key']}: {r['value']}" for r in rows) or "(none)"

    def add_conversation(self, role: str, content: str, source: str = "text") -> None:
        self.db.insert("conversations", {
            "role": role, "content": content, "source": source, "created_at": time.time(),
        })

    def recent_conversation(self, limit: int = 8) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT role,content FROM conversations ORDER BY id DESC LIMIT ?", (limit,))
        return list(reversed(rows))

    def stats(self) -> dict[str, int]:
        row = self.db.one("SELECT COUNT(*) AS n FROM memories")
        cats = self.db.query("SELECT category, COUNT(*) AS n FROM memories GROUP BY category")
        return {"total": int(row["n"] if row else 0), "categories": {c["category"]: int(c["n"]) for c in cats}}
