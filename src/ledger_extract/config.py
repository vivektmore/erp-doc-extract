"""Application configuration loaded from environment variables."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PACKAGE_DIR = Path(__file__).resolve().parent


def find_project_dir(working_dir: Path) -> Path:
    """Folder with alembic.ini, migrations/ and evals/: the working directory, else the checkout.

    In the container the package is installed in site-packages, away from those files.
    """
    if (working_dir / "alembic.ini").is_file():
        return working_dir
    return PACKAGE_DIR.parents[1]


PROJECT_DIR = find_project_dir(Path.cwd())

# Public local-only defaults; production refuses to start with them.
LOCAL_API_KEY = "lex_local_development_key_not_secret"
LOCAL_DB_APP_PASSWORD = "local-app-pw"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: Literal["local", "production"] = "local"
    extractor_provider: Literal["fake", "ollama", "azure"] = "fake"
    erp_backend: Literal["mock_erp", "quickbooks"] = "mock_erp"

    database_url_admin: str = "sqlite:///./ledger_extract.db"
    database_url_app: str = "sqlite:///./ledger_extract.db"
    postgres_app_password: SecretStr = SecretStr(LOCAL_DB_APP_PASSWORD)

    api_key: SecretStr = SecretStr(LOCAL_API_KEY)
    confidence_threshold: float = 0.85
    no_po_review_limit: Decimal = Decimal("5000.00")

    azure_docintel_endpoint: str = ""
    azure_docintel_api_key: SecretStr = SecretStr("")
    azure_openai_endpoint: str = ""
    azure_openai_api_key: SecretStr = SecretStr("")
    azure_openai_deployment: str = "gpt-4o-mini"
    azure_openai_reasoning_effort: str = ""
    azure_openai_api_version: str = "2024-10-21"

    max_completion_tokens: int = 4000
    input_cost_per_million: float = 0.15
    output_cost_per_million: float = 0.60
    ocr_cost_per_1000_pages: float = 1.50

    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "llama3.2"

    qbo_realm_id: str = ""
    qbo_access_token: SecretStr = SecretStr("")
    qbo_expense_account_id: str = ""
    qbo_base_url: str = "https://sandbox-quickbooks.api.intuit.com"

    # Kill switch: true stops new extraction and ERP posting without a redeploy.
    automation_paused: bool = False

    host: str = "127.0.0.1"
    port: int = 8000
    log_level: str = "INFO"

    @model_validator(mode="after")
    def _fail_fast_on_unsafe_settings(self) -> Settings:
        problems: list[str] = []
        if self.app_env == "production":
            if self.api_key.get_secret_value() in ("", LOCAL_API_KEY):
                problems.append("API_KEY must be set to a non-default value")
            if self.postgres_app_password.get_secret_value() in ("", LOCAL_DB_APP_PASSWORD):
                problems.append("POSTGRES_APP_PASSWORD must be set to a non-default value")
        if self.extractor_provider == "azure" and not (
            self.azure_openai_endpoint and self.azure_openai_api_key.get_secret_value()
        ):
            problems.append("AZURE_OPENAI_ENDPOINT and AZURE_OPENAI_API_KEY are required")
        if self.erp_backend == "quickbooks" and not (
            self.qbo_realm_id
            and self.qbo_access_token.get_secret_value()
            and self.qbo_expense_account_id
        ):
            problems.append(
                "QBO_REALM_ID, QBO_ACCESS_TOKEN and QBO_EXPENSE_ACCOUNT_ID are required"
            )
        if problems:
            raise ValueError("Invalid settings: " + "; ".join(problems))
        return self
