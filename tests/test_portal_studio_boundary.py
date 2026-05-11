"""Lock the runtime boundary between the Portal API and the Studio API.

The Portal API (``neoptio.api.portal:app``) is the **only** process that may
serve patient-facing endpoints. The Studio / Backend API
(``neoptio.api.studio:app``) must serve **none** of them.

Patient-facing endpoints are identified by the ``/screening`` URL prefix and
are defined in
``neoptio.modules.assessment.api.portal_screening_routes``.

This test introspects both FastAPI apps and asserts:

* The Portal app contains only patient-facing routes plus the framework
  defaults (``/health``, ``/docs``, ``/redoc``, ``/openapi.json``).
* The Studio app contains no ``/screening/*`` routes.
* The Portal app exposes every patient endpoint the Portal frontend
  (``portal/src/services/portalService.ts``) depends on.

It is a pure-import test — no DB or network — so it can run in every CI lane.
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.routing import APIRoute

from neoptio.api.portal import create_portal_app
from neoptio.api.studio import create_studio_app


PATIENT_PATH_PREFIX = "/screening"

FRAMEWORK_PATHS: frozenset[str] = frozenset(
    {"/health", "/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"}
)

REQUIRED_PORTAL_ENDPOINTS: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/screening/queue/{queue_token}"),
        ("GET", "/screening/{token}/session"),
        ("POST", "/screening/{token}/begin"),
        ("GET", "/screening/{token}/question"),
        ("POST", "/screening/{token}/answer"),
        ("POST", "/screening/{token}/complete"),
        ("POST", "/screening/{token}/save"),
    }
)


def _api_routes(app: FastAPI) -> list[APIRoute]:
    return [r for r in app.routes if isinstance(r, APIRoute)]


def _route_pairs(app: FastAPI) -> set[tuple[str, str]]:
    pairs: set[tuple[str, str]] = set()
    for route in _api_routes(app):
        for method in route.methods or set():
            if method in {"HEAD", "OPTIONS"}:
                continue
            pairs.add((method, route.path))
    return pairs


def test_portal_app_only_serves_patient_routes() -> None:
    """Every Portal API route is either /screening/* or a framework default."""
    app = create_portal_app()

    offending: list[str] = []
    for route in _api_routes(app):
        path = route.path
        if path in FRAMEWORK_PATHS:
            continue
        if path.startswith(PATIENT_PATH_PREFIX + "/") or path == PATIENT_PATH_PREFIX:
            continue
        offending.append(path)

    assert not offending, (
        "Portal API exposes non-patient routes; move them to the Studio app: "
        f"{sorted(offending)}"
    )


def test_studio_app_serves_no_patient_routes() -> None:
    """The Studio / Backend API must not include any /screening/* route."""
    app = create_studio_app()

    leaked = [
        route.path
        for route in _api_routes(app)
        if route.path == PATIENT_PATH_PREFIX
        or route.path.startswith(PATIENT_PATH_PREFIX + "/")
    ]

    assert not leaked, (
        "Studio API is serving patient-facing routes; "
        "they belong on the Portal API only: "
        f"{sorted(leaked)}"
    )


def test_portal_app_exposes_every_endpoint_the_frontend_calls() -> None:
    """Lock the Portal API contract used by portal/src/services/portalService.ts."""
    app = create_portal_app()
    pairs = _route_pairs(app)

    missing = sorted(REQUIRED_PORTAL_ENDPOINTS - pairs)
    assert not missing, (
        "Portal API is missing endpoints the Portal frontend depends on: "
        f"{missing}"
    )
