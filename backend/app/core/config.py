"""Application configuration.

All values are environment-driven. Nothing secret is ever hardcoded; defaults
are safe for local development only.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "SalesPulse AI"
    app_version: str = "1.0.0"
    environment: str = "development"
    log_level: str = "INFO"

    # Storage -----------------------------------------------------------
    data_dir: Path = BASE_DIR / "data"
    demo_dir: Path = BASE_DIR / "data" / "demo"
    upload_dir: Path = BASE_DIR / "data" / "uploads"
    artifact_dir: Path = BASE_DIR / "data" / "artifacts"

    # Database ----------------------------------------------------------
    # SQLite for local dev; set DATABASE_URL to a Postgres DSN in production.
    database_url: str = f"sqlite:///{BASE_DIR / 'data' / 'salespulse.db'}"

    # Upload guards -----------------------------------------------------
    max_upload_mb: int = 25
    allowed_extensions: tuple[str, ...] = (".csv",)
    max_rows: int = 500_000

    # LLM (optional). When unset the deterministic reasoning engine is used.
    llm_provider: str = "deterministic"  # deterministic | openai
    llm_api_key: str | None = None
    llm_model: str = "gpt-4o-mini"

    # CORS. Single-origin by default because the API serves the frontend from
    # the same process, so no cross-origin access is required.
    cors_origins: str = "*"

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def is_production(self) -> bool:
        return self.environment.lower() in {"production", "prod"}

    def config_warnings(self) -> list[str]:
        """Deployment misconfigurations worth surfacing at startup.

        Reported rather than enforced: a wildcard CORS policy is correct for the
        default single-origin deployment but wrong once the frontend is served
        from a CDN on another domain.
        """
        warnings: list[str] = []
        if self.is_production:
            if self.cors_origins.strip() == "*":
                warnings.append(
                    "CORS_ORIGINS is '*' in production. Set an explicit origin list "
                    "if the frontend is served from a different domain."
                )
            if self.database_url.startswith("sqlite"):
                warnings.append(
                    "DATABASE_URL is SQLite in production. Point it at PostgreSQL for concurrent access and durability."
                )
        return warnings

    def ensure_dirs(self) -> None:
        for d in (self.data_dir, self.demo_dir, self.upload_dir, self.artifact_dir):
            Path(d).mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.ensure_dirs()
    return s


settings = get_settings()
