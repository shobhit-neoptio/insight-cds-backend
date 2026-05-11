"""Safety block — items come only from nodes explicitly tagged ``safety:*``."""

from __future__ import annotations

from ...domain.snapshot import SafetyBlock, SafetyItem
from ._bundle import _SourceBundle
from ._truthy import is_yes

_SEVERITIES: tuple[str, ...] = ("low", "medium", "high", "critical")


def _build_safety_block(b: _SourceBundle) -> SafetyBlock:
    by_code: dict[str, SafetyItem] = {}
    for resps in b.responses_by_session.values():
        for r in resps:
            if not r.fact_group or not r.fact_group.startswith("safety:"):
                continue
            if not is_yes(r.response_value, int(r.score or 0)):
                continue
            spec = r.fact_group.split(":", 1)[1]
            sev_part, _, code = spec.partition(".")
            severity = sev_part if sev_part in _SEVERITIES else "medium"
            key = code or spec
            existing = by_code.get(key)
            detail = {
                "response": r.response_value or "",
                "score": str(int(r.score or 0)),
            }
            if existing is None:
                by_code[key] = SafetyItem(
                    code=key,
                    label=key.replace("_", " "),
                    severity=severity,  # type: ignore[arg-type]
                    source="flagged_node",
                    node_ids=[r.node_id],
                    detail_struct=detail,
                )
            else:
                by_code[key] = SafetyItem(
                    code=existing.code,
                    label=existing.label,
                    severity=existing.severity,
                    source=existing.source,
                    node_ids=existing.node_ids + [r.node_id],
                    detail_struct=existing.detail_struct,
                )
    order = {sev: i for i, sev in enumerate(_SEVERITIES)}
    return SafetyBlock(
        items=sorted(by_code.values(), key=lambda s: (order.get(s.severity, 9), s.code))
    )


__all__ = ["_build_safety_block"]
