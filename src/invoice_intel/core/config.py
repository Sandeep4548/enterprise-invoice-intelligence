"""Layered application configuration (YAML defaults + environment overrides)."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from invoice_intel.core.exceptions import ConfigurationError

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_DEFAULT_CONFIG_DIR = _PROJECT_ROOT / "configs"


def _load_yaml_file(path: Path) -> dict[str, Any]:
    """Load a YAML mapping file, returning an empty dict if the file is empty."""
    if not path.exists():
        return {}
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigurationError(f"Failed to parse YAML config at {path}: {exc}") from exc
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ConfigurationError(f"YAML config at {path} must be a mapping at the root level.")
    return raw


class AppSettings(BaseSettings):
    """Typed runtime settings loaded from YAML configs, `.env`, and environment variables.

    Precedence (highest wins):
        1. Explicit constructor kwargs
        2. Process environment variables
        3. `.env` file values
        4. `configs/{APP_ENV}.yaml`
        5. `configs/base.yaml`
        6. Field defaults
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "enterprise-invoice-intelligence"
    app_env: str = "local"
    log_level: str = "INFO"
    max_concurrent_workers: int = Field(default=1, ge=1, le=8)

    # Tenant & jurisdiction defaults
    default_organization_code: str = "demo-org-in"
    default_jurisdiction_profile: str = "IN-GST-v1"
    default_currency: str = "INR"

    # Storage & intake limits
    storage_root: Path = Path("./storage")
    data_cache_dir: Path = Path("./data/processed")
    max_upload_size_mb: int = Field(default=20, ge=1, le=100)

    # Database (activated in Milestone 2)
    database_url: SecretStr | None = None
    db_echo: bool = False

    # Document processing (Milestone 3)
    doc_processor_backend: str = "pypdfium2_baseline"
    doc_max_pages: int = Field(default=25, ge=1, le=200)
    doc_render_dpi: int = Field(default=150, ge=72, le=400)

    # AI Extraction adapter (Milestone 5)
    extraction_provider: str = "rule_baseline"
    llm_api_base_url: str | None = None
    llm_api_key: SecretStr | None = None
    llm_model_name: str | None = None

    # RAG (Milestone 7)
    rag_enabled: bool = False
    rag_embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    rag_index_path: Path = Path("./data/indices/faiss")

    # Security (Milestone 9)
    secret_key: SecretStr | None = None
    access_token_expire_minutes: int = Field(default=60, ge=5, le=1440)
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    require_auth: bool = False  # Set true in production; keeps local test overrides flexible

    # Mock ERP simulation (Milestone 9)
    mock_erp_enabled: bool = True
    mock_erp_failure_rate: float = Field(default=0.0, ge=0.0, le=1.0)

    @field_validator("default_currency")
    @classmethod
    def _normalize_currency(cls, value: str) -> str:
        code = value.strip().upper()
        if len(code) != 3 or not code.isalpha():
            raise ValueError("default_currency must be a 3-letter ISO 4217 code.")
        return code

    @field_validator("log_level")
    @classmethod
    def _normalize_log_level(cls, value: str) -> str:
        level = value.strip().upper()
        allowed = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        if level not in allowed:
            raise ValueError(f"log_level must be one of {sorted(allowed)}.")
        return level


def load_settings(
    *,
    env: str | None = None,
    config_dir: Path | None = None,
    env_file: Path | None = None,
) -> AppSettings:
    """Build `AppSettings` from YAML layers overlaid by environment variables."""
    target_env = (env or os.environ.get("APP_ENV") or "local").strip().lower()
    cfg_dir = config_dir or _DEFAULT_CONFIG_DIR

    merged_yaml = _load_yaml_file(cfg_dir / "base.yaml")
    env_yaml = _load_yaml_file(cfg_dir / f"{target_env}.yaml")
    merged_yaml.update(env_yaml)

    # Environment variables and `.env` take priority over YAML defaults.
    env_settings = (
        AppSettings(_env_file=env_file)
        if env_file is not None
        else AppSettings()
    )
    explicit_fields = env_settings.model_fields_set

    final_data: dict[str, Any] = dict(merged_yaml)
    for field_name in explicit_fields:
        final_data[field_name] = getattr(env_settings, field_name)
    if env is not None:
        final_data["app_env"] = target_env

    return AppSettings(**final_data, _env_file=None)


@lru_cache(maxsize=1)
def get_settings() -> AppSettings:
    """Return cached singleton settings for the running process."""
    return load_settings()
