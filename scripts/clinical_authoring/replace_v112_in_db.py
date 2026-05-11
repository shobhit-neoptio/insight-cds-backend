"""One-shot: replace published v1.1.2 in DB with the freshly-authored workbook.

DESTRUCTIVE:
  1. Deletes 8 finalized reports + 21 screening_results + 307 screening_responses
     + 22 screening_sessions in tenant_avengers that point at the OLD v1.1.2.
  2. Deletes the OLD shared.clinical_model_versions row for v1.1.2
     (CASCADE removes its 5 modules, 286 algorithms, 186 findings,
     191 signals, 62 enumerations, 140 finding_relationships).
  3. Re-imports ../InsightCDS-Clinical-Model-v1.1.2.xlsx via the same
     parse_workbook -> validate_model -> persist_model pipeline Studio uses.
  4. Marks the new version 'published' (auto-retiring any other published
     version under model_id=INSIGHT-CDS).

Run from backend root with venv active:

    python scripts/clinical_authoring/replace_v112_in_db.py
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

from sqlalchemy import select, text

from neoptio.infrastructure.persistence.database import async_session_factory
from neoptio.modules.assessment.application.excel_parser import (
    ExcelParseError,
    parse_workbook,
)
from neoptio.modules.assessment.application.model_validator import validate_model
from neoptio.modules.assessment.application.model_writer import persist_model
from neoptio.modules.assessment.infrastructure.models import (
    ClinicalAssessmentModel,
    ClinicalModelVersionModel,
    ClinicalModuleModel,
    ClinicalSignalModel,
)

MODEL_ID = "INSIGHT-CDS"
TARGET_VERSION = "1.1.2"
WORKBOOK = Path(__file__).resolve().parents[2].parent / "InsightCDS-Clinical-Model-v1.1.2.xlsx"


def banner(msg: str) -> None:
    print()
    print("=" * 78)
    print(f"  {msg}")
    print("=" * 78)


async def _purge_old_v112(session) -> UUID | None:
    """Delete OLD v1.1.2 + every avengers session/response/result/report tied to it.

    Returns the old model_version uuid that was deleted (or None if nothing to do).
    """
    row = (
        await session.execute(
            select(ClinicalModelVersionModel).where(
                ClinicalModelVersionModel.model_id == MODEL_ID,
                ClinicalModelVersionModel.version == TARGET_VERSION,
            )
        )
    ).scalar_one_or_none()

    if row is None:
        print(f"[purge] No existing {MODEL_ID} v{TARGET_VERSION} to purge.")
        return None

    old_id = row.id
    print(f"[purge] Old {MODEL_ID} v{TARGET_VERSION} = {old_id} ({row.status})")

    sids = [
        r[0]
        for r in (
            await session.execute(
                text(
                    "select id from tenant_avengers.screening_sessions where model_version_id = :id"
                ),
                {"id": str(old_id)},
            )
        ).all()
    ]
    print(f"[purge] tenant_avengers screening_sessions to delete: {len(sids)}")

    if sids:
        report_ids = [
            r[0]
            for r in (
                await session.execute(
                    text(
                        """
                        with recursive doomed_reports(id) as (
                            select id from tenant_avengers.reports where root_session_id = ANY(:ids)
                            union
                            select r.id from tenant_avengers.reports r
                            join doomed_reports d on r.supersedes_id = d.id
                        )
                        select id from doomed_reports
                        """
                    ),
                    {"ids": sids},
                )
            ).all()
        ]
        print(f"[purge]   reports (transitive closure incl. supersedes): {len(report_ids)}")

        if report_ids:
            n = (
                await session.execute(
                    text(
                        "delete from tenant_avengers.report_addendums where report_id = ANY(:ids)"
                    ),
                    {"ids": report_ids},
                )
            ).rowcount
            print(f"[purge]   deleted report_addendums: {n}")

            n = (
                await session.execute(
                    text("delete from tenant_avengers.reports where id = ANY(:ids)"),
                    {"ids": report_ids},
                )
            ).rowcount
            print(f"[purge]   deleted reports: {n}")

        n = (
            await session.execute(
                text(
                    "delete from tenant_avengers.screening_results where session_id = ANY(:ids)"
                ),
                {"ids": sids},
            )
        ).rowcount
        print(f"[purge]   deleted screening_results: {n}")

        n = (
            await session.execute(
                text(
                    "delete from tenant_avengers.screening_responses where session_id = ANY(:ids)"
                ),
                {"ids": sids},
            )
        ).rowcount
        print(f"[purge]   deleted screening_responses: {n}")

        n = (
            await session.execute(
                text(
                    "delete from tenant_avengers.screening_sessions where id = ANY(:ids)"
                ),
                {"ids": sids},
            )
        ).rowcount
        print(f"[purge]   deleted screening_sessions: {n}")

    await session.delete(row)
    print(
        f"[purge] deleted shared.clinical_model_versions row for v{TARGET_VERSION} "
        f"(CASCADE removed clinical_modules / algorithms / findings / signals / enumerations / finding_relationships)"
    )
    return old_id


async def _reimport(session) -> object:
    print(f"[import] Reading workbook: {WORKBOOK}")
    file_bytes = WORKBOOK.read_bytes()

    try:
        parsed = parse_workbook(file_bytes)
    except ExcelParseError as exc:
        print(f"[import] PARSE FAILED: {exc}", file=sys.stderr)
        raise

    validation = validate_model(parsed)
    if not validation.is_valid:
        print(
            f"[import] VALIDATION FAILED ({len(validation.errors)} error(s)):",
            file=sys.stderr,
        )
        for err in validation.errors[:25]:
            row_info = f" row {err.row}" if err.row else ""
            print(
                f"  - [{err.stage}] {err.sheet}{row_info}: {err.message}",
                file=sys.stderr,
            )
        if len(validation.errors) > 25:
            print(f"  ... {len(validation.errors) - 25} more", file=sys.stderr)
        raise SystemExit(3)

    if validation.warnings:
        print(f"[import] {len(validation.warnings)} warning(s):")
        for w in validation.warnings[:15]:
            print(f"  - [{w.stage}] {w.sheet}: {w.message}")
        if len(validation.warnings) > 15:
            print(f"  ... {len(validation.warnings) - 15} more")
    else:
        print("[import] no validation warnings")

    summary = await persist_model(session, parsed, validation, MODEL_ID, TARGET_VERSION)

    others = await session.execute(
        select(ClinicalModelVersionModel).where(
            ClinicalModelVersionModel.model_id == MODEL_ID,
            ClinicalModelVersionModel.status == "published",
            ClinicalModelVersionModel.id != summary.model_version_id,
        )
    )
    now = datetime.now(timezone.utc)
    for prev in others.scalars().all():
        prev.status = "retired"
        print(f"[import] retired previously published v{prev.version} ({prev.id})")

    new_mv = await session.get(ClinicalModelVersionModel, summary.model_version_id)
    assert new_mv is not None
    new_mv.status = "published"
    new_mv.published_at = now
    print(f"[import] published new v{TARGET_VERSION} ({summary.model_version_id})")

    return summary


async def _shape_check(session, model_version_id) -> None:
    result = await session.execute(
        select(ClinicalAssessmentModel)
        .join(ClinicalModuleModel)
        .where(ClinicalModuleModel.model_version_id == model_version_id)
    )
    assessments = list(result.scalars().all())

    nodes_total = nodes_with_responses = nodes_with_signals = nodes_with_score = 0
    sample = None
    screening_codes = []
    for asm in assessments:
        graph = asm.question_graph
        nodes = (
            graph
            if isinstance(graph, list)
            else (graph.get("nodes") if isinstance(graph, dict) else [])
        ) or []
        if asm.assessment_code.startswith("LS_"):
            screening_codes.append(asm.assessment_code)
        for node in nodes:
            nodes_total += 1
            responses = node.get("responses")
            if isinstance(responses, dict) and responses:
                nodes_with_responses += 1
                for body in responses.values():
                    if isinstance(body, dict):
                        if body.get("signals"):
                            nodes_with_signals += 1
                        if body.get("score"):
                            nodes_with_score += 1
        if sample is None and nodes:
            for node in nodes:
                if isinstance(node.get("responses"), dict) and node.get("responses"):
                    sample = (asm.assessment_code, node)
                    break

    print()
    print("[verify] question_graph shape check (v1.1.x):")
    print(f"  - assessments               {len(assessments)}")
    print(f"  - nodes total               {nodes_total}")
    print(f"  - nodes with responses{{}}    {nodes_with_responses}")
    print(f"  - answer entries w/ signals {nodes_with_signals}")
    print(f"  - answer entries w/ score>0 {nodes_with_score}")
    print(f"  - screening assessments     {screening_codes}")

    sigs = await session.execute(
        select(ClinicalSignalModel).where(
            ClinicalSignalModel.model_version_id == model_version_id
        )
    )
    print(f"  - clinical_signals rows     {len(list(sigs.scalars().all()))}")

    if sample is not None:
        code, node = sample
        print()
        print(f"[verify] Sample node from {code}:")
        print(json.dumps(node, indent=2, default=str)[:1200])


async def main() -> int:
    if not WORKBOOK.exists():
        print(f"workbook missing: {WORKBOOK}", file=sys.stderr)
        return 1

    banner(f"Replacing {MODEL_ID} v{TARGET_VERSION} in DB")
    print(f"  source workbook: {WORKBOOK}")

    async with async_session_factory() as session:
        async with session.begin():
            await _purge_old_v112(session)
            await session.flush()
            summary = await _reimport(session)

        print()
        print("[done] commit OK. Import summary:")
        print(f"  - model_version_id        {summary.model_version_id}")
        print(f"  - modules                 {summary.modules}")
        print(f"  - assessments             {summary.assessments}")
        print(f"  - questions               {summary.questions}")
        print(f"  - enumerations            {summary.enumerations}")
        print(f"  - algorithms              {summary.algorithms}")
        print(f"  - findings                {summary.findings}")
        print(f"  - finding_relationships   {summary.finding_relationships}")
        print(f"  - signals                 {summary.signals}")

    async with async_session_factory() as session:
        await _shape_check(session, summary.model_version_id)

    print()
    print("[done] v1.1.2 is now live in the app database.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
