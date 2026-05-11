"""Neoptio Patient Portal API.

This module is the **only** ASGI app that serves patient-facing endpoints.
It is deployed as its own process (default port 8001) and is kept separate
from the Studio / Backend API (``neoptio.api.studio``) on purpose:

* All patient routes live under the ``/screening`` URL prefix and are
  registered exclusively here, via
  ``neoptio.modules.assessment.api.portal_screening_routes``.
* Patient routes must authenticate the patient via the session token in the
  URL path. Do **not** include any router that requires JWT auth,
  ``CurrentUser``, or ``require_permission`` in this app.
* Clinician-facing endpoints that produce portal tokens (assign assessment,
  create queue, list/get screening sessions) belong on the Studio API, not
  here.

The runtime boundary is enforced by
``tests/test_portal_studio_boundary.py`` — adding a token endpoint to Studio
or removing one from Portal will fail that test.
"""

from __future__ import annotations

from fastapi import FastAPI

from neoptio.api.middleware import register_middleware
from neoptio.infrastructure.observability.logging import setup_logging


def create_portal_app() -> FastAPI:
    setup_logging(json_output=False)

    app = FastAPI(
        title="Neoptio Patient Portal API",
        version="0.1.0",
        docs_url="/docs",
        redoc_url="/redoc",
    )

    register_middleware(app)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    from neoptio.modules.assessment.api.portal_screening_routes import (
        router as screening_router,
    )

    app.include_router(screening_router)

    return app


app = create_portal_app()
