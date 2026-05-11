"""
Neoptio configuration package.

Startup sequence:
  1. env_loader reads ENV_NAME and loads .env.{ENV_NAME}
  2. Settings is instantiated from the populated os.environ
  3. SecretManager is created for the active environment

Usage:
  from neoptio.config import settings
  from neoptio.config import secret_manager
"""

from __future__ import annotations

from neoptio.config.env_loader import load_environment

_env_name = load_environment()

from neoptio.config.settings import Settings  # noqa: E402

settings = Settings()

from neoptio.config.secret_manager import (  # noqa: E402
    SecretManager,
    create_secret_manager,
)

secret_manager: SecretManager = create_secret_manager(
    env_name=_env_name,
    vault_url=settings.azure_vault_url,
)

__all__ = [
    "settings",
    "secret_manager",
    "SecretManager",
    "Settings",
]
