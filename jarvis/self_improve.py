"""Safe self-improvement: inspect code, propose patches, test, and only apply with approval."""
from __future__ import annotations

import difflib
import py_compile
import shutil
import time
from pathlib import Path
from typing import Any

from .db import Database
from .security import SecurityManager
from .state import State

ROOT = Path(__file__).resolve().parent.parent
BACKUP_DIR = ROOT / "backups"


class SelfImprovement:
    SUSPICIOUS = ("TODO", "FIXME", "NotImplementedError", "pass  #")

    def __init__(self, db: Database, state: State, security: SecurityManager):
        self.db = db
        self.state = state
        self.security = security

    def scan(self) -> list[dict[str, Any]]:
        findings = []
        for file in sorted(ROOT.rglob("*.py")):
            if any(part in {"backups", "data", "temp"} for part in file.parts):
                continue
            try:
                lines = file.read_text(encoding="utf-8", errors="replace").splitlines()
            except Exception:  # noqa: BLE001
                continue
            for idx, line in enumerate(lines, 1):
                if any(token in line for token in self.SUSPICIOUS) and not line.lstrip().startswith("#"):
                    findings.append({
                        "file": str(file.relative_to(ROOT)),
                        "line": idx,
                        "text": line.strip()[:160],
                    })
        return findings

    def run_tests(self) -> dict[str, Any]:
        files = [f for f in ROOT.rglob("*.py") if "backups" not in f.parts]
        passed, failed = 0, []
        for file in files:
            try:
                py_compile.compile(str(file), doraise=True, cfile=str(file) + "c")
                passed += 1
            except Exception as exc:  # noqa: BLE001
                failed.append({"file": str(file.relative_to(ROOT)), "error": str(exc)})
        result = {"passed": passed, "failed": failed}
        self.db.log("info", "self_test", f"passed={passed} failed={len(failed)}", approved=True)
        return result

    def summary(self) -> str:
        findings = self.scan()
        tests = self.run_tests()
        lines = [
            "Self-improvement report",
            f"Scanned Python files compiled: {tests['passed']}",
            f"Compile failures: {len(tests['failed'])}",
            f"Suspicious markers: {len(findings)}",
        ]
        for f in findings[:15]:
            lines.append(f"- {f['file']}:{f['line']} — {f['text']}")
        for f in tests["failed"][:10]:
            lines.append(f"- COMPILE ERROR {f['file']}: {f['error']}")
        lines.append(
            "Patches are never applied automatically. Use propose_patch() then apply_patch(), "
            "which requires your approval and creates a backup."
        )
        return "\n".join(lines)

    def propose_patch(self, relative_path: str, old: str, new: str, reason: str = "") -> int:
        target = (ROOT / relative_path).resolve()
        if ROOT not in target.parents:
            raise ValueError("Patch target must be inside the JARVIS project")
        diff = "".join(difflib.unified_diff(
            old.splitlines(keepends=True), new.splitlines(keepends=True),
            fromfile=str(target), tofile=str(target), lineterm="",
        ))
        pid = self.db.insert("suggestions", {
            "title": f"Patch: {relative_path}",
            "details": f"Reason: {reason}\n\n{diff}\n\nNEW TEXT:\n{new}",
            "status": "open", "created_at": time.time(),
        })
        self.state.emit("log", level="info", message=f"Patch proposed #{pid} for {relative_path}")
        return int(pid)

    def suggestions(self, status: str = "open") -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM suggestions WHERE status=? ORDER BY id DESC", (status,))

    def apply_patch(self, suggestion_id: int) -> str:
        row = self.db.one("SELECT * FROM suggestions WHERE id=?", (suggestion_id,))
        if not row:
            return "Suggestion not found."
        if not self.security.confirm(
            "apply_self_patch", str(row["title"]),
            "JARVIS will modify its own source. A backup will be created first. "
            "Review the diff in the Core interface before approving.",
        ):
            return "Patch application denied."
        details = row["details"]
        if "NEW TEXT:\n" not in details:
            return "Patch has no recoverable new text."
        new_text = details.split("NEW TEXT:\n", 1)[1]
        title = row["title"].replace("Patch: ", "", 1)
        target = (ROOT / title).resolve()
        if ROOT not in target.parents or not target.exists():
            return "Target file invalid or missing."
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        backup = BACKUP_DIR / f"{target.name}.{int(time.time())}.bak"
        shutil.copy2(target, backup)
        original = target.read_text(encoding="utf-8", errors="replace")
        target.write_text(new_text, encoding="utf-8")
        tests = self.run_tests()
        if tests["failed"]:
            shutil.copy2(backup, target)
            self.db.update("suggestions", {"status": "rejected"}, "id=?", (suggestion_id,))
            return f"Patch reverted after compile failure: {tests['failed'][0]}"
        self.db.update("suggestions", {"status": "applied"}, "id=?", (suggestion_id,))
        return f"Patch applied and verified. Backup: {backup}"
