from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_env: str = "development"
    database_url: str = "sqlite:///./marking_platform.db"
    jwt_secret: str = "dev-secret-change-me-32-bytes-minimum"
    jwt_issuer: str = "marking-platform"
    jwt_audience: str = "marking-clients"
    access_token_ttl_min: int = 30
    refresh_token_ttl_days: int = 30
    public_app_url: str = "http://localhost:8000"
    yookassa_shop_id: str | None = None
    yookassa_secret_key: str | None = None
    yookassa_api_url: str = "https://api.yookassa.ru/v3"
    yookassa_verify_webhooks: bool = False
    subscription_monthly_price_rub: int = 8000
    subscription_period_days: int = 30

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")


@lru_cache
def get_settings() -> Settings:
    return Settings()
