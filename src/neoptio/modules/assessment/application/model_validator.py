"""Model validator — clinical-model v1.1.0.

Runs all referential-integrity stages against a parsed workbook. Errors are
collected across every stage so authors get the full repair list in one
pass instead of a fix-one, find-the-next loop.

Stages:
  1. (handled by ``excel_parser.parse_workbook``) — structural shape
  2. Modules + Assessments
  3. Enumerations
  R1. Responses cell semantics (v1.1.0): keys must match enum values; score
      is integer; signals must exist; target must resolve.
  4. Question graph (DAG) integrity + cycle detection
  5. Algorithms (DSL parse, cross-references, smoke test)
  6. Findings + relationships
  S1. Signals dictionary
  S2. Question -> signal references
  S3. Coverage advisories (warnings only)
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from .dsl_converter import DSLParseError, convert_dsl_to_ast, extract_references
from .excel_parser import ParsedModel
from ..domain.evaluator import EvaluationError, evaluate


SIGNAL_CODE_RE = re.compile(r"^SIG_[A-Z][A-Z0-9_]+$")
SIGNAL_DOMAIN_ENUM = "signalDomain"


@dataclass
class ValidationError:
    stage: str
    sheet: str
    row: int | None
    message: str
    raw_value: str = ""
    identifier: str = ""


@dataclass
class ValidationWarning:
    stage: str
    sheet: str
    message: str


@dataclass
class ValidationResult:
    errors: list[ValidationError] = field(default_factory=list)
    warnings: list[ValidationWarning] = field(default_factory=list)
    algorithm_asts: dict[str, dict[str, Any]] = field(default_factory=dict)

    @property
    def is_valid(self) -> bool:
        return len(self.errors) == 0


def validate_model(parsed: ParsedModel) -> ValidationResult:
    result = ValidationResult()

    _validate_modules(parsed, result)
    _validate_enumerations(parsed, result)
    _validate_responses_cells(parsed, result)
    _validate_question_graphs(parsed, result)
    _validate_algorithms(parsed, result)
    _validate_findings(parsed, result)
    _validate_signals_dictionary(parsed, result)
    _validate_question_signal_refs(parsed, result)
    _validate_signal_coverage(parsed, result)

    return result


# ── helpers ────────────────────────────────────────────────────────────────


def _build_enum_values_map(parsed: ParsedModel) -> dict[str, set[str]]:
    out: dict[str, set[str]] = defaultdict(set)
    for enum_row in parsed.enumerations:
        et = enum_row.get("enumerationType")
        v = enum_row.get("value")
        if et and v is not None:
            out[str(et).strip()].add(str(v).strip())
    return out


def _all_signals_in_responses(responses: dict[str, dict[str, Any]]) -> list[str]:
    """Flat list of signal codes across every answer of a node."""
    out: list[str] = []
    for body in responses.values():
        for c in body.get("signals", []) or []:
            if isinstance(c, str) and c:
                out.append(c)
    return out


# ── Stage 2: Modules + Assessments ─────────────────────────────────────────


def _validate_modules(parsed: ParsedModel, result: ValidationResult) -> None:
    seen_module_codes: set[str] = set()
    for i, mod in enumerate(parsed.modules):
        code = mod.get("moduleCode")
        if not code:
            result.errors.append(ValidationError(
                stage="module", sheet="Modules", row=i + 2,
                message="Missing moduleCode",
            ))
            continue
        code = str(code).strip()
        if code in seen_module_codes:
            result.errors.append(ValidationError(
                stage="module", sheet="Modules", row=i + 2,
                message=f"Duplicate moduleCode: '{code}'",
                identifier=code,
            ))
        seen_module_codes.add(code)

    seen_assessment_codes: set[str] = set()
    for i, asm in enumerate(parsed.assessments):
        code = asm.get("assessmentCode")
        mc = asm.get("moduleCode")
        if not code:
            result.errors.append(ValidationError(
                stage="module", sheet="Assessments", row=i + 2,
                message="Missing assessmentCode",
            ))
            continue
        code = str(code).strip()
        if code in seen_assessment_codes:
            result.errors.append(ValidationError(
                stage="module", sheet="Assessments", row=i + 2,
                message=f"Duplicate assessmentCode: '{code}'",
                identifier=code,
            ))
        seen_assessment_codes.add(code)

        if mc and str(mc).strip() not in seen_module_codes:
            result.errors.append(ValidationError(
                stage="module", sheet="Assessments", row=i + 2,
                message=f"assessmentCode '{code}' references unknown moduleCode '{mc}'",
                identifier=code,
            ))

    modules_with_assessments = {
        str(a.get("moduleCode", "")).strip()
        for a in parsed.assessments
        if a.get("moduleCode")
    }
    for code in seen_module_codes:
        if code not in modules_with_assessments:
            result.warnings.append(ValidationWarning(
                stage="module", sheet="Modules",
                message=f"Module '{code}' has no assessments",
            ))


# ── Stage 3: Enumerations ──────────────────────────────────────────────────


def _validate_enumerations(parsed: ParsedModel, result: ValidationResult) -> None:
    type_options: dict[str, list[int]] = defaultdict(list)
    seen_triples: set[tuple[str, str, int]] = set()

    for i, enum_row in enumerate(parsed.enumerations):
        et = enum_row.get("enumerationType")
        if not et:
            continue
        et = str(et).strip()

        lang = str(enum_row.get("languageCode", "en_CA")).strip()
        seq_raw = enum_row.get("seq")
        try:
            seq = int(seq_raw)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            result.errors.append(ValidationError(
                stage="enumeration", sheet="Enumerations", row=i + 2,
                message=f"Invalid seq value: {seq_raw!r}",
                identifier=et,
            ))
            continue

        value = enum_row.get("value")
        if not value or not str(value).strip():
            result.errors.append(ValidationError(
                stage="enumeration", sheet="Enumerations", row=i + 2,
                message=f"Empty value for enumerationType '{et}'",
                identifier=et,
            ))

        triple = (et, lang, seq)
        if triple in seen_triples:
            result.errors.append(ValidationError(
                stage="enumeration", sheet="Enumerations", row=i + 2,
                message=f"Duplicate (enumerationType, languageCode, seq): {triple}",
                identifier=et,
            ))
        seen_triples.add(triple)
        type_options[et].append(seq)

    for et, seqs in type_options.items():
        if len(seqs) < 1:
            result.errors.append(ValidationError(
                stage="enumeration", sheet="Enumerations", row=None,
                message=f"enumerationType '{et}' has no options",
                identifier=et,
            ))


# ── Stage R1: Responses cell semantics (v1.1.0) ────────────────────────────


def _validate_responses_cells(parsed: ParsedModel, result: ValidationResult) -> None:
    """Per-answer ``responses`` cell content.

    For every enumeration node:
      - keys must be a subset of the enum's value set
      - missing enum values are allowed (implies sequential fallback) but
        we surface a warning to keep an authoring backlog
      - body.score must be an integer
      - body.signals must be a list[str]; each must reference a signal in
        the Signals sheet (validated in Stage S2 alongside legacy hooks)
      - body.target either resolves to a real nodeId, the literal "EXIT",
        or is empty (sequential fallback)

    For non-enum nodes:
      - the only allowed key is ``*`` (wildcard); values are unconditional
      - signals must be empty (signals only fire from enum answers)
    """
    enum_values = _build_enum_values_map(parsed)
    node_ids = parsed.node_id_set

    for i, fact in enumerate(parsed.facts):
        sheet = fact.get("_sheet", "Facts")
        row = i + 2
        node_id = str(fact.get("nodeId") or "").strip() or "(unknown)"
        dt = str(fact.get("dataType") or "").strip().lower()
        responses = fact.get("responses") or {}

        if dt != "enumeration":
            bad = [k for k in responses.keys() if k != "*"]
            if bad:
                result.errors.append(ValidationError(
                    stage="responses", sheet=sheet, row=row,
                    message=(
                        f"Node '{node_id}' has dataType='{dt}' so responses "
                        f"may only carry the wildcard key '*'; got "
                        f"disallowed key(s) {sorted(bad)!r}"
                    ),
                    identifier=node_id,
                ))
            for k, body in responses.items():
                if body.get("signals"):
                    result.errors.append(ValidationError(
                        stage="responses", sheet=sheet, row=row,
                        message=(
                            f"Node '{node_id}' has dataType='{dt}' but "
                            f"responses['{k}'].signals is populated; "
                            f"signals only fire from enumeration answers"
                        ),
                        identifier=node_id,
                    ))
                _validate_target_resolves(
                    body.get("target", ""),
                    node_id=node_id,
                    sheet=sheet,
                    row=row,
                    result=result,
                    valid_node_ids=node_ids,
                )
            continue

        enum_type = str(fact.get("enumerationType") or "").strip()
        if not enum_type:
            bad_keys = [
                k for k in responses.keys()
                if k != "*" and str(k).strip()
            ]
            if bad_keys:
                result.errors.append(ValidationError(
                    stage="responses", sheet=sheet, row=row,
                    message=(
                        f"Node '{node_id}' has dataType='enumeration' but "
                        f"enumerationType could not be resolved for "
                        f"response keys {sorted(bad_keys)!r}"
                    ),
                    identifier=node_id,
                ))
            continue
        valid = enum_values.get(enum_type)
        if not valid:
            continue

        for k, body in responses.items():
            if k not in valid:
                result.errors.append(ValidationError(
                    stage="responses", sheet=sheet, row=row,
                    message=(
                        f"Node '{node_id}' responses key '{k}' is not a valid "
                        f"value of enumerationType '{enum_type}'"
                    ),
                    identifier=node_id,
                ))
                continue
            _validate_target_resolves(
                body.get("target", ""),
                node_id=node_id,
                sheet=sheet,
                row=row,
                result=result,
                valid_node_ids=node_ids,
            )
            score = body.get("score")
            if not isinstance(score, int):
                result.errors.append(ValidationError(
                    stage="responses", sheet=sheet, row=row,
                    message=(
                        f"Node '{node_id}' responses['{k}'].score must be an "
                        f"integer; got {score!r}"
                    ),
                    identifier=node_id,
                ))

        if responses:
            missing = sorted(valid - set(responses.keys()))
            if missing:
                result.warnings.append(ValidationWarning(
                    stage="responses", sheet=sheet,
                    message=(
                        f"Node '{node_id}' responses does not cover all enum "
                        f"values; missing: {missing}. (intentional silence is fine)"
                    ),
                ))


def _validate_target_resolves(
    target: str,
    *,
    node_id: str,
    sheet: str,
    row: int,
    result: ValidationResult,
    valid_node_ids: set[str],
) -> None:
    t = (target or "").strip()
    if not t or t.upper() == "EXIT":
        return
    if t not in valid_node_ids:
        result.errors.append(ValidationError(
            stage="responses", sheet=sheet, row=row,
            message=(
                f"Node '{node_id}' target '{t}' does not exist in the workbook"
            ),
            identifier=node_id,
        ))


# ── Stage 4: Question graph integrity ──────────────────────────────────────


def _validate_question_graphs(parsed: ParsedModel, result: ValidationResult) -> None:
    facts_by_assessment: dict[str, list[tuple[int, dict[str, Any]]]] = defaultdict(list)

    for i, fact in enumerate(parsed.facts):
        aid = fact.get("assessmentId")
        if not aid:
            result.errors.append(ValidationError(
                stage="dag", sheet=fact.get("_sheet", "Facts"), row=i + 2,
                message="Missing assessmentId",
            ))
            continue
        facts_by_assessment[str(aid).strip()].append((i, fact))

    valid_data_types = {"enumeration", "conversation", "statement", "integer"}

    for assessment_id, fact_rows in facts_by_assessment.items():
        node_ids: set[str] = set()
        node_id_to_row: dict[str, int] = {}
        adjacency: dict[str, list[str]] = defaultdict(list)

        for row_idx, fact in fact_rows:
            sheet = fact.get("_sheet", "Facts")
            node_id = fact.get("nodeId")
            if not node_id:
                result.errors.append(ValidationError(
                    stage="dag", sheet=sheet, row=row_idx + 2,
                    message=f"Missing nodeId in assessment '{assessment_id}'",
                    identifier=assessment_id,
                ))
                continue
            node_id = str(node_id).strip()

            if node_id in node_ids:
                result.errors.append(ValidationError(
                    stage="dag", sheet=sheet, row=row_idx + 2,
                    message=(
                        f"Duplicate nodeId '{node_id}' in assessment "
                        f"'{assessment_id}'"
                    ),
                    identifier=node_id,
                ))
            node_ids.add(node_id)
            node_id_to_row[node_id] = row_idx + 2

            fact_id = fact.get("factId")
            dt_lower = str(fact.get("dataType", "")).strip().lower()
            if not fact_id and dt_lower != "statement":
                result.errors.append(ValidationError(
                    stage="dag", sheet=sheet, row=row_idx + 2,
                    message=f"Missing factId for node '{node_id}'",
                    identifier=node_id,
                ))

            if not fact.get("nodeText"):
                result.errors.append(ValidationError(
                    stage="dag", sheet=sheet, row=row_idx + 2,
                    message=f"Missing nodeText for node '{node_id}'",
                    identifier=node_id,
                ))

            dt = fact.get("dataType")
            if dt:
                dt_str = str(dt).strip().lower()
                if dt_str not in valid_data_types:
                    result.errors.append(ValidationError(
                        stage="dag", sheet=sheet, row=row_idx + 2,
                        message=(
                            f"Invalid dataType '{dt}' for node '{node_id}' "
                            f"(expected: {valid_data_types})"
                        ),
                        identifier=node_id,
                    ))
                if dt_str == "enumeration":
                    enum_type = fact.get("enumerationType")
                    if (
                        enum_type
                        and str(enum_type).strip()
                        not in parsed.enumeration_type_set
                    ):
                        result.errors.append(ValidationError(
                            stage="dag", sheet=sheet, row=row_idx + 2,
                            message=(
                                f"Node '{node_id}' references unknown "
                                f"enumerationType '{enum_type}'"
                            ),
                            identifier=node_id,
                        ))
            else:
                result.errors.append(ValidationError(
                    stage="dag", sheet=sheet, row=row_idx + 2,
                    message=f"Missing dataType for node '{node_id}'",
                    identifier=node_id,
                ))

            responses = fact.get("responses") or {}
            for body in responses.values():
                dest = (body.get("target") or "").strip()
                if dest and dest.upper() != "EXIT":
                    if dest not in adjacency[node_id]:
                        adjacency[node_id].append(dest)

        for nid, targets in adjacency.items():
            for target in targets:
                if target not in node_ids:
                    result.errors.append(ValidationError(
                        stage="dag", sheet="Facts",
                        row=node_id_to_row.get(nid),
                        message=(
                            f"Node '{nid}' targets '{target}' which does not "
                            f"exist in assessment '{assessment_id}'"
                        ),
                        identifier=nid,
                    ))

        _detect_cycles(assessment_id, adjacency, node_ids, result)


def _detect_cycles(
    assessment_id: str,
    adjacency: dict[str, list[str]],
    node_ids: set[str],
    result: ValidationResult,
) -> None:
    WHITE, GRAY, BLACK = 0, 1, 2
    color: dict[str, int] = {nid: WHITE for nid in node_ids}
    path: list[str] = []

    def dfs(node: str) -> None:
        color[node] = GRAY
        path.append(node)
        for neighbor in adjacency.get(node, []):
            if neighbor not in color:
                continue
            if color[neighbor] == GRAY:
                cycle_start = path.index(neighbor)
                cycle_chain = " → ".join(path[cycle_start:] + [neighbor])
                result.errors.append(ValidationError(
                    stage="dag", sheet="Facts", row=None,
                    message=(
                        f"Cycle detected in assessment '{assessment_id}': "
                        f"{cycle_chain}"
                    ),
                    identifier=assessment_id,
                ))
                return
            if color[neighbor] == WHITE:
                dfs(neighbor)
        path.pop()
        color[node] = BLACK

    for nid in node_ids:
        if color[nid] == WHITE:
            dfs(nid)


# ── Stage 5: Algorithms ────────────────────────────────────────────────────


def _validate_algorithms(parsed: ParsedModel, result: ValidationResult) -> None:
    for i, algo_row in enumerate(parsed.algorithms):
        algo_id = algo_row.get("algorithmId")
        if not algo_id:
            continue
        algo_id = str(algo_id).strip()

        event = algo_row.get("event")
        if not event:
            result.errors.append(ValidationError(
                stage="algorithm", sheet="Algorithms", row=i + 2,
                message=f"Missing event for algorithm '{algo_id}'",
                identifier=algo_id,
            ))
            continue
        event_str = str(event).strip().upper()

        dsl = algo_row.get("algorithm")
        if not dsl:
            result.errors.append(ValidationError(
                stage="algorithm", sheet="Algorithms", row=i + 2,
                message=f"Missing algorithm expression for '{algo_id}'",
                identifier=algo_id,
            ))
            continue
        dsl = str(dsl).strip()

        try:
            ast = convert_dsl_to_ast(dsl)
        except DSLParseError as e:
            result.errors.append(ValidationError(
                stage="algorithm", sheet="Algorithms", row=i + 2,
                message=f"DSL parse error for '{algo_id}': {e}",
                identifier=algo_id,
                raw_value=dsl,
            ))
            continue

        result.algorithm_asts[algo_id] = ast

        fact_ids, group_ids = extract_references(ast)

        for fid in fact_ids:
            if fid not in parsed.fact_id_set:
                result.errors.append(ValidationError(
                    stage="algorithm", sheet="Algorithms", row=i + 2,
                    message=f"Algorithm '{algo_id}' references unknown fact_id '{fid}'",
                    identifier=algo_id,
                    raw_value=dsl,
                ))

        for gid in group_ids:
            if gid not in parsed.fact_group_set:
                result.errors.append(ValidationError(
                    stage="algorithm", sheet="Algorithms", row=i + 2,
                    message=f"Algorithm '{algo_id}' references unknown group_id '{gid}'",
                    identifier=algo_id,
                    raw_value=dsl,
                ))

        if event_str == "ASSESSMENT":
            target_code = algo_row.get("assessmentCode")
            if target_code and str(target_code).strip() not in parsed.assessment_code_set:
                result.errors.append(ValidationError(
                    stage="algorithm", sheet="Algorithms", row=i + 2,
                    message=(
                        f"Algorithm '{algo_id}' (ASSESSMENT event) references "
                        f"unknown assessmentCode '{target_code}'"
                    ),
                    identifier=algo_id,
                ))
        elif event_str == "FINDING":
            target_code = algo_row.get("findingCode")
            if target_code and str(target_code).strip() not in parsed.finding_code_set:
                result.errors.append(ValidationError(
                    stage="algorithm", sheet="Algorithms", row=i + 2,
                    message=(
                        f"Algorithm '{algo_id}' (FINDING event) references "
                        f"unknown findingCode '{target_code}'"
                    ),
                    identifier=algo_id,
                ))

        # Smoke test: every-fact-true-saturated and every-fact-zero must
        # both produce booleans (catches obvious AST construction bugs).
        scores_high = {fid: 999 for fid in fact_ids}
        scores_zero = {fid: 0 for fid in fact_ids}
        # Synthesise group memberships so sum_group / count_group can run.
        groups_high: dict[str, set[str]] = {gid: set(fact_ids) for gid in group_ids}
        groups_zero: dict[str, set[str]] = {gid: set(fact_ids) for gid in group_ids}
        try:
            r1 = evaluate(ast, scores_high, groups_high)
            r2 = evaluate(ast, scores_zero, groups_zero)
            if not isinstance(r1, bool) or not isinstance(r2, bool):
                result.errors.append(ValidationError(
                    stage="algorithm", sheet="Algorithms", row=i + 2,
                    message=f"Algorithm '{algo_id}' smoke test did not return boolean",
                    identifier=algo_id,
                    raw_value=dsl,
                ))
        except EvaluationError as e:
            result.errors.append(ValidationError(
                stage="algorithm", sheet="Algorithms", row=i + 2,
                message=f"Algorithm '{algo_id}' smoke test failed: {e}",
                identifier=algo_id,
                raw_value=dsl,
            ))


# ── Stage 6: Findings + relationships ──────────────────────────────────────


def _validate_findings(parsed: ParsedModel, result: ValidationResult) -> None:
    seen_codes: set[str] = set()
    for i, finding in enumerate(parsed.findings):
        code = finding.get("findingCode")
        if not code:
            result.errors.append(ValidationError(
                stage="finding", sheet="Findings", row=i + 2,
                message="Missing findingCode",
            ))
            continue
        code = str(code).strip()

        if not finding.get("name"):
            result.errors.append(ValidationError(
                stage="finding", sheet="Findings", row=i + 2,
                message=f"Missing name for finding '{code}'",
                identifier=code,
            ))

        if code in seen_codes:
            result.errors.append(ValidationError(
                stage="finding", sheet="Findings", row=i + 2,
                message=f"Duplicate findingCode: '{code}'",
                identifier=code,
            ))
        seen_codes.add(code)

    for i, rel in enumerate(parsed.finding_relationships):
        src = rel.get("sourceFindingCode")
        tgt = rel.get("targetFindingCode")
        if src and str(src).strip() not in seen_codes:
            result.errors.append(ValidationError(
                stage="finding", sheet="Findings Relationships", row=i + 2,
                message=f"sourceFindingCode '{src}' not found in Findings",
                identifier=str(src),
            ))
        if tgt and str(tgt).strip() not in seen_codes:
            result.errors.append(ValidationError(
                stage="finding", sheet="Findings Relationships", row=i + 2,
                message=f"targetFindingCode '{tgt}' not found in Findings",
                identifier=str(tgt),
            ))


# ── Stage S1: Signals dictionary ───────────────────────────────────────────


def _validate_signals_dictionary(parsed: ParsedModel, result: ValidationResult) -> None:
    if not parsed.signals:
        return

    domain_values: set[str] = set()
    for enum_row in parsed.enumerations:
        if str(enum_row.get("enumerationType", "")).strip() == SIGNAL_DOMAIN_ENUM:
            v = enum_row.get("value")
            if v:
                domain_values.add(str(v).strip())

    seen_codes: set[str] = set()
    seen_replaces: set[str] = set()
    active_codes: set[str] = set()

    for i, sig in enumerate(parsed.signals):
        row = i + 2
        code_raw = sig.get("signalCode")
        if not code_raw:
            result.errors.append(ValidationError(
                stage="signals", sheet="Signals", row=row,
                message="Missing signalCode",
            ))
            continue
        code = str(code_raw).strip()

        if not SIGNAL_CODE_RE.match(code):
            result.errors.append(ValidationError(
                stage="signals", sheet="Signals", row=row,
                message=(
                    f"Invalid signalCode '{code}' "
                    f"(must match {SIGNAL_CODE_RE.pattern})"
                ),
                identifier=code,
            ))

        if code in seen_codes:
            result.errors.append(ValidationError(
                stage="signals", sheet="Signals", row=row,
                message=f"Duplicate signalCode: '{code}'",
                identifier=code,
            ))
        seen_codes.add(code)
        active_codes.add(code)

        label = sig.get("label")
        if not label or not str(label).strip():
            result.errors.append(ValidationError(
                stage="signals", sheet="Signals", row=row,
                message=f"Missing label for signal '{code}'",
                identifier=code,
            ))

        domain = sig.get("domain")
        if not domain or not str(domain).strip():
            result.errors.append(ValidationError(
                stage="signals", sheet="Signals", row=row,
                message=f"Missing domain for signal '{code}'",
                identifier=code,
            ))
        elif domain_values and str(domain).strip() not in domain_values:
            result.errors.append(ValidationError(
                stage="signals", sheet="Signals", row=row,
                message=(
                    f"Signal '{code}' references unknown domain '{domain}' "
                    f"(must appear in Enumerations with "
                    f"enumerationType='{SIGNAL_DOMAIN_ENUM}')"
                ),
                identifier=code,
            ))

        replaces_raw = sig.get("replaces")
        if replaces_raw:
            for tok in str(replaces_raw).split(","):
                t = tok.strip()
                if not t:
                    continue
                seen_replaces.add(t)

    if not domain_values and parsed.signals:
        result.warnings.append(ValidationWarning(
            stage="signals", sheet="Enumerations",
            message=(
                f"Signals sheet has rows but Enumerations contains no "
                f"'{SIGNAL_DOMAIN_ENUM}' rows; signal domains will not be validated."
            ),
        ))

    for code in seen_replaces & active_codes:
        result.errors.append(ValidationError(
            stage="signals", sheet="Signals", row=None,
            message=f"Signal '{code}' is in both 'replaces' and active signalCode columns",
            identifier=code,
        ))


# ── Stage S2: Question -> signal references ────────────────────────────────


def _validate_question_signal_refs(parsed: ParsedModel, result: ValidationResult) -> None:
    sig_set = parsed.signal_code_set

    for i, fact in enumerate(parsed.facts):
        sheet = fact.get("_sheet", "Facts")
        node_id = str(fact.get("nodeId") or "").strip() or "(unknown)"
        codes = _all_signals_in_responses(fact.get("responses") or {})
        if not codes:
            continue

        if not parsed.signals:
            result.errors.append(ValidationError(
                stage="signals", sheet=sheet, row=i + 2,
                message=(
                    f"Node '{node_id}' references signal codes {sorted(set(codes))} "
                    "but the workbook has no Signals sheet"
                ),
                identifier=node_id,
            ))
            continue

        for code in set(codes):
            if code not in sig_set:
                result.errors.append(ValidationError(
                    stage="signals", sheet=sheet, row=i + 2,
                    message=f"Node '{node_id}' references unknown signal code '{code}'",
                    identifier=node_id,
                ))

        dt = str(fact.get("dataType", "")).strip().lower()
        if dt == "conversation":
            result.warnings.append(ValidationWarning(
                stage="signals", sheet=sheet,
                message=(
                    f"Node '{node_id}' is dataType='conversation' but maps to "
                    f"signals {sorted(set(codes))}; deterministic derivation "
                    f"requires enumeration/integer."
                ),
            ))


# ── Stage S3: Coverage advisories ──────────────────────────────────────────


def _validate_signal_coverage(parsed: ParsedModel, result: ValidationResult) -> None:
    if not parsed.signals:
        return

    referenced: set[str] = set()
    for fact in parsed.facts:
        for code in _all_signals_in_responses(fact.get("responses") or {}):
            referenced.add(code)

    unused = parsed.signal_code_set - referenced
    if unused:
        sample = ", ".join(sorted(unused)[:8])
        more = "" if len(unused) <= 8 else f" (and {len(unused) - 8} more)"
        result.warnings.append(ValidationWarning(
            stage="signals", sheet="Signals",
            message=(
                f"{len(unused)} signal(s) defined but never referenced by any "
                f"question: {sample}{more}"
            ),
        ))
