"""Reporting domain events."""

from __future__ import annotations

import uuid

from neoptio.shared_kernel.events import DomainEvent


def report_issued(
    report_id: uuid.UUID,
    root_session_id: uuid.UUID,
    trigger: str,
) -> DomainEvent:
    return DomainEvent(
        event_type="reporting.report_issued",
        aggregate_id=report_id,
        payload={
            "root_session_id": str(root_session_id),
            "trigger": trigger,
        },
    )


def report_superseded(
    report_id: uuid.UUID,
    supersedes_id: uuid.UUID,
    reason: str,
) -> DomainEvent:
    return DomainEvent(
        event_type="reporting.report_superseded",
        aggregate_id=report_id,
        payload={
            "supersedes_id": str(supersedes_id),
            "reason": reason,
        },
    )


def report_revoked(
    report_id: uuid.UUID,
    revoked_by: uuid.UUID,
    reason: str,
) -> DomainEvent:
    return DomainEvent(
        event_type="reporting.report_revoked",
        aggregate_id=report_id,
        payload={
            "revoked_by": str(revoked_by),
            "reason": reason,
        },
    )
