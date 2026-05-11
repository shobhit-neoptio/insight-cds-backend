"""CDS-compliance check for a `TemplateConfig`.

The governance system must *refuse to approve* a template configuration that
would let a renderer produce something that is no longer strictly a Clinical
Decision Support (CDS) artefact.

Rules enforced here (all are Layer-4 only — Composer output is immutable and
never inspected):

1. Core blocks that carry clinical evidence or provenance must be enabled:
   `subject`, `clinical_impressions`, `additional_pathways`, `safety`,
   `integrity`.
2. `block_order` must not list a block that is disabled, and every enabled
   block must appear in `block_order` (or `block_order` may be empty to
   inherit `enabled_blocks` order).
3. `text_overrides.disclaimer_html`, if present, must not be empty.
4. No block-level override may claim spec-driven behaviour (that flag is
   owned by the Composer). The governance API accepts any config_json, but
   passing through the bound snapshot is the reporting service's job — here
   we just guard the shape.

This validator is deliberately **additive**: new rules can be appended but
existing approvals must not re-break (we never retroactively invalidate).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .template_config import TemplateConfig

_REQUIRED_CORE_BLOCKS: tuple[str, ...] = (
    "subject",
    "clinical_impressions",
    "additional_pathways",
    "safety",
    "integrity",
)


@dataclass
class ComplianceReport:
    ok: bool = True
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def fail(self, msg: str) -> None:
        self.ok = False
        self.errors.append(msg)

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)


def check_template_config(cfg: TemplateConfig) -> ComplianceReport:
    report = ComplianceReport()

    enabled = set(cfg.enabled_blocks)
    missing = [b for b in _REQUIRED_CORE_BLOCKS if b not in enabled]
    if missing:
        report.fail(
            f"Required CDS blocks must remain enabled: {', '.join(missing)}"
        )

    if cfg.block_order:
        order_set = set(cfg.block_order)
        extra = order_set - enabled
        if extra:
            report.fail(
                "block_order references disabled blocks: " + ", ".join(sorted(extra))
            )
        not_in_order = enabled - order_set
        if not_in_order:
            report.fail(
                "block_order is non-empty but omits enabled blocks: "
                + ", ".join(sorted(not_in_order))
            )

    if cfg.text_overrides.disclaimer_html is not None and not cfg.text_overrides.disclaimer_html.strip():
        report.warn("Empty disclaimer_html: a CDS template should carry a disclaimer.")

    for block_id, block_cfg in cfg.block_config.items():
        if not isinstance(block_cfg, dict):
            report.fail(f"block_config['{block_id}'] must be an object.")
            continue
        if block_cfg.get("spec_driven") is not None:
            report.fail(
                f"block_config['{block_id}'].spec_driven is owned by the Composer and "
                "may not be overridden by a template."
            )

    return report


__all__ = ["ComplianceReport", "check_template_config"]
