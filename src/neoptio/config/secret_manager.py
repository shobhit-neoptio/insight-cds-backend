"""
Secret Manager — secure retrieval of sensitive configuration values.

Retrieval strategy (per secret):
  1. Check local cache
  2. Check environment variables
  3. Retrieve from secret vault
  4. Return None if not found

Two implementations:
  - EnvironmentSecretManager: dev fallback, reads from os.environ
  - AzureKeyVaultSecretManager: production, reads from Azure Key Vault
"""

from __future__ import annotations

import logging
import os
from abc import ABC, abstractmethod

logger = logging.getLogger(__name__)


class SecretManager(ABC):
    """Abstract interface for secret retrieval."""

    @abstractmethod
    async def get_secret(self, name: str) -> str | None:
        """Retrieve a secret by name. Returns None if not found."""
        ...

    async def close(self) -> None:
        """Release resources. Override in implementations that need cleanup."""


class EnvironmentSecretManager(SecretManager):
    """
    Development fallback — reads secrets from environment variables.

    In local development, secrets are typically provided through .env files
    that have already been loaded into os.environ by the env_loader.
    """

    async def get_secret(self, name: str) -> str | None:
        return os.environ.get(name)


class AzureKeyVaultSecretManager(SecretManager):
    """
    Production secret manager backed by Azure Key Vault.

    - Authenticates via DefaultAzureCredential (managed identity, CLI, etc.)
    - Caches secrets in memory after first retrieval to avoid repeated vault calls
    - Converts Python-style names (UPPER_SNAKE) to vault-style names (lower-kebab)

    Requires optional dependencies: azure-identity, azure-keyvault-secrets
    """

    def __init__(self, vault_url: str) -> None:
        self._vault_url = vault_url
        self._cache: dict[str, str] = {}
        self._client = None

    async def _ensure_client(self):
        if self._client is not None:
            return

        try:
            from azure.identity.aio import DefaultAzureCredential
            from azure.keyvault.secrets.aio import SecretClient
        except ImportError as exc:
            raise RuntimeError(
                "Azure Key Vault dependencies not installed. "
                "Install with: pip install 'neoptio[azure]'"
            ) from exc

        credential = DefaultAzureCredential()
        self._client = SecretClient(vault_url=self._vault_url, credential=credential)

    @staticmethod
    def _to_vault_name(name: str) -> str:
        """Azure Key Vault uses lowercase-kebab-case names."""
        return name.lower().replace("_", "-")

    async def get_secret(self, name: str) -> str | None:
        # 1. Check cache
        if name in self._cache:
            return self._cache[name]

        # 2. Check environment variables (allows local overrides in any env)
        env_value = os.environ.get(name)
        if env_value is not None:
            self._cache[name] = env_value
            return env_value

        # 3. Retrieve from vault
        await self._ensure_client()
        vault_name = self._to_vault_name(name)

        try:
            secret = await self._client.get_secret(vault_name)
            if secret.value is not None:
                self._cache[name] = secret.value
                return secret.value
        except Exception:
            logger.warning("Failed to retrieve secret '%s' from vault", name)

        return None

    async def close(self) -> None:
        if self._client is not None:
            await self._client.close()
            self._client = None


def create_secret_manager(
    env_name: str,
    vault_url: str | None = None,
) -> SecretManager:
    """
    Factory — creates the appropriate SecretManager for the active environment.

    - dev / development / test → EnvironmentSecretManager
    - anything else with a vault_url   → AzureKeyVaultSecretManager
    - anything else without vault_url  → EnvironmentSecretManager (with warning)
    """
    if env_name in ("dev", "development", "test"):
        logger.info("Using EnvironmentSecretManager for '%s' environment", env_name)
        return EnvironmentSecretManager()

    if vault_url:
        logger.info("Using AzureKeyVaultSecretManager (vault: %s)", vault_url)
        return AzureKeyVaultSecretManager(vault_url)

    logger.warning(
        "No AZURE_VAULT_URL configured for '%s' environment — "
        "falling back to EnvironmentSecretManager",
        env_name,
    )
    return EnvironmentSecretManager()
