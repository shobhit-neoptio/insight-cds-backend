"""Alembic environment — handles shared + tenant schema migrations."""

from __future__ import annotations

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.ext.asyncio import create_async_engine

from neoptio.config import settings
from neoptio.infrastructure.persistence.base_model import SharedBase, TenantBase

# Import all models so metadata is populated
from neoptio.modules.identity.infrastructure import models as _identity_models  # noqa: F401
from neoptio.modules.identity.infrastructure import tenant_models as _identity_tenant_models  # noqa: F401
from neoptio.modules.clinical.infrastructure import models as _clinical_models  # noqa: F401
from neoptio.modules.governance.infrastructure import models as _governance_models  # noqa: F401
from neoptio.modules.assessment.infrastructure import models as _assessment_models  # noqa: F401
from neoptio.modules.reporting.infrastructure import models as _reporting_models  # noqa: F401

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata_shared = SharedBase.metadata
target_metadata_tenant = TenantBase.metadata


def run_migrations_offline() -> None:
    url = settings.database_url
    context.configure(
        url=url,
        target_metadata=target_metadata_shared,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection) -> None:  # type: ignore[no-untyped-def]
    context.configure(connection=connection, target_metadata=target_metadata_shared)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    connectable = create_async_engine(settings.database_url, poolclass=pool.NullPool)
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
