"""Unit tests for layered YAML + environment configuration loading."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from invoice_intel.core.config import load_settings
from invoice_intel.core.exceptions import ConfigurationError


def test_load_settings_merges_base_and_local_yaml() -> None:
    settings = load_settings(env="local")
    assert settings.app_env == "local"
    assert settings.default_jurisdiction_profile == "IN-GST-v1"
    assert settings.default_currency == "INR"
    assert settings.max_concurrent_workers == 1
    assert settings.rag_enabled is False
    assert settings.mock_erp_enabled is True


def test_env_overrides_yaml(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "base.yaml").write_text(
        "app_env: base\nmax_upload_size_mb: 10\ndefault_currency: inr\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("MAX_UPLOAD_SIZE_MB", "42")
    monkeypatch.setenv("DEFAULT_CURRENCY", "eur")
    settings = load_settings(env="local", config_dir=tmp_path)
    assert settings.max_upload_size_mb == 42
    assert settings.default_currency == "EUR"


def test_invalid_yaml_raises_configuration_error(tmp_path: Path) -> None:
    (tmp_path / "base.yaml").write_text("- not-a-mapping\n", encoding="utf-8")
    with pytest.raises(ConfigurationError):
        load_settings(env="local", config_dir=tmp_path)


def test_invalid_currency_fails_validation(tmp_path: Path) -> None:
    (tmp_path / "base.yaml").write_text("default_currency: US1\n", encoding="utf-8")
    with pytest.raises(ValidationError):
        load_settings(
            env="local",
            config_dir=tmp_path,
            env_file=tmp_path / ".env.missing",
        )
