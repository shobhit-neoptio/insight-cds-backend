"""
Dev-only router for the mock email inbox JSON API.

Mounted at ``/dev`` only when ``settings.is_development`` is ``True``.
The inbox UI lives in the Studio app at ``/fake/email``.
"""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from neoptio.infrastructure.email.dev_inbox import DevEmailService

dev_router = APIRouter()


@dev_router.get("/inbox/emails")
async def dev_inbox_emails() -> JSONResponse:
    emails = DevEmailService.get_emails()
    return JSONResponse(
        content=[
            {
                "to": str(e.to),
                "subject": e.subject,
                "body_html": e.body_html,
                "action_url": e.action_url,
                "email_type": e.email_type,
                "created_at": e.created_at.isoformat(),
            }
            for e in emails
        ]
    )


@dev_router.post("/inbox/clear")
async def dev_inbox_clear() -> dict[str, str]:
    DevEmailService.clear()
    return {"status": "cleared"}
