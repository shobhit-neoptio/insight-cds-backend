"""Template resolution — pick the TemplateConfig that applies to a given org.

The reporting module asks this service: "for org X, which TemplateConfig
should I use to render?" The answer is computed live (real-time template
binding) so a newly approved org-scope override applies to existing reports
on the next read, with no re-issue required.

Selection order (highest wins):
  1. Latest approved, non-retired *org-scope* version for the org.
  2. Latest approved, non-retired *system-scope* version (the platform
     default).
  3. The in-code `DEFAULT_TEMPLATE_CONFIG` — so the platform can always
     render, even before governance has approved anything.

If a stored `config_json` cannot be parsed against the current
`TemplateConfig` schema (corrupt blob, schema drift, etc.), we never
silently substitute the default. We log a warning and surface
`source = "default_fallback"` so callers can flag the report as
"rendered with safety fallback".
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.template_config import DEFAULT_TEMPLATE_CONFIG, TemplateConfig
from ..infrastructure.models import (
    ReportTemplateModel,
    ReportTemplateVersionModel,
)

logger = logging.getLogger(__name__)

CLINICAL_REPORT_TEMPLATE_CODE = "clinical_report"

# Legacy code retained for one release while existing dev databases may still
# carry the v1-suffixed row. The migration in alembic renames any existing
# row to the canonical code; this fallback is a belt-and-braces measure.
_LEGACY_CLINICAL_REPORT_CODE = "clinical_report.v1"


@dataclass(frozen=True)
class ResolvedTemplate:
    """Outcome of `resolve_active_template`.

    `source` values:
        - "org"              — org-scope override is active.
        - "system"           — platform default (no org override).
        - "default"          — no template row in governance at all.
        - "default_fallback" — a template row existed but its config_json
          failed validation; we fell back to DEFAULT_TEMPLATE_CONFIG to keep
          the renderer working. Surface this in the UI so reviewers know.
    """

    config: TemplateConfig
    template_version_id: uuid.UUID | None
    source: str


async def resolve_active_template(
    session: AsyncSession, *, org_id: uuid.UUID | None
) -> ResolvedTemplate:
    """Return the TemplateConfig that should render any report for `org_id`."""

    tpl = await _get_clinical_report_template(session)
    if tpl is None:
        return ResolvedTemplate(
            config=DEFAULT_TEMPLATE_CONFIG,
            template_version_id=None,
            source="default",
        )

    if org_id is not None:
        org_ver = await _latest_approved_version(
            session,
            template_id=tpl.id,
            scope="org",
            org_id=org_id,
        )
        if org_ver is not None:
            cfg, parsed = _safe_parse(org_ver.config_json, version_id=org_ver.id)
            return ResolvedTemplate(
                config=cfg,
                template_version_id=org_ver.id,
                source="org" if parsed else "default_fallback",
            )

    sys_ver = await _latest_approved_version(
        session,
        template_id=tpl.id,
        scope="system",
        org_id=None,
    )
    if sys_ver is not None:
        cfg, parsed = _safe_parse(sys_ver.config_json, version_id=sys_ver.id)
        return ResolvedTemplate(
            config=cfg,
            template_version_id=sys_ver.id,
            source="system" if parsed else "default_fallback",
        )

    return ResolvedTemplate(
        config=DEFAULT_TEMPLATE_CONFIG, template_version_id=None, source="default"
    )


async def _get_clinical_report_template(
    session: AsyncSession,
) -> ReportTemplateModel | None:
    """Look up the canonical template row, falling back to the legacy code
    once for backwards-compatibility with un-migrated dev environments."""

    res = await session.execute(
        select(ReportTemplateModel).where(
            ReportTemplateModel.code == CLINICAL_REPORT_TEMPLATE_CODE
        )
    )
    tpl = res.scalar_one_or_none()
    if tpl is not None:
        return tpl

    res = await session.execute(
        select(ReportTemplateModel).where(
            ReportTemplateModel.code == _LEGACY_CLINICAL_REPORT_CODE
        )
    )
    legacy = res.scalar_one_or_none()
    if legacy is not None:
        logger.warning(
            "Resolved clinical-report template via legacy code %r — run the "
            "rename migration to clean this up.",
            _LEGACY_CLINICAL_REPORT_CODE,
        )
    return legacy


async def _latest_approved_version(
    session: AsyncSession,
    *,
    template_id: uuid.UUID,
    scope: str,
    org_id: uuid.UUID | None,
) -> ReportTemplateVersionModel | None:
    conds = [
        ReportTemplateVersionModel.template_id == template_id,
        ReportTemplateVersionModel.scope == scope,
        ReportTemplateVersionModel.status == "approved",
        ReportTemplateVersionModel.retired_at.is_(None),
    ]
    if scope == "org":
        conds.append(ReportTemplateVersionModel.org_id == org_id)
    else:
        conds.append(ReportTemplateVersionModel.org_id.is_(None))

    res = await session.execute(
        select(ReportTemplateVersionModel)
        .where(and_(*conds))
        .order_by(ReportTemplateVersionModel.version_number.desc())
        .limit(1)
    )
    return res.scalar_one_or_none()


def _safe_parse(
    raw: dict[str, object] | None, *, version_id: uuid.UUID
) -> tuple[TemplateConfig, bool]:
    """Parse raw config_json or fall back loudly.

    Returns `(config, parsed_ok)` so callers can distinguish a healthy
    custom template from a salvaged-by-default one.
    """
    if not raw:
        logger.warning(
            "Template version %s has empty config_json; using default fallback.",
            version_id,
        )
        return DEFAULT_TEMPLATE_CONFIG, False

    try:
        return TemplateConfig.model_validate(raw), True
    except Exception as exc:
        logger.error(
            "Template version %s has invalid config_json (%s); using default "
            "fallback. The reviewer should re-validate this template.",
            version_id,
            exc,
        )
        return DEFAULT_TEMPLATE_CONFIG, False


__all__ = [
    "CLINICAL_REPORT_TEMPLATE_CODE",
    "ResolvedTemplate",
    "resolve_active_template",
]
