"""
Configuration Manager — assembles the final application settings.

Inputs:
  - Environment variables (already populated by env_loader)
  - Default values defined here
  - Secret Manager (available for async retrieval at runtime)

The Settings object is the single source of configuration truth.
"""

from __future__ import annotations

from pydantic import Field, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=None,  # env_loader already populated os.environ
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    # --- Environment ---
    env_name: str = "dev"

    # --- Database ---
    db_driver: str = "postgresql+asyncpg"
    db_user: str = "neoptio"
    db_password: str = "neoptio"
    db_host: str = "localhost"
    db_port: int = 5432
    db_name: str = "neoptio_db"
    database_echo: bool = False

    @computed_field  # type: ignore[prop-decorator]
    @property
    def database_url(self) -> str:
        return f"{self.db_driver}://{self.db_user}:{self.db_password}@{self.db_host}:{self.db_port}/{self.db_name}"

    # --- Redis ---
    redis_url: str = "redis://localhost:6379/0"

    # --- Auth / JWT (secrets in production — retrieve via SecretManager) ---
    jwt_secret_key: str = "change-me-in-production"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 30
    jwt_refresh_token_expire_days: int = 7

    # --- PHI encryption key (hex-encoded 32 bytes) ---
    phi_encryption_key: str = ""

    # --- Email ---
    skip_email_verification: bool = True
    use_live_email: bool = False

    # --- Dev Service Mocks ---
    use_live_redis: bool = False

    # --- CORS ---
    cors_origins: list[str] = Field(
        default=["http://localhost:3000", "http://localhost:4000"]
    )

    # --- Azure Key Vault (used by SecretManager in non-dev environments) ---
    azure_vault_url: str | None = None

    @property
    def is_production(self) -> bool:
        return self.env_name in ("prod", "production")

    @property
    def is_development(self) -> bool:
        return self.env_name in ("dev", "development")
