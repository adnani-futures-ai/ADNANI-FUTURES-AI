from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_env: str = "development"
    database_url: str = "sqlite:///./adnani_dev.db"
    telegram_bot_token: str = ""
    telegram_webhook_secret: str = ""
    admin_telegram_ids: str = ""
    public_base_url: str = ""
    risk_per_trade_percent: float = Field(default=1.0, gt=0, le=1.0)
    max_backtest_leverage: float = Field(default=20.0, ge=1, le=20)
    scan_max_symbols: int = Field(default=15, ge=1, le=50)
    scan_interval_seconds: int = Field(default=300, ge=60, le=3600)

    @property
    def admin_ids(self) -> set[int]:
        values = set()
        for raw in self.admin_telegram_ids.split(","):
            item = raw.strip()
            if not item:
                continue
            try:
                values.add(int(item))
            except ValueError as exc:
                raise ValueError(
                    "ADMIN_TELEGRAM_IDS must contain comma-separated integers"
                ) from exc
        return values

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
