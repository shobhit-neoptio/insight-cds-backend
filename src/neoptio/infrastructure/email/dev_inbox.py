"""
Dev-mode in-memory email inbox.

Captures all outgoing emails into a module-level deque so the dev
inbox UI can display them without any external dependencies.
Auto-opens the dev inbox in the browser on the first email of each run.
"""

from __future__ import annotations

import logging
import threading
import time
import webbrowser
from collections import deque

from neoptio.infrastructure.email.service import EmailMessage, EmailService

logger = logging.getLogger(__name__)

_inbox: deque[EmailMessage] = deque(maxlen=100)
_last_browser_open: float = 0.0
_BROWSER_COOLDOWN_SECS = 5.0


def _open_inbox_browser() -> None:
    """Open the dev inbox in a background thread to avoid blocking the request."""
    global _last_browser_open
    now = time.monotonic()
    if now - _last_browser_open < _BROWSER_COOLDOWN_SECS:
        return
    _last_browser_open = now
    threading.Thread(
        target=webbrowser.open,
        args=("http://localhost:3000/fake/email",),
        daemon=True,
    ).start()


class DevEmailService(EmailService):

    async def send(self, message: EmailMessage) -> None:
        _inbox.appendleft(message)
        logger.info(
            "Dev email captured: to=%s subject=%s url=%s",
            message.to,
            message.subject,
            message.action_url,
        )
        _open_inbox_browser()

    @staticmethod
    def get_emails() -> list[EmailMessage]:
        return list(_inbox)

    @staticmethod
    def clear() -> None:
        _inbox.clear()
