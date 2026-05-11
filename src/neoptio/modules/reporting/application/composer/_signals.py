"""Signals block — derived from question_graph responses[v].signals."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from neoptio.modules.assessment.application.signal_derivation import (
    DerivedSignal,
    derive_signals,
    findings_for_signal,
    load_signal_index,
)
from neoptio.modules.assessment.infrastructure.models import ScreeningResponseModel

from ...domain.snapshot import Signal, SignalsBlock
from ._bundle import _SourceBundle


async def _build_signals_block(
    session: AsyncSession, b: _SourceBundle
) -> SignalsBlock:
    """Spec-defined CDS signals derived from `responses[answer].signals`.

    Walks every response in the run; for each response on a question whose
    node has a populated ``responses`` map, fires every signal listed
    under the matching answer-value key. Labels and domains come from
    the per-version ``clinical_signals`` dictionary; ``finding_codes``
    is derived on demand by walking algorithms (never persisted).
    """
    sig_index = await load_signal_index(session, b.model_version_id)
    if not sig_index.expected_by_question:
        return SignalsBlock(items=[])

    all_responses: list[ScreeningResponseModel] = []
    for resps in b.responses_by_session.values():
        all_responses.extend(resps)

    derived: list[DerivedSignal] = await derive_signals(
        session,
        b.model_version_id,
        all_responses,
        index=sig_index,
    )

    items: list[Signal] = []
    for ds in derived:
        related = await findings_for_signal(session, b.model_version_id, ds.code)
        items.append(
            Signal(
                code=ds.code,
                label=ds.label,
                domain=ds.domain,
                sources=list(ds.source_questions),
                finding_codes=related,
            )
        )

    items.sort(key=lambda s: (s.domain, s.code))
    return SignalsBlock(items=items)


__all__ = ["_build_signals_block"]
