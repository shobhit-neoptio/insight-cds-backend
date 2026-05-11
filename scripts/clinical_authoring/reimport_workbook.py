"""One-shot: import a v1.1.0 clinical-model workbook directly into the DB.

Bypasses the FastAPI HTTP layer (no auth needed) and goes straight
through ``parse_workbook -> validate_model -> persist_model`` — the same
code path Studio's upload uses. Optionally retires the previous
published version and publishes the freshly imported one.

Run from the backend root with the venv active:

    python scripts/clinical_authoring/reimport_workbook.py \
        --xlsx ../InsightCDS-Clinical-Model-v1.1.0.xlsx \
        --model-id INSIGHT-CDS \
        --version 1.1.0 \
        --publish

Pre-1.1.0 workbooks (with positional ``target`` columns or a ``criteriaMap``
column) will fail validation. Use ``verify_v110_workbook.py`` first if you
want to dry-run a workbook against the v1.1.0 contract.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select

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


def _bullet(label: str, value: object) -> str:
    return f"  - {label:<28} {value}"


async def _run(xlsx: Path, model_id: str, version: str, publish: bool) -> int:
    print(f"[reimport] Reading workbook: {xlsx}")
    file_bytes = xlsx.read_bytes()

    try:
        parsed = parse_workbook(file_bytes)
    except ExcelParseError as exc:
        print(f"[reimport] PARSE FAILED: {exc}", file=sys.stderr)
        return 2

    validation = validate_model(parsed)
    if not validation.is_valid:
        print(
            f"[reimport] VALIDATION FAILED ({len(validation.errors)} error(s)):",
            file=sys.stderr,
        )
        for err in validation.errors[:25]:
            row = f" row {err.row}" if err.row else ""
            print(f"  - [{err.stage}] {err.sheet}{row}: {err.message}", file=sys.stderr)
        if len(validation.errors) > 25:
            print(f"  ... {len(validation.errors) - 25} more", file=sys.stderr)
        return 3
    if validation.warnings:
        print(f"[reimport] {len(validation.warnings)} warning(s):")
        for w in validation.warnings[:15]:
            print(f"  - [{w.stage}] {w.sheet}: {w.message}")
        if len(validation.warnings) > 15:
            print(f"  ... {len(validation.warnings) - 15} more")

    async with async_session_factory() as session:
        existing = await session.execute(
            select(ClinicalModelVersionModel).where(
                ClinicalModelVersionModel.model_id == model_id,
                ClinicalModelVersionModel.version == version,
            )
        )
        if existing.scalar_one_or_none() is not None:
            print(
                f"[reimport] ABORT: model_id={model_id} version={version} already "
                f"exists. Pick a different --version or delete the existing row.",
                file=sys.stderr,
            )
            return 4

        summary = await persist_model(session, parsed, validation, model_id, version)

        if publish:
            published = await session.execute(
                select(ClinicalModelVersionModel).where(
                    ClinicalModelVersionModel.model_id == model_id,
                    ClinicalModelVersionModel.status == "published",
                    ClinicalModelVersionModel.id != summary.model_version_id,
                )
            )
            now = datetime.now(timezone.utc)
            for prev in published.scalars().all():
                prev.status = "retired"
                print(
                    f"[reimport] Retired previous published version "
                    f"{prev.version} ({prev.id})"
                )

            new_mv = await session.get(
                ClinicalModelVersionModel, summary.model_version_id
            )
            assert new_mv is not None
            new_mv.status = "published"
            new_mv.published_at = now

        await session.commit()

    print()
    print("[reimport] Import summary:")
    print(_bullet("model_version_id", summary.model_version_id))
    print(_bullet("modules", summary.modules))
    print(_bullet("assessments", summary.assessments))
    print(_bullet("questions", summary.questions))
    print(_bullet("enumerations", summary.enumerations))
    print(_bullet("algorithms", summary.algorithms))
    print(_bullet("findings", summary.findings))
    print(_bullet("finding_relationships", summary.finding_relationships))
    print(_bullet("signals", summary.signals))

    async with async_session_factory() as session:
        await _print_jsonb_shape_check(session, summary.model_version_id)

    return 0


async def _print_jsonb_shape_check(session, model_version_id) -> None:
    """Confirm v1.1.0 ``responses`` JSONB landed on every Facts node."""
    result = await session.execute(
        select(ClinicalAssessmentModel)
        .join(ClinicalModuleModel)
        .where(ClinicalModuleModel.model_version_id == model_version_id)
    )
    assessments = list(result.scalars().all())
    if not assessments:
        print("[reimport] (no assessments to sample)")
        return

    nodes_total = 0
    nodes_with_responses = 0
    nodes_with_signals = 0
    nodes_with_score = 0
    sample = None
    for asm in assessments:
        graph = asm.question_graph
        nodes = (
            graph if isinstance(graph, list) else (graph.get("nodes") if isinstance(graph, dict) else [])
        ) or []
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
    print("[reimport] question_graph shape check (v1.1.0):")
    print(_bullet("nodes total", nodes_total))
    print(_bullet("nodes with responses{}", nodes_with_responses))
    print(_bullet("answer entries with signals", nodes_with_signals))
    print(_bullet("answer entries with score>0", nodes_with_score))

    sig_count = await session.execute(
        select(ClinicalSignalModel).where(
            ClinicalSignalModel.model_version_id == model_version_id
        )
    )
    print(_bullet("clinical_signals rows", len(list(sig_count.scalars().all()))))

    if sample is not None:
        code, node = sample
        print()
        print(f"[reimport] Sample node from {code}:")
        print(json.dumps(node, indent=2, default=str))


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--xlsx", type=Path, required=True, help="Path to a v1.1.0 .xlsx workbook")
    p.add_argument("--model-id", default="INSIGHT-CDS")
    p.add_argument("--version", required=True, help="e.g. 1.1.0")
    p.add_argument(
        "--publish",
        action="store_true",
        help="Retire any previously published version with the same model_id "
        "and mark this import as published.",
    )
    return p.parse_args()


def main() -> int:
    args = _parse_args()
    if not args.xlsx.exists():
        print(f"[reimport] Workbook not found: {args.xlsx}", file=sys.stderr)
        return 1
    return asyncio.run(_run(args.xlsx, args.model_id, args.version, args.publish))


if __name__ == "__main__":
    sys.exit(main())
