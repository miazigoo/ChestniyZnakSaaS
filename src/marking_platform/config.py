from functools import lru_cache

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_env: str = "development"
    database_url: str = "sqlite+aiosqlite:///./marking_platform.db"
    jwt_secret: str = "dev-secret-change-me-32-bytes-minimum"
    jwt_issuer: str = "marking-platform"
    jwt_audience: str = "marking-clients"
    access_token_ttl_min: int = 30
    refresh_token_ttl_days: int = 30
    public_app_url: str = "http://localhost:8000"
    cors_allowed_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])
    redis_url: str = "redis://redis:6379/0"
    yookassa_shop_id: str | None = None
    yookassa_secret_key: str | None = None
    yookassa_api_url: str = "https://api.yookassa.ru/v3"
    yookassa_verify_webhooks: bool = False
    yookassa_verify_ip: bool = False
    subscription_monthly_price_rub: int = 8000
    subscription_period_days: int = 30
    subscription_trial_days: int = 14
    subscription_grace_period_days: int = 3
    max_login_attempts: int = 5
    account_lockout_minutes: int = 15
    rate_limit_enabled: bool = True
    rate_limit_default_requests: int = 300
    rate_limit_window_seconds: int = 60
    code_upload_max_mb: int = 50
    email_provider: str = "disabled"
    smtp_host: str = "localhost"
    smtp_port: int = 465
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_use_ssl: bool = True
    email_from: str = "noreply@markingplatform.ru"
    email_from_name: str = "Marking Platform"

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    @model_validator(mode="after")
    def validate_settings(self) -> "Settings":
        if len(self.jwt_secret) < 32:
            raise ValueError("JWT_SECRET must be at least 32 characters")
        if self.app_env == "production":
            if self.jwt_secret == "dev-secret-change-me-32-bytes-minimum":
                raise ValueError("JWT_SECRET must be changed in production")
            if self.database_url.startswith("sqlite"):
                raise ValueError("SQLite is not allowed in production")
            if not self.yookassa_shop_id or not self.yookassa_secret_key:
                raise ValueError("YooKassa credentials are required in production")
            if not self.yookassa_verify_webhooks or not self.yookassa_verify_ip:
                raise ValueError("YooKassa webhook verification must be enabled in production")
            if "*" in self.cors_allowed_origins:
                raise ValueError("Wildcard CORS is not allowed in production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
