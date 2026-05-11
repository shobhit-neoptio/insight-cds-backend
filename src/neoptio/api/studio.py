from __future__ import annotations

from fastapi import FastAPI

from neoptio.api.middleware import register_middleware
from neoptio.config import settings
from neoptio.infrastructure.observability.logging import setup_logging
from neoptio.modules.identity.api.routes import router as identity_router
from neoptio.modules.clinical.api.routes import router as clinical_router
from neoptio.modules.assessment.api.routes import router as assessment_router
from neoptio.modules.governance.api.routes import router as governance_router
from neoptio.modules.simulation.api.routes import router as simulation_router
from neoptio.modules.observatory.api.routes import router as observatory_router
from neoptio.modules.reporting.api.routes import router as reporting_router
import neoptio.modules.reporting  # noqa: F401  (registers event subscriptions)


def create_studio_app() -> FastAPI:
    setup_logging(json_output=False)

    app = FastAPI(
        title="Neoptio Studio API",
        version="0.1.0",
        docs_url="/docs",
        redoc_url="/redoc",
    )

    register_middleware(app)

    # Module routers
    app.include_router(identity_router, prefix="/auth", tags=["Auth"])
    app.include_router(clinical_router, prefix="/clinical", tags=["Clinical"])
    app.include_router(assessment_router, prefix="/assessment", tags=["Assessment"])
    app.include_router(governance_router, prefix="/governance", tags=["Governance"])
    app.include_router(simulation_router, prefix="/simulation", tags=["Simulation"])
    app.include_router(observatory_router, prefix="/observatory", tags=["Observatory"])
    app.include_router(reporting_router, prefix="/reporting", tags=["Reporting"])

    if settings.is_development:
        from neoptio.infrastructure.email.dev_routes import dev_router

        app.include_router(dev_router, prefix="/dev", tags=["Dev Tools"])

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_studio_app()
