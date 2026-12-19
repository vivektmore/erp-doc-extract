"""Settings fail fast on unsafe production configuration."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from ledger_extract.config import Settings, find_project_dir


def test_local_defaults_start_and_hide_secrets() -> None:
    cfg = Settings(_env_file=None)  # type: ignore[call-arg]
    assert cfg.app_env == "local"
    assert "lex_local" not in repr(cfg)


def test_production_refuses_public_default_keys() -> None:
    with pytest.raises(ValidationError, match="API_KEY must be set"):
        Settings(_env_file=None, app_env="production")  # type: ignore[call-arg]


def test_production_starts_with_real_keys() -> None:
    cfg = Settings(  # type: ignore[call-arg]
        _env_file=None,
        app_env="production",
        api_key="k" * 32,
        postgres_app_password="p" * 32,
    )
    assert cfg.api_key.get_secret_value() == "k" * 32


def test_project_files_are_found_from_the_working_directory_or_the_checkout(tmp_path: Path) -> None:
    assert (find_project_dir(tmp_path) / "migrations").is_dir()
    (tmp_path / "alembic.ini").touch()
    assert find_project_dir(tmp_path) == tmp_path
