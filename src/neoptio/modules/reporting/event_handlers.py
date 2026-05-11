"""Event subscriptions for the reporting module.

Subscribes to ``screening.root_session_completed`` and enqueues an
auto-compose using a per-task pending-work queue consumed by
``screening_service.complete_session`` right before it commits its
transaction (so the report lands in the same transaction as the screening
completion).

Per-task queue
--------------
The queue is backed by a :class:`contextvars.ContextVar`, so each
asyncio task / FastAPI request gets its own isolated buffer. This avoids
cross-request bleed when the API runs under multiple workers or when an
admin tool runs the screening service in-process alongside a request.

A durable retry mechanism (background worker / outbox) is a separate
concern (Phase 5+); this queue exists only to bridge the synchronous
event bus and the async DB work in screening completion.
"""

from __future__ import annotations

import uuid
from contextvars import ContextVar

from neoptio.shared_kernel.events import DomainEvent, event_bus

# ContextVar defaults must be immutable (see ruff B039) — use None as a
# "no queue yet" sentinel and lazily allocate a fresh list per task.
_pending: ContextVar[list[uuid.UUID] | None] = ContextVar(
    "reporting_pending_compose", default=None
)


class PendingComposeQueue:
    """Per-asyncio-task queue of root session ids awaiting auto-compose."""

    @staticmethod
    def enqueue(root_session_id: uuid.UUID) -> None:
        current = _pending.get()
        if current is None:
            current = []
            _pending.set(current)
        current.append(root_session_id)

    @staticmethod
    def drain() -> list[uuid.UUID]:
        current = _pending.get()
        if not current:
            return []
        _pending.set(None)
        return current


def _on_root_session_completed(event: DomainEvent) -> None:
    root_id = event.aggregate_id
    if isinstance(root_id, uuid.UUID):
        PendingComposeQueue.enqueue(root_id)


_REGISTERED = False


def register_subscriptions() -> None:
    """Register the screening → reporting auto-compose subscription.

    Idempotent — calling this more than once (e.g. across module reloads
    or a re-import via importlib) is a no-op so the handler never fires
    twice for the same event.
    """
    global _REGISTERED
    if _REGISTERED:
        return
    event_bus.subscribe("screening.root_session_completed", _on_root_session_completed)
    _REGISTERED = True


__all__ = ["PendingComposeQueue", "register_subscriptions"]
