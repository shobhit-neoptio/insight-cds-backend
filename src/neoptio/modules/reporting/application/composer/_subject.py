"""Subject block + small demographic helpers."""

from __future__ import annotations

from datetime import date, datetime, timezone

from ...domain.snapshot import (
    Demographics,
    SubjectBlock,
    SubjectBlockData,
    SubjectRef,
)
from ._bundle import _SourceBundle


def _initials(first: str | None, last: str | None) -> str:
    a = (first or "").strip()[:1].upper()
    b = (last or "").strip()[:1].upper()
    return (a + b) or "--"


def _age_years(dob: date) -> int:
    today = datetime.now(timezone.utc).date()
    years = today.year - dob.year
    if (today.month, today.day) < (dob.month, dob.day):
        years -= 1
    return years


def _build_subject_block(b: _SourceBundle) -> SubjectBlock:
    p = b.patient
    initials = _initials(p.first_name, p.last_name)
    age = _age_years(p.date_of_birth) if p.date_of_birth else None

    episode_ref = None
    if b.episode is not None:
        episode_ref = SubjectRef(
            id=str(b.episode.id),
            code=None,
            title=b.episode.title,
        )

    task_ref = SubjectRef(
        id=str(b.task.id),
        code=b.task.task_type,
        title=b.task.title,
    )

    return SubjectBlock(
        data=SubjectBlockData(
            patient_id=str(p.id),
            initials=initials,
            demographics=Demographics(
                date_of_birth=p.date_of_birth.isoformat() if p.date_of_birth else None,
                age_years=age,
                sex=p.sex,
                gender_identity=p.gender_identity,
                language_preference=p.language_preference,
            ),
            episode=episode_ref,
            task=task_ref,
            issued_at=datetime.now(timezone.utc),
        )
    )


__all__ = ["_initials", "_age_years", "_build_subject_block"]
