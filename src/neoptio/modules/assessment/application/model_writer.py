"""Model writer — clinical-model v1.1.0.

Persists a validated workbook into the shared schema in a single transaction.
Each question_graph node carries the unified ``responses`` JSONB; the legacy
parallel ``target`` / ``signal_codes`` columns and the algorithm
``criteria_map`` field are gone.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ..infrastructure.models import (
    ClinicalAlgorithmModel,
    ClinicalAssessmentModel,
    ClinicalEnumerationModel,
    ClinicalFindingModel,
    ClinicalFindingRelationshipModel,
    ClinicalModelVersionModel,
    ClinicalModuleModel,
    ClinicalSignalModel,
)
from .excel_parser import ParsedModel
from .model_validator import ValidationResult


@dataclass
class ImportSummary:
    model_version_id: uuid.UUID = field(default_factory=uuid.uuid4)
    modules: int = 0
    assessments: int = 0
    questions: int = 0
    enumerations: int = 0
    algorithms: int = 0
    findings: int = 0
    finding_relationships: int = 0
    signals: int = 0


async def persist_model(
    session: AsyncSession,
    parsed: ParsedModel,
    validation: ValidationResult,
    model_id: str,
    version: str,
) -> ImportSummary:
    """Write a validated model into the shared schema. Caller commits."""
    summary = ImportSummary()

    model_name = parsed.metadata.get("Model Name", model_id)

    questions_hash = _hash_json(_build_question_graphs_by_assessment(parsed))
    algorithms_hash = _hash_json(validation.algorithm_asts)
    enumerations_hash = _hash_json(
        [
            {k: v for k, v in e.items() if not k.startswith("_")}
            for e in parsed.enumerations
        ]
    )
    signals_payload = _build_signals_payload(parsed)

    version_model = ClinicalModelVersionModel(
        id=summary.model_version_id,
        model_id=model_id,
        model_name=model_name,
        version=version,
        status="draft",
        questions_hash=questions_hash,
        algorithms_hash=algorithms_hash,
        enumerations_hash=enumerations_hash,
    )
    session.add(version_model)

    module_id_map: dict[str, uuid.UUID] = {}
    for mod in parsed.modules:
        code = str(mod.get("moduleCode", "")).strip()
        if not code:
            continue
        mid = uuid.uuid4()
        module_id_map[code] = mid
        session.add(ClinicalModuleModel(
            id=mid,
            model_version_id=summary.model_version_id,
            module_code=code,
            module_type="assessment",
            is_user_assignable=_to_bool(mod.get("isUserAssignable")),
            name=str(mod.get("name", "")).strip(),
            client_friendly_name=_to_str(mod.get("clientFriendlyName")),
            description=_to_str(mod.get("description")),
            estimated_duration=_to_str(mod.get("estimatedDuration")),
        ))
        summary.modules += 1

    question_graphs = _build_question_graphs_by_assessment(parsed)

    for asm in parsed.assessments:
        code = str(asm.get("assessmentCode", "")).strip()
        if not code:
            continue
        mc = str(asm.get("moduleCode", "")).strip()
        mid = module_id_map.get(mc)
        if mid is None:
            continue
        qg = question_graphs.get(code, [])
        session.add(ClinicalAssessmentModel(
            id=uuid.uuid4(),
            module_id=mid,
            assessment_code=code,
            level=_to_level(asm.get("level")),
            is_user_assignable=_to_bool(asm.get("isUserAssignable")),
            name=str(asm.get("name", "")).strip(),
            client_friendly_name=_to_str(asm.get("clientFriendlyName")),
            description=_to_str(asm.get("description")),
            estimated_duration=_to_str(asm.get("estimatedDuration")),
            question_graph=qg,
        ))
        summary.assessments += 1
        summary.questions += len(qg)

    for enum_row in parsed.enumerations:
        et = enum_row.get("enumerationType")
        if not et:
            continue
        session.add(ClinicalEnumerationModel(
            id=uuid.uuid4(),
            model_version_id=summary.model_version_id,
            enumeration_type=str(et).strip(),
            language_code=str(enum_row.get("languageCode", "en_CA")).strip(),
            seq=_to_int(enum_row.get("seq"), 0),
            value=str(enum_row.get("value", "")).strip(),
            derived_value=_to_str(enum_row.get("derivedValue")),
            tags=_to_str(enum_row.get("tags")),
        ))
        summary.enumerations += 1

    for algo_row in parsed.algorithms:
        algo_id = algo_row.get("algorithmId")
        if not algo_id:
            continue
        algo_id = str(algo_id).strip()
        ast = validation.algorithm_asts.get(algo_id)
        if ast is None:
            continue
        session.add(ClinicalAlgorithmModel(
            id=uuid.uuid4(),
            model_version_id=summary.model_version_id,
            algorithm_id=algo_id,
            event=str(algo_row.get("event", "")).strip(),
            assessment_code=_to_str(algo_row.get("assessmentCode")),
            finding_code=_to_str(algo_row.get("findingCode")),
            priority=_to_int(algo_row.get("priority"), None),
            algorithm=ast,
            description=_to_str(algo_row.get("description")),
            change_control=_to_str(algo_row.get("changeControl")),
        ))
        summary.algorithms += 1

    for finding in parsed.findings:
        code = finding.get("findingCode")
        if not code:
            continue
        session.add(ClinicalFindingModel(
            id=uuid.uuid4(),
            model_version_id=summary.model_version_id,
            finding_code=str(code).strip(),
            name=str(finding.get("name", "")).strip(),
            dsm5tr_disorder_name=_to_str(finding.get("dsm5TrDisorderName")),
            client_friendly_name=_to_str(finding.get("clientFriendlyName")),
            icd10_code=_to_str(finding.get("icd10Code")),
            tags=_to_str(finding.get("tags")),
        ))
        summary.findings += 1

    for rel in parsed.finding_relationships:
        src = rel.get("sourceFindingCode")
        tgt = rel.get("targetFindingCode")
        if not src or not tgt:
            continue
        session.add(ClinicalFindingRelationshipModel(
            id=uuid.uuid4(),
            model_version_id=summary.model_version_id,
            source_finding_code=str(src).strip(),
            target_finding_code=str(tgt).strip(),
            sequence=_to_int(rel.get("sequence"), 0),
            relationship_type_code=str(rel.get("relationshipTypeCode", "")).strip(),
            descriptor=_to_str(rel.get("descriptor")),
        ))
        summary.finding_relationships += 1

    for sig in signals_payload:
        session.add(ClinicalSignalModel(
            id=uuid.uuid4(),
            model_version_id=summary.model_version_id,
            signal_code=sig["signal_code"],
            label=sig["label"],
            domain=sig["domain"],
            description=sig.get("description"),
            display_order=sig.get("display_order"),
            replaces=sig.get("replaces"),
            tags=sig.get("tags"),
        ))
        summary.signals += 1

    return summary


# ── helpers ───────────────────────────────────────────────────────────────


def _build_signals_payload(parsed: ParsedModel) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for sig in parsed.signals:
        code = _to_str(sig.get("signalCode"))
        if not code:
            continue
        out.append(
            {
                "signal_code": code,
                "label": _to_str(sig.get("label")) or code,
                "domain": _to_str(sig.get("domain")) or "",
                "description": _to_str(sig.get("description")),
                "display_order": _to_int(sig.get("displayOrder"), None),
                "replaces": _to_str(sig.get("replaces")),
                "tags": _to_str(sig.get("tags")),
            }
        )
    out.sort(key=lambda r: r["signal_code"])
    return out


def _build_question_graphs_by_assessment(
    parsed: ParsedModel,
) -> dict[str, list[dict[str, Any]]]:
    """Group facts by assessmentId and serialise each as a question_graph node.

    Each node carries a single ``responses`` JSONB map:
    ``{answer_value: {target, signals, score}}`` (or ``{"*": {target}}`` on
    non-enum rows).
    """
    groups: dict[str, list[tuple[int, dict[str, Any]]]] = defaultdict(list)
    for i, fact in enumerate(parsed.facts):
        aid = fact.get("assessmentId")
        if aid:
            groups[str(aid).strip()].append((i, fact))

    out: dict[str, list[dict[str, Any]]] = {}
    for aid, fact_rows in groups.items():
        nodes: list[dict[str, Any]] = []
        for seq, (_idx, fact) in enumerate(fact_rows, start=1):
            responses = fact.get("responses") or {}
            node: dict[str, Any] = {
                "node_id": str(fact.get("nodeId", "")).strip(),
                "fact_id": _to_str(fact.get("factId")) or "",
                "fact_group": _to_str(fact.get("factGroup")),
                "node_text": str(fact.get("nodeText", "")).strip(),
                "data_type": str(fact.get("dataType", "")).strip().lower(),
                "is_deterministic": _to_bool(fact.get("isDeterministic")),
                "enumeration_type": _to_str(fact.get("enumerationType")),
                "responses": _normalise_responses(responses) if responses else None,
                "is_restart_point": _to_bool(fact.get("isRestartPoint")),
                "sequence": seq,
            }
            nodes.append(node)
        out[aid] = nodes
    return out


def _normalise_responses(
    responses: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Strip junk keys and stable-sort signals so the JSONB hash is deterministic."""
    out: dict[str, dict[str, Any]] = {}
    for k, body in responses.items():
        signals = list(body.get("signals") or [])
        out[k] = {
            "target": str(body.get("target") or "").strip(),
            "signals": signals,
            "score": int(body.get("score") or 0),
        }
    return out


def _hash_json(data: Any) -> str:
    serialized = json.dumps(data, sort_keys=True, default=str)
    return hashlib.sha256(serialized.encode()).hexdigest()


def _to_str(val: Any) -> str | None:
    if val is None:
        return None
    s = str(val).strip()
    return s if s else None


def _to_bool(val: Any) -> bool:
    if val is None:
        return False
    if isinstance(val, bool):
        return val
    s = str(val).strip().lower()
    return s in ("true", "1", "yes")


def _to_int(val: Any, default: int | None) -> int | None:
    if val is None:
        return default
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


_LEVEL_INT_TO_TEXT = {0: "L0", 1: "L1", 2: "L2", 3: "L3"}


def _to_level(val: Any) -> str:
    """Coerce a workbook ``level`` cell to its canonical text label.

    Accepts:
      * Integers / numeric strings ``0``\u2013``3`` \u2192 ``L0``\u2013``L3``.
      * Strings already in canonical form: ``L0``/``L1``/``L2``/``L3``.
      * The reserved literal ``screening`` (case-insensitive) for the
        standardized self-report tier (PHQ-9, GAD-7, AUDIT, ...).
      * Any other non-empty string is passed through verbatim so authors
        can extend the taxonomy without code changes.

    Empty/None defaults to ``L0`` (the intake/intro tier).
    """
    if val is None:
        return "L0"
    if isinstance(val, bool):
        return "L0"
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        n = int(val)
        return _LEVEL_INT_TO_TEXT.get(n, str(n))
    s = str(val).strip()
    if not s:
        return "L0"
    if s.isdigit():
        n = int(s)
        return _LEVEL_INT_TO_TEXT.get(n, s)
    if s.lower() == "screening":
        return "screening"
    return s
