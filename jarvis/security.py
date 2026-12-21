"""Security, permissions, confirmation policy, and emergency stop."""
from __future__ import annotations

import os
from pathlib import Path

from .config import Config
from .db import Database
from .state import State

DESTRUCTIVE_HINTS = (
    "delete", "remove", "format", "rm ", "del ", "shutdown", "restart",
    "wipe", "kill", "terminate", "overwrite", "uninstall", "close_application",
    "organize", "self_patch",
)
SOFTWARE_HINTS = ("install", "pip ", "winget", "apt ", "npm ", "choco ")
SETTINGS_HINTS = ("set system", "registry", "change setting", "disable firewall", "env var")
SENSITIVE_HINTS = (
    "screenshot", "microphone", "screen", "mouse", "keyboard", "allow_application",
    "send_message", "type_text",
)


class SecurityManager:
    def __init__(self, config: Config, db: Database, state: State):
        self.config = config
        self.db = db
        self.state = state

    # ---------- classification ----------
    @staticmethod
    def classify(action: str, target: str = "") -> str:
        text = f"{action} {target}".lower()
        if any(h in text for h in DESTRUCTIVE_HINTS):
            return "destructive"
        if any(h in text for h in SOFTWARE_HINTS):
            return "software"
        if any(h in text for h in SETTINGS_HINTS):
            return "settings"
        if any(h in text for h in SENSITIVE_HINTS):
            return "privacy"
        return "safe"

    def needs_confirmation(self, action: str, target: str = "") -> bool:
        level = self.classify(action, target)
        cfg = self.config.section("security")
        if level == "destructive":
            return bool(cfg.get("require_confirmation_destructive", True))
        if level == "software":
            return bool(cfg.get("require_confirmation_software", True))
        if level == "settings":
            return bool(cfg.get("require_confirmation_settings", True))
        if level == "privacy":
            return bool(cfg.get("screenshot_privacy_confirm", True))
        return False

    def confirm(self, action: str, target: str = "", details: str = "") -> bool:
        """Returns True if allowed. Denies on emergency stop."""
        if self.state.cancelled():
            return False
        if not self.needs_confirmation(action, target):
            self.db.log("info", action, details, approved=True)
            return True
        approved = self.state.request_confirmation(
            title=f"Authorize {self.classify(action, target).title()} Action",
            details=f"Action: {action}\nTarget: {target}\n\n{details}",
        )
        self.db.log("info" if approved else "warning", action, details, approved=approved)
        return approved

    # ---------- application allowlist ----------
    def app_allowed(self, executable: str) -> bool:
        name = os.path.basename(executable).lower()
        allow = [a.lower() for a in self.config.get("security", "allowlist_apps", [])]
        return name in allow

    def add_allowed_app(self, executable: str) -> None:
        allow = list(self.config.get("security", "allowlist_apps", []))
        name = os.path.basename(executable)
        if name.lower() not in [a.lower() for a in allow]:
            allow.append(name)
            self.config.set("security", "allowlist_apps", allow)
            self.config.save()

    # ---------- path safety ----------
    def path_allowed(self, path: str) -> tuple[bool, str]:
        p = Path(path).expanduser().resolve()
        for blocked in self.config.get("security", "blocked_paths", []):
            try:
                p.relative_to(Path(blocked).resolve())
                return False, f"Path is inside protected directory: {blocked}"
            except (ValueError, OSError):
                continue
        roots = self.config.get("security", "allowed_roots", [])
        if roots:
            for root in roots:
                try:
                    p.relative_to(Path(root).expanduser().resolve())
                    return True, ""
                except (ValueError, OSError):
                    continue
            return False, "Path is outside configured allowed_roots"
        return True, ""

    # ---------- terminal ----------
    SAFE_COMMANDS = (
        "dir", "ls", "pwd", "echo", "whoami", "systeminfo", "tasklist",
        "ipconfig", "hostname", "date", "time", "python --version", "py --version",
    )

    def command_allowed(self, command: str) -> bool:
        low = command.strip().lower()
        return any(low.startswith(safe) for safe in self.SAFE_COMMANDS) and not any(
            sep in low for sep in ("&&", "|", ">", "<", ";")
        )

    # ---------- emergency ----------
    def emergency_stop(self) -> None:
        self.state.emergency_stop = True
        self.state.cancel()
        self.db.log("critical", "emergency_stop", "All autonomous actions halted")
        self.state.emit("log", level="critical", message="EMERGENCY STOP engaged")

    def reset_stop(self) -> None:
        self.state.emergency_stop = False
        self.state.clear_cancel()
        self.db.log("info", "emergency_stop_reset", "Autonomous actions resumed")
