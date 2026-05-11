"""Unit tests for the reporting PDF renderer's Layer-4 ordering logic.

These tests avoid the native WeasyPrint stack; they validate only the pure
template-binding behaviour (enable/disable, block_order precedence, default
fallback, safety `hide_below_severity` + appendix inclusion rules).
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from neoptio.modules.governance.domain.template_config import (
    DEFAULT_TEMPLATE_CONFIG,
    TemplateConfig,
)
from neoptio.modules.reporting.application import pdf_renderer


def _minimal_snapshot() -> dict:
    now = datetime.now(timezone.utc).isoformat()
    return {
        "report_schema_version": "1",
        "blocks": [
            {"id": "subject", "kind": "subject", "spec_driven": True, "data": {
                "patient_id": "pt-1", "initials": "AB",
                "demographics": {"date_of_birth": None, "age_years": 30, "sex": "F",
                                 "gender_identity": None, "language_preference": "en"},
                "episode": None,
                "task": {"id": "tk-1", "code": "PHQ", "title": "Intake"},
                "issued_at": now,
            }},
            {"id": "clinical_impressions", "kind": "criteria_met", "spec_driven": True, "items": []},
            {"id": "additional_pathways", "kind": "criteria_evaluated", "spec_driven": True, "items": []},
            {"id": "safety", "kind": "safety_panel", "spec_driven": True, "items": []},
            {"id": "coverage", "kind": "module_coverage", "spec_driven": True, "items": []},
            {"id": "integrity", "kind": "metadata", "spec_driven": True, "data": {
                "integrity_hash": "a" * 64, "model_version_id": "v1",
                "ontology_version": "1.0", "run_fingerprint": "fp-1",
                "schema_version": "1", "snapshot_generated_at": now,
                "template_version_id": None,
            }},
            {"id": "appendix_interview_log", "kind": "appendix", "spec_driven": True, "groups": []},
        ],
        "engagement": {"narrative_responses_with_text": 0, "narrative_prompts_total": 0},
    }


def test_order_blocks_respects_template_order():
    snap = _minimal_snapshot()
    cfg = DEFAULT_TEMPLATE_CONFIG.model_copy(
        update={
            "enabled_blocks": ["integrity", "subject", "safety"],
            "block_order": ["integrity", "safety", "subject"],
        }
    )
    ordered = pdf_renderer._order_blocks(snap, cfg.model_dump(mode="json"))
    assert [e["id"] for e in ordered] == ["integrity", "safety", "subject"]


def test_order_blocks_drops_disabled_blocks():
    snap = _minimal_snapshot()
    cfg = DEFAULT_TEMPLATE_CONFIG.model_copy(
        update={
            "enabled_blocks": ["subject", "integrity"],
            "block_order": ["subject", "integrity"],
        }
    )
    ordered = pdf_renderer._order_blocks(snap, cfg.model_dump(mode="json"))
    ids = {e["id"] for e in ordered}
    assert "clinical_impressions" not in ids
    assert "appendix_interview_log" not in ids
    assert ids == {"subject", "integrity"}


def test_order_blocks_falls_back_to_catalogue_when_order_missing():
    snap = _minimal_snapshot()
    cfg_raw = DEFAULT_TEMPLATE_CONFIG.model_dump(mode="json")
    cfg_raw["block_order"] = []
    ordered = pdf_renderer._order_blocks(snap, cfg_raw)
    ids = [e["id"] for e in ordered]
    assert ids[0] == "subject"
    assert "integrity" in ids


def test_order_blocks_propagates_block_config():
    snap = _minimal_snapshot()
    cfg = DEFAULT_TEMPLATE_CONFIG.model_copy(
        update={
            "enabled_blocks": ["clinical_impressions", "safety"],
            "block_order": ["clinical_impressions", "safety"],
            "block_config": {
                "clinical_impressions": {"show_icd10": False, "show_narrative_quotes": False},
                "safety": {"hide_below_severity": "high"},
            },
        }
    )
    ordered = pdf_renderer._order_blocks(snap, cfg.model_dump(mode="json"))
    by_id = {e["id"]: e for e in ordered}
    assert by_id["clinical_impressions"]["config"]["show_icd10"] is False
    assert by_id["safety"]["config"]["hide_below_severity"] == "high"


def test_html_renders_without_weasyprint():
    """Confirms templates resolve against a minimal snapshot (Jinja path only)."""
    snap = _minimal_snapshot()
    cfg = DEFAULT_TEMPLATE_CONFIG.model_dump(mode="json")
    env = pdf_renderer._build_env()
    ordered = pdf_renderer._order_blocks(snap, cfg)
    html = env.get_template("pdf/base.html.j2").render(
        snapshot=snap,
        template=cfg,
        theme=cfg["theme"],
        pdf_profile=cfg["output_profiles"]["pdf"],
        ordered_blocks=ordered,
        integrity_hash="x" * 64,
        template_version_id=None,
    )
    assert "Clinical Assessment Report" in html or cfg["text_overrides"]["header_text"] in html
    assert "Patient Profile" in html
    assert "Technical Metadata" in html


def test_render_html_returns_self_contained_document():
    """render_html() must produce a fully self-contained HTML document — same
    content as the PDF channel — and must work with no native dependencies.
    """
    html = pdf_renderer.render_html(
        snapshot=_minimal_snapshot(),
        template=DEFAULT_TEMPLATE_CONFIG.model_dump(mode="json"),
        integrity_hash="x" * 64,
        template_version_id="tmpl-version-1",
    )
    assert isinstance(html, str)
    assert html.lstrip().startswith("<!DOCTYPE html>")
    # Self-contained: inline <style>, no external <link rel="stylesheet">
    # and no external <script>.
    assert "<style>" in html
    assert 'rel="stylesheet"' not in html
    assert "<script" not in html
    # Snapshot identity / governance bits flow through.
    assert ("x" * 64) in html
    assert "tmpl-version-1" in html
    # Block ordering uses the configured enabled blocks.
    assert "Patient Profile" in html


def test_render_html_respects_template_overrides_and_block_order():
    snap = _minimal_snapshot()
    cfg_raw = DEFAULT_TEMPLATE_CONFIG.model_copy(
        update={
            "enabled_blocks": ["integrity", "subject"],
            "block_order": ["integrity", "subject"],
        }
    ).model_dump(mode="json")
    cfg_raw.setdefault("text_overrides", {})
    cfg_raw["text_overrides"]["header_text"] = "Acme Health — Confidential Report"

    html = pdf_renderer.render_html(
        snapshot=snap,
        template=cfg_raw,
        integrity_hash="a" * 64,
        template_version_id=None,
    )
    integrity_pos = html.find("Technical Metadata")
    subject_pos = html.find("Patient Profile")
    assert integrity_pos != -1 and subject_pos != -1
    assert integrity_pos < subject_pos
    assert "Acme Health — Confidential Report" in html


def test_render_html_does_not_require_weasyprint(monkeypatch):
    """render_html() must work even when WeasyPrint is broken — the PDF
    channel can be down without taking down the HTML download."""
    import sys

    class _Raiser:
        def __getattr__(self, item):
            raise ImportError("native library missing")

    monkeypatch.setitem(sys.modules, "weasyprint", _Raiser())
    html = pdf_renderer.render_html(
        snapshot=_minimal_snapshot(),
        template=DEFAULT_TEMPLATE_CONFIG.model_dump(mode="json"),
        integrity_hash="x" * 64,
    )
    assert "<!DOCTYPE html>" in html


def test_render_without_weasyprint_raises_runtime_error(monkeypatch):
    """If WeasyPrint (or its native deps) cannot be imported, we raise
    RuntimeError so the API layer can translate into a 501 response."""
    import sys

    class _FakeFinder:
        def find_module(self, name, path=None):
            if name == "weasyprint":
                return self
            return None

        def load_module(self, name):
            raise ImportError("native library missing")

    # Simulate import failure by stashing a raising entry in sys.modules.
    class _Raiser:
        def __getattr__(self, item):
            raise ImportError("native library missing")

    monkeypatch.setitem(sys.modules, "weasyprint", _Raiser())
    with pytest.raises(RuntimeError):
        pdf_renderer.render(
            snapshot=_minimal_snapshot(),
            template=DEFAULT_TEMPLATE_CONFIG.model_dump(mode="json"),
            integrity_hash="x" * 64,
        )


def _rich_snapshot() -> dict:
    """Snapshot that exercises the criterion-block + sparkline + banner + relationships paths."""
    now = datetime.now(timezone.utc).isoformat()
    shared_criterion = {
        "label": "A1",
        "description": "Six or more inattention symptoms (Criterion A1)",
        "rule_type": "symptom_count",
        "threshold": 6,
        "symptom_count": 9,
        "met": True,
        "components": [
            {
                "node_id": "L3_ND_ADHD_I_Q001",
                "question_text": "Do you make careless mistakes?",
                "answer": "Yes",
                "score": 1,
                "narrative_present": False,
                "narrative": None,
                "symptom_label": "A1a",
                "dsm_text": "Careless mistakes/inattention to details",
                "is_core": False,
            },
            {
                "node_id": "L3_ND_ADHD_I_Q002",
                "question_text": "Do you have difficulty sustaining attention?",
                "answer": "Yes",
                "score": 1,
                "narrative_present": False,
                "narrative": None,
                "symptom_label": "A1b",
                "dsm_text": "Difficulty sustaining attention",
                "is_core": True,
            },
        ],
        "core_symptom_count": 1,
        "core_symptom_threshold": 1,
    }
    return {
        "report_schema_version": "1",
        "blocks": [
            {"id": "subject", "kind": "subject", "spec_driven": True, "data": {
                "patient_id": "pt-1", "initials": "AB",
                "demographics": {"date_of_birth": None, "age_years": 30, "sex": "F",
                                 "gender_identity": None, "language_preference": "en"},
                "episode": None, "task": {"id": "tk-1", "code": "PHQ", "title": "Intake"},
                "issued_at": now,
            }},
            {
                "id": "clinical_impressions",
                "kind": "criteria_met",
                "spec_driven": True,
                "items": [
                    {
                        "finding_code": "ND-ADHD-I",
                        "name": "Attention-Deficit/Hyperactivity Disorder, Inattentive",
                        "icd10": "F90.0",
                        "dsm5tr_disorder_name": "ADHD, Predominantly Inattentive",
                        "assessment_code": "MOD-ND-ADHD-I",
                        "criteria": [shared_criterion],
                        "relationships": [
                            {
                                "relationship_type_code": "DIFFERENTIAL",
                                "target_finding_code": "ND-ADHD-C",
                                "target_name": "ADHD, Combined",
                                "descriptor": "Combined presentation requires 6+ symptoms in BOTH domains.",
                            }
                        ],
                    }
                ],
            },
            {
                "id": "additional_pathways",
                "kind": "criteria_evaluated",
                "spec_driven": True,
                "items": [
                    {
                        "finding_code": "MDD",
                        "assessment_code": "MOD-MDD",
                        "name": "Major Depressive Disorder",
                        "icd10": "F32",
                        "verdict": "partial",
                        "criteria": [
                            {
                                **shared_criterion,
                                "label": "A",
                                "description": "Five or more depressive symptoms",
                                "threshold": 5,
                                "symptom_count": 3,
                                "met": False,
                            }
                        ],
                    }
                ],
            },
            {"id": "safety", "kind": "safety_panel", "spec_driven": True, "items": []},
            {"id": "coverage", "kind": "module_coverage", "spec_driven": True, "items": []},
            {"id": "integrity", "kind": "metadata", "spec_driven": True, "data": {
                "integrity_hash": "a" * 64, "model_version_id": "v1",
                "ontology_version": "1.0", "run_fingerprint": "fp-1",
                "schema_version": "1", "snapshot_generated_at": now,
                "template_version_id": None,
            }},
            {"id": "appendix_interview_log", "kind": "appendix", "spec_driven": True, "groups": []},
        ],
        "engagement": {"narrative_responses_with_text": 0, "narrative_prompts_total": 0},
    }


def test_clinical_impressions_renders_symptom_rows_and_relationships():
    """Jinja-path only: the clinical_impressions block must emit the per-symptom
    rows (SYMPTOM/DESCRIPTION/QUESTION/MET), the FINDING TRIGGERED banner, and
    the Related Clinical Considerations panel grouped by type."""
    snap = _rich_snapshot()
    cfg = DEFAULT_TEMPLATE_CONFIG.model_dump(mode="json")
    env = pdf_renderer._build_env()
    ordered = pdf_renderer._order_blocks(snap, cfg)
    html = env.get_template("pdf/base.html.j2").render(
        snapshot=snap,
        template=cfg,
        theme=cfg["theme"],
        pdf_profile=cfg["output_profiles"]["pdf"],
        ordered_blocks=ordered,
        integrity_hash="x" * 64,
        template_version_id=None,
    )

    # Per-symptom rows
    assert "A1a" in html
    assert "A1b" in html
    assert "Careless mistakes/inattention to details" in html
    assert "Difficulty sustaining attention" in html
    assert "L3_ND_ADHD_I_Q001" in html
    # Criterion sparkline + footer
    assert "sparkline" in html
    assert "need 6+" in html  # sparkline threshold marker
    assert "Need 6+" in html  # footer line "✓ Need 6+ (9 met)"
    # Finding-level banner
    assert "FINDING TRIGGERED" in html
    # Related Clinical Considerations panel
    assert "Differential diagnoses" in html
    assert "ADHD, Combined" in html
    assert "Combined presentation requires 6+ symptoms" in html
    # Hover tooltips — present and self-contained (no JS, CSS-only)
    assert 'class="tt-bubble"' in html  # finding tooltip + per-symptom tooltip
    assert "Triggered — all criteria met" in html
    # Symptom-row tooltip carries the question + symptom + DSM + answer/met
    assert "Do you make careless mistakes?" in html
    assert "<dt>Symptom</dt>" in html
    assert "<dt>DSM</dt>" in html
    assert "<dt>Answer</dt>" in html


def test_additional_pathways_renders_symptom_table_and_verdict_banner():
    """Additional pathways must inherit the same per-criterion depth plus a
    verdict-colored banner — and must NOT show a relationships panel."""
    snap = _rich_snapshot()
    cfg = DEFAULT_TEMPLATE_CONFIG.model_dump(mode="json")
    env = pdf_renderer._build_env()
    ordered = pdf_renderer._order_blocks(snap, cfg)
    html = env.get_template("pdf/base.html.j2").render(
        snapshot=snap,
        template=cfg,
        theme=cfg["theme"],
        pdf_profile=cfg["output_profiles"]["pdf"],
        ordered_blocks=ordered,
        integrity_hash="x" * 64,
        template_version_id=None,
    )

    # Per-symptom rows propagate into the pathway block too.
    assert "Major Depressive Disorder" in html
    assert "A1a" in html  # the shared component is rendered under the pathway's single criterion
    # Verdict banner for partial
    assert "finding-partial-banner" in html
    assert "PARTIAL — BELOW THRESHOLD" in html


def test_fmt_dt_handles_various_inputs():
    iso = "2025-01-01T12:00:00+00:00"
    assert "2025-01-01" in pdf_renderer._fmt_dt(iso)
    assert pdf_renderer._fmt_dt(None) == ""
    assert pdf_renderer._fmt_dt("not-a-date") == "not-a-date"


def test_default_template_config_covers_every_core_block():
    """Protects against accidental regressions in TemplateConfig defaults."""
    required = {"subject", "clinical_impressions", "additional_pathways",
                "safety", "integrity"}
    cfg = TemplateConfig.model_validate(DEFAULT_TEMPLATE_CONFIG.model_dump(mode="json"))
    assert required.issubset(set(cfg.enabled_blocks))
    assert required.issubset(set(cfg.block_order))
