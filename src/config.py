import logging

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Project Configuration
    PROJECT_NAME: str = "ib"

    # IBKR Connection (Required by API, optional for Bot)
    IB_PORT: int = 4003
    IB_CLIENT_ID: int = 1

    @property
    def IB_HOST(self) -> str:
        return f"{self.PROJECT_NAME}-gateway"

    # API Security
    API_KEY: str

    # Database (Only required by Bot)
    DB_URL: str = ""

    # Telegram Bot (Only required by Bot)
    TELEGRAM_TOKEN: str = ""
    TELEGRAM_ALLOWED_IDS: str = ""  # Comma separated list of IDs
    CASH_DIFFERENCE_CHECK_INTERVAL: int = 300
    DB_INSERT_INTERVAL: int = 1800
    DELTA_ALERT_TIMES: str = "10:00,16:00,22:30"
    DELTA_ALERT_THRESHOLD: float = 0.25
    DELTA_ALERT_EXCLUDE: str = ""  # Comma-separated list of underlying tickers to exclude from delta alerts
    EXPIRY_ALERT_DAYS: str = "7,3,1"  # Days-to-expiry offsets for short-option expiry alerts

    @property
    def WEB_SERVICE_URL(self) -> str:
        return f"http://{self.PROJECT_NAME}-api:8000"

    @property
    def allowed_ids_list(self) -> list[int]:
        if not self.TELEGRAM_ALLOWED_IDS:
            return []
        ids = []
        for x in self.TELEGRAM_ALLOWED_IDS.split(","):
            x = x.strip()
            if not x:
                continue
            try:
                ids.append(int(x))
            except ValueError:
                logging.getLogger(__name__).warning(
                    "Ignoring invalid TELEGRAM_ALLOWED_IDS entry: %r", x
                )
        return ids

    @property
    def delta_alert_exclude_list(self) -> list[str]:
        """Tickers excluded from automated delta alerts (e.g. box spreads)."""
        if not self.DELTA_ALERT_EXCLUDE:
            return []
        return [x.strip().upper() for x in self.DELTA_ALERT_EXCLUDE.split(",") if x.strip()]

    # Flex Query & Email (Only required by Bot)
    IB_FLEX_TOKEN: str = ""
    IB_FLEX_DAILY_QUERY_ID: str = ""
    IB_FLEX_MONTHLY_QUERY_ID: str = ""
    IB_FLEX_TOKEN_EXPIRY: str = ""
    IB_FLEX_SCHEDULE_TIME: str = "07:30"

    EMAIL_SENDER: str = ""
    EMAIL_RECIPIENT: str = ""
    EMAIL_SMTP_SERVER: str = ""
    EMAIL_SMTP_PORT: int = 587
    EMAIL_SMTP_USER: str = ""
    EMAIL_SMTP_PASSWORD: str = ""

    # Timezone
    TZ: str = "UTC"

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore"
    )


settings = Settings()
