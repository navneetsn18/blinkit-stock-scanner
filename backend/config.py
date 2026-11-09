from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    blinkit_base_url: str = "https://api.blinkit.com"
    blinkit_auth_token: str = ""
    blinkit_session_cookie: str = ""
    blinkit_app_version: str = "10.0.0"
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    host: str = "127.0.0.1"
    port: int = 8000
    debug: bool = True
    default_block_km: float = 1.5
    default_radius_km: float = 5.0
    max_requests_per_minute: int = 30
    min_delay_seconds: float = 1.5
    max_delay_seconds: float = 3.0
    store_cache_ttl_days: int = 7
    watch_mode_interval_minutes: int = 20

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"

settings = Settings()
