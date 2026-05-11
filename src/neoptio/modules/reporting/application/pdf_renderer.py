"""PDF / HTML renderer — Layer 4 (presentation).

Pure function over (ReportSnapshot, TemplateConfig) → bytes/str. The HTML
synthesis step (`render_html`) is shared between two output channels:

  * `render` — wraps the HTML in WeasyPrint and returns PDF bytes. WeasyPrint
    is imported lazily so the module stays importable on systems where the
    native WeasyPrint dependencies (cairo/pango/gdk-pixbuf) are missing;
    the /pdf endpoint then returns 501 instead of crashing import.
  * `render_html` — returns the standalone HTML string. It has no native
    dependencies and is safe to call anywhere; the /html endpoint streams it
    back as a download so clinicians can save an exact snapshot of the
    report (same TemplateConfig, same block ordering, same content rules)
    without needing the WeasyPrint stack on the server.

Both channels mirror the Vue web renderer's block ordering + filtering rules
so the same TemplateConfig produces a consistent artefact across PDF, HTML
download, and the in-app viewer.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from jinja2 import Environment, PackageLoader, StrictUndefined, select_autoescape

from ..domain.snapshot import ALL_BLOCK_IDS

# ── Block catalogue (presentation only — schema lives in domain/snapshot.py) ──
#
# `_DEFAULT_ORDER` is sourced directly from the snapshot's `ALL_BLOCK_IDS`
# tuple so a new block id flows here automatically. Title strings are
# presentation-layer text and intentionally stay local to this module.

_BLOCK_TITLES: dict[str, str] = {
    "disclaimer": "Important Disclaimer",
    "subject": "Patient Profile",
    "presenting_summary": "Presenting Summary",
    "clinician_themes": "Themes Identified for Clinician Review",
    "clinical_impressions": "Clinical Impressions (Criteria Met)",
    "safety": "Safety Flags",
    "additional_pathways": "Criteria Reviewed (Not Meeting Threshold)",
    "coverage": "Assessment Modules Assigned",
    "appendix_interview_log": "Interview Transcripts",
    "fact_dictionary": "Fact Dictionary",
    "integrity": "Technical Metadata",
    "research_metrics": "Research Metrics",
    "reasoning_trace": "Algorithm Evaluation",
    "clinical_coherence": "Clinical Coherence",
    "completeness_check": "Completeness Check",
    "spec_compliance": "Specification Compliance",
    "model_improvements": "Model Improvements",
    "exit_conditions": "Exit Conditions",
    "algorithm_queueing": "Algorithm Queueing",
    "clinician_considerations": "Clinician Considerations",
    "about_report": "About This Report",
    "signals": "Signals",
    "qa_checks": "QA Checks (combined view)",
}

_DEFAULT_ORDER: tuple[str, ...] = ALL_BLOCK_IDS


def _fmt_dt(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        try:
            value = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return value
    if isinstance(value, dt.datetime):
        return value.strftime("%Y-%m-%d %H:%M %Z").strip()
    if isinstance(value, dt.date):
        return value.strftime("%Y-%m-%d")
    return str(value)


def _build_env() -> Environment:
    env = Environment(
        loader=PackageLoader("neoptio.modules.reporting", "templates"),
        autoescape=select_autoescape(enabled_extensions=("html", "htm", "xml", "j2")),
        trim_blocks=True,
        lstrip_blocks=True,
        undefined=StrictUndefined,
    )
    env.globals["fmt_dt"] = _fmt_dt
    return env


def _order_blocks(snapshot: dict[str, Any], template: dict[str, Any]) -> list[dict[str, Any]]:
    """Filter + order snapshot blocks using TemplateConfig semantics.

    Returns a list of dicts suitable for Jinja: {id, title, block, config}.
    The TemplateConfig's `block_order` governs position; blocks present in
    the snapshot but missing from `block_order` are appended in the default
    catalogue order. Blocks not in `enabled_blocks` are dropped.
    """
    enabled = set(template.get("enabled_blocks") or _DEFAULT_ORDER)
    order = list(template.get("block_order") or _DEFAULT_ORDER)
    block_config = template.get("block_config") or {}

    blocks_by_id: dict[str, dict[str, Any]] = {}
    for b in snapshot.get("blocks") or []:
        bid = b.get("id")
        if not bid:
            continue
        blocks_by_id[bid] = b

    seen: set[str] = set()
    ordered: list[dict[str, Any]] = []

    def _append(bid: str) -> None:
        if bid in seen or bid not in enabled or bid not in blocks_by_id:
            return
        seen.add(bid)
        ordered.append(
            {
                "id": bid,
                "title": _BLOCK_TITLES.get(bid, bid),
                "block": blocks_by_id[bid],
                "config": block_config.get(bid, {}) or {},
            }
        )

    for bid in order:
        _append(bid)
    for bid in _DEFAULT_ORDER:
        _append(bid)
    return ordered


def render_html(
    *,
    snapshot: dict[str, Any],
    template: dict[str, Any],
    integrity_hash: str,
    template_version_id: str | None = None,
) -> str:
    """Render the report's standalone HTML document.

    The output is a fully self-contained ``<!DOCTYPE html>`` string with all
    CSS inlined and no external assets — safe to save to disk and reopen in
    any browser, e-mail, or archive. PDF rendering composes this output with
    WeasyPrint; the /html endpoint serves it directly.
    """
    env = _build_env()
    ordered = _order_blocks(snapshot, template)

    theme = template.get("theme") or {}
    output_profiles = template.get("output_profiles") or {}
    pdf_profile = output_profiles.get("pdf") or {
        "page_size": "Letter",
        "margin_mm": 18,
        "include_appendix": True,
    }

    if not pdf_profile.get("include_appendix", True):
        ordered = [e for e in ordered if e["id"] != "appendix_interview_log"]

    return env.get_template("pdf/base.html.j2").render(
        snapshot=snapshot,
        template=template,
        theme=theme,
        pdf_profile=pdf_profile,
        ordered_blocks=ordered,
        integrity_hash=integrity_hash,
        template_version_id=template_version_id,
    )


def render(
    *,
    snapshot: dict[str, Any],
    template: dict[str, Any],
    integrity_hash: str,
    template_version_id: str | None = None,
) -> bytes:
    """Render a report to PDF bytes.

    Raises ``RuntimeError`` if the native WeasyPrint stack is unavailable;
    the API layer translates this into a 501 response.
    """
    try:
        from weasyprint import HTML  # type: ignore
    except Exception as e:  # pragma: no cover
        raise RuntimeError(f"WeasyPrint not available: {e}") from e

    html_body = render_html(
        snapshot=snapshot,
        template=template,
        integrity_hash=integrity_hash,
        template_version_id=template_version_id,
    )
    return HTML(string=html_body).write_pdf()


__all__ = ["render", "render_html"]
