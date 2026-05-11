"""
Email service abstraction.

Provides an ABC and a factory that routes to either the dev in-memory
inbox or a future live transport depending on ``settings.use_live_email``.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone


@dataclass(frozen=True)
class EmailMessage:
    to: str
    subject: str
    body_html: str
    action_url: str | None = None
    email_type: str = "generic"
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class EmailService(ABC):
    @abstractmethod
    async def send(self, message: EmailMessage) -> None: ...


def get_email_service() -> EmailService:
    from neoptio.config.settings import Settings

    settings = Settings()
    if settings.use_live_email:
        raise NotImplementedError(
            "Live email transport is not implemented yet. "
            "Set USE_LIVE_EMAIL=false to use the dev inbox."
        )
    from neoptio.infrastructure.email.dev_inbox import DevEmailService

    return DevEmailService()
