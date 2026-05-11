"""
Two-file environment loading strategy.

Loading flow:
  1. Check if ENV_NAME exists in OS environment variables
  2. If not found, load base .env to read ENV_NAME
  3. Validate ENV_NAME exists
  4. Load .env.{ENV_NAME} (overrides all previous values)
  5. Crash if .env.{ENV_NAME} does not exist

Precedence (highest → lowest):
  .env.{ENV_NAME}  >  OS environment variables  >  .env (base)
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv


def _find_project_root() -> Path:
    """Locate the backend project root by walking up to find pyproject.toml."""
    current = Path(__file__).resolve().parent
    for _ in range(10):
        if (current / "pyproject.toml").exists():
            return current
        current = current.parent
    return Path.cwd()


def load_environment(*, project_root: Path | None = None) -> str:
    """
    Execute the two-file environment loading strategy.

    Returns the resolved ENV_NAME value.
    Terminates the process if ENV_NAME is missing or the
    environment-specific file does not exist.
    """
    root = project_root or _find_project_root()

    # --- Step 1: Check OS environment for ENV_NAME ---
    env_name = os.environ.get("ENV_NAME")

    # --- Step 2: If not found, load base .env to read ENV_NAME ---
    if not env_name:
        base_env_path = root / ".env"
        if base_env_path.exists():
            load_dotenv(base_env_path, override=False)
            env_name = os.environ.get("ENV_NAME")

    # --- Step 3: Validate ---
    if not env_name:
        _fatal(
            "ENV_NAME is not set. "
            "Set it as an OS environment variable or in the base .env file."
        )

    # --- Step 4: Load environment-specific file ---
    env_file = root / f".env.{env_name}"

    if not env_file.exists():
        _fatal(
            f"Environment file '{env_file.name}' does not exist at {root}. "
            f"Expected file for ENV_NAME='{env_name}'."
        )

    load_dotenv(env_file, override=True)

    return env_name


def _fatal(message: str) -> None:
    print(f"\n  FATAL CONFIGURATION ERROR\n  {message}\n", file=sys.stderr)
    sys.exit(1)
