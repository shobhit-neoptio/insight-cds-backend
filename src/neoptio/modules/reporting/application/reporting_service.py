"""Reporting service — issue, get, list, supersede, revoke.

All mutating calls leave the session uncommitted so the caller (API layer)
controls the transaction boundary, consistent with the rest of the platform.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from neoptio.modules.assessment.infrastructure.models import ScreeningSessionModel
from neoptio.shared_kernel.events import event_bus

from ..domain.events import report_issued, report_revoked, report_superseded
from ..infrastructure.models import ReportModel
from .composer import compose


class ReportingError(Exception):
    pass


# ── Issue ──────────────────────────────────────────────────────────────


async def issue_report(
    session: AsyncSession,
    *,
    root_session_id: uuid.UUID,
    trigger: str = "auto",
    issued_by: uuid.UUID | str = "system",
) -> ReportModel:
    """Compose a snapshot for `root_session_id` and persist it as an issued
    report.

    If a current-issued report already exists for this root session and its
    content hash is unchanged, we return the existing row. If the hash
    differs, we mark the previous report `superseded` and issue a new one.
    """

    ss = await session.get(ScreeningSessionModel, root_session_id)
    if ss is None:
        raise ReportingError(f"Root session {root_session_id} not found")
    if ss.parent_session_id is not None:
        raise ReportingError(
            "Reports can only be issued for root sessions (parent_session_id IS NULL)"
        )

    result = await compose(session, root_session_id=root_session_id)

    existing = await session.execute(
        select(ReportModel).where(
            and_(
                ReportModel.root_session_id == root_session_id,
                ReportModel.status == "issued",
            )
        )
    )
    current = existing.scalar_one_or_none()

    if current is not None and current.integrity_hash == result.integrity_hash:
        # Nothing changed — return the existing report.
        return current

    now = datetime.now(timezone.utc)

    if current is not None:
        current.status = "superseded"
        current.supersede_reason = "source_drift"
        event_bus.publish(report_superseded(current.id, current.id, "source_drift"))

    issued_by_tag = _encode_issuer(issued_by, trigger)

    new_report = ReportModel(
        id=uuid.uuid4(),
        root_session_id=ss.id,
        patient_id=result.patient_id,
        episode_id=result.episode_id,
        task_id=ss.task_id,
        status="issued",
        supersedes_id=current.id if current is not None else None,
        supersede_reason=None,
        revoke_reason=None,
        revoked_by=None,
        revoked_at=None,
        snapshot=result.snapshot.model_dump(mode="json"),
        snapshot_schema_version="1",
        integrity_hash=result.integrity_hash,
        model_version_id=result.model_version_id,
        ontology_version=result.ontology_version,
        run_fingerprint=result.run_fingerprint,
        issued_by=issued_by_tag,
        issue_trigger=trigger if trigger in ("auto", "manual") else "auto",
        created_at=now,
    )
    session.add(new_report)
    await session.flush()

    event_bus.publish(report_issued(new_report.id, ss.id, trigger))
    return new_report


# ── Read-side ──────────────────────────────────────────────────────────


async def get_report(session: AsyncSession, *, report_id: uuid.UUID) -> ReportModel:
    r = await session.get(ReportModel, report_id)
    if r is None:
        raise ReportingError(f"Report {report_id} not found")
    return r


def _build_report_filter(
    *,
    patient_id: uuid.UUID | None,
    episode_id: uuid.UUID | None,
    status: str | None,
    archived: bool | None,
) -> list:
    conds: list = []
    if patient_id is not None:
        conds.append(ReportModel.patient_id == patient_id)
    if episode_id is not None:
        conds.append(ReportModel.episode_id == episode_id)
    if status is not None:
        conds.append(ReportModel.status == status)
    if archived is True:
        conds.append(ReportModel.archived_at.is_not(None))
    elif archived is False:
        conds.append(ReportModel.archived_at.is_(None))
    return conds


async def list_reports(
    session: AsyncSession,
    *,
    patient_id: uuid.UUID | None = None,
    episode_id: uuid.UUID | None = None,
    status: str | None = None,
    archived: bool | None = False,
    limit: int = 50,
    offset: int = 0,
) -> list[ReportModel]:
    """List reports.

    ``archived`` controls the soft-stash filter:
        * ``False`` (default) - only active reports (``archived_at IS NULL``).
        * ``True``             - only stashed reports (``archived_at IS NOT NULL``).
        * ``None``             - both buckets (admin / audit views).
    """
    conds = _build_report_filter(
        patient_id=patient_id,
        episode_id=episode_id,
        status=status,
        archived=archived,
    )
    stmt = select(ReportModel)
    if conds:
        stmt = stmt.where(and_(*conds))
    stmt = stmt.order_by(ReportModel.created_at.desc()).limit(limit).offset(offset)
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def count_reports(
    session: AsyncSession,
    *,
    patient_id: uuid.UUID | None = None,
    episode_id: uuid.UUID | None = None,
    status: str | None = None,
    archived: bool | None = False,
) -> int:
    """Cheap COUNT(*) over the same filter shape as ``list_reports``.

    Used by callers (e.g. UI badges) that need an honest total which is
    *not* clamped to the page slice. The previous behaviour of returning
    ``len(rows)`` as ``total`` from the list endpoint silently capped the
    badge at ``page_size`` and is the root cause of the "Stashed count
    matches Active count" symptom.
    """
    conds = _build_report_filter(
        patient_id=patient_id,
        episode_id=episode_id,
        status=status,
        archived=archived,
    )
    stmt = select(func.count()).select_from(ReportModel)
    if conds:
        stmt = stmt.where(and_(*conds))
    result = await session.execute(stmt)
    return int(result.scalar_one() or 0)


# ── Revoke ─────────────────────────────────────────────────────────────


async def revoke_report(
    session: AsyncSession,
    *,
    report_id: uuid.UUID,
    revoked_by: uuid.UUID,
    reason: str,
) -> ReportModel:
    r = await get_report(session, report_id=report_id)
    if r.status == "revoked":
        raise ReportingError("Report already revoked")
    if not reason.strip():
        raise ReportingError("Revocation reason is required")
    r.status = "revoked"
    r.revoke_reason = reason.strip()
    r.revoked_by = revoked_by
    r.revoked_at = datetime.now(timezone.utc)
    await session.flush()
    event_bus.publish(report_revoked(r.id, revoked_by, reason))
    return r


# ── Archive / unarchive (soft "stash" toggle) ─────────────────────────
#
# Distinct from clinical revocation: archive is a reversible UI tidy that
# hides the report from the default Studio list. The frozen snapshot, PDF,
# integrity hash and addendums all stay intact and remain resolvable by id.


async def archive_report(
    session: AsyncSession,
    *,
    report_id: uuid.UUID,
    archived_by: uuid.UUID,
) -> ReportModel:
    r = await get_report(session, report_id=report_id)
    if r.archived_at is not None:
        return r  # already stashed; idempotent
    r.archived_at = datetime.now(timezone.utc)
    r.archived_by = archived_by
    await session.flush()
    return r


async def unarchive_report(
    session: AsyncSession,
    *,
    report_id: uuid.UUID,
) -> ReportModel:
    r = await get_report(session, report_id=report_id)
    if r.archived_at is None:
        return r  # already active; idempotent
    r.archived_at = None
    r.archived_by = None
    await session.flush()
    return r


# ── Helpers ────────────────────────────────────────────────────────────


def _encode_issuer(issued_by: uuid.UUID | str, trigger: str) -> str:
    if trigger == "auto":
        return "system"
    if isinstance(issued_by, uuid.UUID):
        return f"user:{issued_by}"
    return str(issued_by)


__all__ = [
    "ReportingError",
    "issue_report",
    "get_report",
    "list_reports",
    "count_reports",
    "revoke_report",
    "archive_report",
    "unarchive_report",
]
