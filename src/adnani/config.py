from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_env: str = "development"
    database_url: str = "sqlite:///./adnani_dev.db"
    telegram_bot_token: str = ""
    telegram_webhook_secret: str = ""
    admin_telegram_ids: str = ""
    risk_per_trade_percent: float = 1.0

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
