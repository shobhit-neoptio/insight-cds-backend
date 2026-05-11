"""Addendum service — append-only clinician notes attached to a report."""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..infrastructure.models import ReportAddendumModel, ReportModel


class AddendumError(Exception):
    pass


async def add_addendum(
    session: AsyncSession,
    *,
    report_id: uuid.UUID,
    author_id: uuid.UUID,
    author_display_name: str,
    body: str,
) -> ReportAddendumModel:
    body = (body or "").strip()
    if not body:
        raise AddendumError("Addendum body cannot be empty")

    r = await session.get(ReportModel, report_id)
    if r is None:
        raise AddendumError(f"Report {report_id} not found")
    if r.status == "revoked":
        raise AddendumError("Cannot add addendum to a revoked report")

    now = datetime.now(timezone.utc)
    payload = f"{report_id}|{author_id}|{body}|{now.isoformat()}"
    integrity_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()

    addendum = ReportAddendumModel(
        id=uuid.uuid4(),
        report_id=report_id,
        author_id=author_id,
        author_display_name=author_display_name,
        body=body,
        signed_at=now,
        integrity_hash=integrity_hash,
        created_at=now,
    )
    session.add(addendum)
    await session.flush()
    return addendum


async def list_addendums(
    session: AsyncSession, *, report_id: uuid.UUID
) -> list[ReportAddendumModel]:
    result = await session.execute(
        select(ReportAddendumModel)
        .where(ReportAddendumModel.report_id == report_id)
        .order_by(ReportAddendumModel.signed_at)
    )
    return list(result.scalars().all())


__all__ = ["AddendumError", "add_addendum", "list_addendums"]
