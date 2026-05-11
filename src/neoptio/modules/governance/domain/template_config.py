"""TemplateConfig v1 — the canonical presentation contract.

Stored on `shared.report_template_versions.config_json`. Consumed by every
renderer (Vue web, Jinja PDF). Governance approval workflow reviews a JSON
diff of this config; approvers never review arbitrary templating code.

The snapshot carries WHAT goes in the report.
The TemplateConfig carries HOW it is presented.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

TEMPLATE_CONFIG_SCHEMA_VERSION = "1"

# 21-section catalogue parity. Mirror of BlockId in
# `reporting.domain.snapshot`. Keep in lockstep: every snapshot block id
# must be a valid template block id so a clinician can include or order
# it via TemplateConfig.
BlockId = Literal[
    "disclaimer",
    "subject",
    "presenting_summary",
    "clinician_themes",
    "clinical_impressions",
    "additional_pathways",
    "signals",
    "safety",
    "coverage",
    "appendix_interview_log",
    "fact_dictionary",
    "integrity",
    "research_metrics",
    "reasoning_trace",
    "qa_checks",
    "clinical_coherence",
    "completeness_check",
    "spec_compliance",
    "exit_conditions",
    "model_improvements",
    "algorithm_queueing",
    "clinician_considerations",
    "about_report",
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TextOverrides(_Strict):
    disclaimer_html: str | None = None
    header_text: str | None = None
    footer_text: str | None = None


class Theme(_Strict):
    primary_color: str | None = "#0A3D62"
    accent_color: str | None = None
    logo_url: str | None = None
    font_family: str | None = "Inter"
    theme_mode: Literal["auto", "light", "dark"] = "auto"


class WebProfile(_Strict):
    interactive: bool = True
    collapse_appendix_by_default: bool = True


class PdfProfile(_Strict):
    page_size: Literal["Letter", "A4"] = "Letter"
    margin_mm: int = 18
    include_appendix: bool = True


class OutputProfiles(_Strict):
    web: WebProfile = Field(default_factory=WebProfile)
    pdf: PdfProfile = Field(default_factory=PdfProfile)


class TemplateConfig(_Strict):
    """What an org approves and renderers consume at read time."""

    schema_version: str = TEMPLATE_CONFIG_SCHEMA_VERSION
    enabled_blocks: list[BlockId] = Field(default_factory=list)
    block_order: list[BlockId] = Field(default_factory=list)
    block_config: dict[str, dict] = Field(default_factory=dict)
    text_overrides: TextOverrides = Field(default_factory=TextOverrides)
    theme: Theme = Field(default_factory=Theme)
    locale: str = "en-US"
    output_profiles: OutputProfiles = Field(default_factory=OutputProfiles)


DEFAULT_TEMPLATE_CONFIG = TemplateConfig(
    enabled_blocks=[
        "subject",
        "clinical_impressions",
        "additional_pathways",
        "signals",
        "safety",
        "coverage",
        "integrity",
        "appendix_interview_log",
    ],
    block_order=[
        "subject",
        "clinical_impressions",
        "additional_pathways",
        "signals",
        "safety",
        "coverage",
        "integrity",
        "appendix_interview_log",
    ],
    block_config={
        "clinical_impressions": {
            "show_icd10": True,
            "show_narrative_quotes": True,
            "collapse_met_criteria_by_default": False,
        },
        "safety": {"hide_below_severity": "low"},
        "appendix_interview_log": {
            "hide_empty_narrative_rows": False,
            "collapse_by_default": True,
        },
    },
    text_overrides=TextOverrides(
        disclaimer_html=(
            "<p><strong>Important:</strong> This report summarises evidence collected "
            "during an assessment. It is a clinical decision-support artefact and is "
            "not a diagnosis, treatment plan, or prescription.</p>"
        ),
        header_text="Neoptio — Clinical Assessment Report",
        footer_text="Confidential. For clinical use only.",
    ),
)


__all__ = [
    "TEMPLATE_CONFIG_SCHEMA_VERSION",
    "BlockId",
    "TextOverrides",
    "Theme",
    "WebProfile",
    "PdfProfile",
    "OutputProfiles",
    "TemplateConfig",
    "DEFAULT_TEMPLATE_CONFIG",
]
