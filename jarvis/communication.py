"""Communication: drafts, local notifications, free phone messaging.

Sending to Faizan's OWN configured destinations (WhatsApp via CallMeBot,
Telegram bot, ntfy topic — see messaging.py) is pre-authorized by that
config. Sending to anyone else still requires explicit approval, and no
provider for that is bundled.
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
        self.messaging: Any = None  # wired by JarvisApp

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
        """PC notification; JarvisApp fans it out to enabled phone
        channels (WhatsApp/Telegram/ntfy) via the notification event."""
        self.state.notify(title, message)
        if self.messaging is not None and self.messaging.any_enabled():
            return "Notification displayed and sent to your phone channels."
        return "Local notification displayed. No phone channel configured."

    def send(self, provider: str, recipient: str, message: str) -> str:
        """Own configured channel + own destination = pre-authorized.
        Anyone else = explicit-approval gate, no provider bundled."""
        channel = (provider or "").strip().lower()
        own = (recipient or "").strip().lower() in ("", "me", "myself", "faizan", "sir")
        if own and channel in ("whatsapp", "telegram", "ntfy") \
                and self.messaging is not None:
            result = self.messaging.send_channel(channel, message)
            if result.get("ok"):
                return f"Message sent to your {channel}."
            return f"Message not sent: {result.get('error', 'unknown error')}"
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
