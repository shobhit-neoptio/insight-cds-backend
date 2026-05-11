"""Unit tests for governance CDS-compliance check on TemplateConfig."""

from __future__ import annotations

from neoptio.modules.governance.domain.cds_compliance import check_template_config
from neoptio.modules.governance.domain.template_config import (
    DEFAULT_TEMPLATE_CONFIG,
    TemplateConfig,
)


def _as_cfg(**overrides) -> TemplateConfig:
    base = DEFAULT_TEMPLATE_CONFIG.model_copy(update=overrides)
    return base


def test_default_template_is_compliant():
    report = check_template_config(DEFAULT_TEMPLATE_CONFIG)
    assert report.ok, report.errors


def test_missing_required_blocks_fail():
    cfg = _as_cfg(enabled_blocks=["subject", "coverage"])
    report = check_template_config(cfg)
    assert not report.ok
    assert any("clinical_impressions" in e for e in report.errors)
    assert any("integrity" in e for e in report.errors)


def test_block_order_references_disabled_block_fails():
    cfg = _as_cfg(
        enabled_blocks=["subject", "clinical_impressions", "additional_pathways",
                        "safety", "integrity"],
        block_order=["subject", "clinical_impressions", "additional_pathways",
                     "safety", "integrity", "coverage"],
    )
    report = check_template_config(cfg)
    assert not report.ok
    assert any("block_order references disabled blocks" in e for e in report.errors)


def test_block_order_missing_enabled_block_fails():
    cfg = _as_cfg(
        enabled_blocks=["subject", "clinical_impressions", "additional_pathways",
                        "safety", "integrity", "coverage"],
        block_order=["subject", "clinical_impressions", "additional_pathways",
                     "safety", "integrity"],
    )
    report = check_template_config(cfg)
    assert not report.ok
    assert any("omits enabled blocks" in e for e in report.errors)


def test_empty_disclaimer_is_warning_not_failure():
    cfg = DEFAULT_TEMPLATE_CONFIG.model_copy(
        update={"text_overrides": DEFAULT_TEMPLATE_CONFIG.text_overrides.model_copy(
            update={"disclaimer_html": "   "})}
    )
    report = check_template_config(cfg)
    assert report.ok
    assert report.warnings


def test_block_config_may_not_override_spec_driven():
    cfg = DEFAULT_TEMPLATE_CONFIG.model_copy(
        update={
            "block_config": {
                **DEFAULT_TEMPLATE_CONFIG.block_config,
                "clinical_impressions": {"spec_driven": False},
            }
        }
    )
    report = check_template_config(cfg)
    assert not report.ok
    assert any("spec_driven" in e for e in report.errors)
