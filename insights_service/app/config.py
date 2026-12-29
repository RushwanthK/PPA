"""Settings, from environment variables or insights_service/.env."""

from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

SERVICE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=SERVICE_DIR / ".env", env_file_encoding="utf-8",
                                      extra="ignore", populate_by_name=True)

    # Shared with the AI service only. Without it (or if it is short) no trace is accepted.
    service_key: SecretStr | None = Field(None, alias="INSIGHTS_SERVICE_KEY")
    flask_api_url: str = Field("http://127.0.0.1:5000", alias="FLASK_API_URL")
    ai_api_url: str = Field("http://127.0.0.1:8001", alias="AI_API_URL")
    cors_origins: str = Field("http://localhost:3000", alias="INSIGHTS_CORS_ORIGINS")
    # Flask and the AI service sleep on Render's free tier and take about a minute to start.
    upstream_timeout_seconds: float = Field(75.0, gt=0, alias="INSIGHTS_UPSTREAM_TIMEOUT_SECONDS")
    auth_cache_seconds: float = Field(30.0, ge=0, le=300, alias="AUTH_CACHE_SECONDS")

    # Traces hold personal data, so they live in memory only, for a limited time.
    traces_per_user: int = Field(20, ge=1, le=100, alias="INSIGHTS_TRACES_PER_USER")
    max_users: int = Field(50, ge=1, alias="INSIGHTS_MAX_USERS")
    trace_ttl_seconds: int = Field(4 * 3600, ge=60, alias="INSIGHTS_TRACE_TTL_SECONDS")
    max_trace_bytes: int = Field(1_000_000, ge=10_000, alias="INSIGHTS_MAX_TRACE_BYTES")

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip()]
