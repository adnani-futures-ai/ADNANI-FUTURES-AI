from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    app_env: str = "development"
    database_url: str = "sqlite:///./adnani_dev.db"
    toobit_base_url: str = "https://api.toobit.com"
    toobit_klines_path: str = "/quote/v1/klines"
    telegram_bot_token: str = ""
    telegram_webhook_secret: str = ""
    admin_telegram_ids: str = ""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
