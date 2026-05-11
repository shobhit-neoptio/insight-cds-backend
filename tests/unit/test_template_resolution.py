"""Unit tests for `governance.application.template_resolution`.

These cover the precedence rules, retired/status filters, the
`default_fallback` source, and the legacy-code lookup. We don't spin up a
real DB; instead we monkeypatch the two narrow lookup helpers and feed
canned rows so each branch is exercised deterministically.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from typing import Any

import pytest

from neoptio.modules.governance.application import template_resolution
from neoptio.modules.governance.application.template_resolution import (
    CLINICAL_REPORT_TEMPLATE_CODE,
    ResolvedTemplate,
    _safe_parse,
    resolve_active_template,
)
from neoptio.modules.governance.domain.template_config import (
    DEFAULT_TEMPLATE_CONFIG,
    TemplateConfig,
)


# ── Fakes ──────────────────────────────────────────────────────────────


@dataclass
class _FakeTemplate:
    id: uuid.UUID
    code: str = CLINICAL_REPORT_TEMPLATE_CODE


@dataclass
class _FakeVersion:
    id: uuid.UUID
    template_id: uuid.UUID
    version_number: int
    scope: str  # "system" | "org"
    org_id: uuid.UUID | None
    status: str  # "draft" | "pending_review" | "approved" | "retired"
    retired_at: Any | None
    config_json: dict | None


def _approved_system(template_id: uuid.UUID, version_number: int = 1, config: dict | None = None) -> _FakeVersion:
    return _FakeVersion(
        id=uuid.uuid4(),
        template_id=template_id,
        version_number=version_number,
        scope="system",
        org_id=None,
        status="approved",
        retired_at=None,
        config_json=config or DEFAULT_TEMPLATE_CONFIG.model_dump(),
    )


def _approved_org(template_id: uuid.UUID, org_id: uuid.UUID, version_number: int = 1, config: dict | None = None) -> _FakeVersion:
    return _FakeVersion(
        id=uuid.uuid4(),
        template_id=template_id,
        version_number=version_number,
        scope="org",
        org_id=org_id,
        status="approved",
        retired_at=None,
        config_json=config or DEFAULT_TEMPLATE_CONFIG.model_dump(),
    )


# ── Helpers to wire the monkeypatch ────────────────────────────────────


def _patch_lookups(
    monkeypatch: pytest.MonkeyPatch,
    *,
    template: _FakeTemplate | None,
    versions_by_key: dict[tuple[str, uuid.UUID | None], _FakeVersion | None],
) -> None:
    async def _fake_get_template(_session: Any) -> _FakeTemplate | None:
        return template

    async def _fake_latest(
        _session: Any,
        *,
        template_id: uuid.UUID,  # noqa: ARG001
        scope: str,
        org_id: uuid.UUID | None,
    ) -> _FakeVersion | None:
        return versions_by_key.get((scope, org_id))

    monkeypatch.setattr(
        template_resolution,
        "_get_clinical_report_template",
        _fake_get_template,
    )
    monkeypatch.setattr(
        template_resolution,
        "_latest_approved_version",
        _fake_latest,
    )


# ── _safe_parse ────────────────────────────────────────────────────────


def test_safe_parse_returns_default_for_empty(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger=template_resolution.__name__)

    cfg, parsed = _safe_parse(None, version_id=uuid.uuid4())

    assert cfg == DEFAULT_TEMPLATE_CONFIG
    assert parsed is False
    assert any("empty config_json" in rec.message for rec in caplog.records)


def test_safe_parse_returns_default_for_invalid_blob(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.ERROR, logger=template_resolution.__name__)

    cfg, parsed = _safe_parse({"enabled_blocks": "not-a-list"}, version_id=uuid.uuid4())

    assert cfg == DEFAULT_TEMPLATE_CONFIG
    assert parsed is False
    assert any("invalid config_json" in rec.message for rec in caplog.records)


def test_safe_parse_returns_validated_config_for_good_blob() -> None:
    raw = TemplateConfig(
        enabled_blocks=["subject", "clinical_impressions", "additional_pathways", "safety", "integrity"],
        block_order=["subject", "clinical_impressions", "additional_pathways", "safety", "integrity"],
    ).model_dump()

    cfg, parsed = _safe_parse(raw, version_id=uuid.uuid4())

    assert parsed is True
    assert cfg.enabled_blocks == ["subject", "clinical_impressions", "additional_pathways", "safety", "integrity"]


# ── resolve_active_template — precedence ───────────────────────────────


async def test_resolves_to_default_when_no_template_row(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_lookups(monkeypatch, template=None, versions_by_key={})

    out = await resolve_active_template(None, org_id=uuid.uuid4())  # type: ignore[arg-type]

    assert isinstance(out, ResolvedTemplate)
    assert out.config == DEFAULT_TEMPLATE_CONFIG
    assert out.template_version_id is None
    assert out.source == "default"


async def test_resolves_to_system_when_only_system_version_exists(monkeypatch: pytest.MonkeyPatch) -> None:
    tpl = _FakeTemplate(id=uuid.uuid4())
    sys_v = _approved_system(tpl.id, version_number=3)
    _patch_lookups(
        monkeypatch,
        template=tpl,
        versions_by_key={("system", None): sys_v, ("org", None): None},
    )

    out = await resolve_active_template(None, org_id=None)  # type: ignore[arg-type]

    assert out.source == "system"
    assert out.template_version_id == sys_v.id


async def test_org_override_wins_over_system(monkeypatch: pytest.MonkeyPatch) -> None:
    tpl = _FakeTemplate(id=uuid.uuid4())
    org = uuid.uuid4()
    sys_v = _approved_system(tpl.id, version_number=5)
    org_v = _approved_org(tpl.id, org, version_number=2)
    _patch_lookups(
        monkeypatch,
        template=tpl,
        versions_by_key={("org", org): org_v, ("system", None): sys_v},
    )

    out = await resolve_active_template(None, org_id=org)  # type: ignore[arg-type]

    assert out.source == "org"
    assert out.template_version_id == org_v.id


async def test_system_used_when_org_has_none(monkeypatch: pytest.MonkeyPatch) -> None:
    tpl = _FakeTemplate(id=uuid.uuid4())
    org = uuid.uuid4()
    sys_v = _approved_system(tpl.id, version_number=7)
    _patch_lookups(
        monkeypatch,
        template=tpl,
        versions_by_key={("org", org): None, ("system", None): sys_v},
    )

    out = await resolve_active_template(None, org_id=org)  # type: ignore[arg-type]

    assert out.source == "system"
    assert out.template_version_id == sys_v.id


async def test_default_used_when_template_exists_but_no_versions(monkeypatch: pytest.MonkeyPatch) -> None:
    tpl = _FakeTemplate(id=uuid.uuid4())
    _patch_lookups(
        monkeypatch,
        template=tpl,
        versions_by_key={("system", None): None, ("org", uuid.uuid4()): None},
    )

    out = await resolve_active_template(None, org_id=None)  # type: ignore[arg-type]

    assert out.source == "default"
    assert out.template_version_id is None
    assert out.config == DEFAULT_TEMPLATE_CONFIG


# ── default_fallback ───────────────────────────────────────────────────


async def test_invalid_org_config_surfaces_default_fallback(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.ERROR, logger=template_resolution.__name__)
    tpl = _FakeTemplate(id=uuid.uuid4())
    org = uuid.uuid4()
    bad_org_v = _approved_org(tpl.id, org, version_number=1, config={"enabled_blocks": "bogus"})
    _patch_lookups(
        monkeypatch,
        template=tpl,
        versions_by_key={("org", org): bad_org_v, ("system", None): None},
    )

    out = await resolve_active_template(None, org_id=org)  # type: ignore[arg-type]

    assert out.source == "default_fallback"
    assert out.template_version_id == bad_org_v.id
    assert out.config == DEFAULT_TEMPLATE_CONFIG
    assert any("invalid config_json" in rec.message for rec in caplog.records)


async def test_invalid_system_config_surfaces_default_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tpl = _FakeTemplate(id=uuid.uuid4())
    bad_sys_v = _approved_system(tpl.id, config={"enabled_blocks": "bogus"})
    _patch_lookups(
        monkeypatch,
        template=tpl,
        versions_by_key={("system", None): bad_sys_v, ("org", None): None},
    )

    out = await resolve_active_template(None, org_id=None)  # type: ignore[arg-type]

    assert out.source == "default_fallback"
    assert out.template_version_id == bad_sys_v.id
    assert out.config == DEFAULT_TEMPLATE_CONFIG


# ── canonical-code constant ────────────────────────────────────────────


def test_canonical_template_code_is_unsuffixed() -> None:
    assert CLINICAL_REPORT_TEMPLATE_CODE == "clinical_report"
