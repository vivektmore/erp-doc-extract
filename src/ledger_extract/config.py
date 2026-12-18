"""Application configuration loaded from environment variables."""

from __future__ import annotations

from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    extractor_provider: Literal["fake", "ollama", "azure"] = "fake"
    erp_backend: Literal["mock_erp", "quickbooks"] = "mock_erp"

    database_url_admin: str = "sqlite:///./ledger_extract.db"
    database_url_app: str = "sqlite:///./ledger_extract.db"
    postgres_app_password: str = "local-app-pw"

    api_key: str = "lex_local_development_key_not_secret"
    confidence_threshold: float = 0.85

    azure_docintel_endpoint: str = ""
    azure_docintel_api_key: str = ""
    azure_openai_endpoint: str = ""
    azure_openai_api_key: str = ""
    azure_openai_deployment: str = "gpt-4o-mini"
    azure_openai_api_version: str = "2024-10-21"

    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "llama3.2"

    qbo_realm_id: str = ""
    qbo_access_token: str = ""
    qbo_base_url: str = "https://sandbox-quickbooks.api.intuit.com"

    host: str = "127.0.0.1"
    port: int = 8000
    log_level: str = "INFO"
