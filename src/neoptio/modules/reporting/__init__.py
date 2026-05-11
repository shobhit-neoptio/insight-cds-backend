"""Reporting module — deterministic ReportSnapshot composer + governance-bound renderers.

Wires up:
  * The domain-event subscription for auto-compose on `screening.root_session_completed`.
  * SQLAlchemy model imports so Alembic picks up metadata.
"""

from __future__ import annotations

# Re-export models so the Alembic env picks them up via the usual imports.
from .infrastructure import models as _models  # noqa: F401

from .event_handlers import register_subscriptions

register_subscriptions()
