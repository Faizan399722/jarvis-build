"""Optional communication module. Drafts only; sending requires explicit approval.

No provider credentials are bundled. External integrations must be configured by
the user and will disclose account/payment requirements clearly.
"""
from __future__ import annotations

from typing import Any

from .ai.brain import Brain
from .config import Config
from .db import Database
from .security import SecurityManager
from .state import State


class Communication:
    def __init__(self, config: Config, db: Database, state: State, security: SecurityManager, brain: Brain):
        self.config = config
        self.db = db
        self.state = state
        self.security = security
        self.brain = brain

    def draft(self, kind: str, recipient: str, purpose: str) -> str:
        prompt = (
            f"Draft a {kind} to {recipient or '[recipient]'} about: {purpose}. "
            "Keep it concise and professional. Do not claim it was sent."
        )
        return self.brain.respond(prompt)

    def draft_message(self, recipient: str, purpose: str) -> str:
        return self.draft("text message", recipient, purpose)

    def draft_invite(self, recipient: str, purpose: str) -> str:
        return self.draft("meeting invitation", recipient, purpose)

    def notify(self, title: str, message: str) -> str:
        """Local notification only (no external provider)."""
        self.state.notify(title, message)
        return "Local notification displayed. Nothing was sent externally."

    def send(self, provider: str, recipient: str, message: str) -> str:
        """Explicit-approval gate for any external send. Providers are pluggable."""
        if not self.security.confirm(
            "send_message", recipient,
            f"Approve sending via {provider} to {recipient}?\n\nMessage:\n{message[:600]}",
        ):
            return "Send cancelled — nothing was sent."
        self.db.log("warning", "send_attempt", f"provider={provider} recipient={recipient} (no provider configured)")
        return (
            f"Approved, but no '{provider}' provider is configured. No message was sent. "
            "Configure a supported provider in config.json with your own credentials/account; "
            "some providers require payment. SMS and calling need explicit provider setup."
        )
