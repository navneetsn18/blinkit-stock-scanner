from pathlib import Path
from pydantic_settings import BaseSettings

_BASE_DIR = Path(__file__).resolve().parent
_ROOT_DIR = _BASE_DIR.parent

class Settings(BaseSettings):
    blinkit_base_url: str = "https://blinkit.com"
    blinkit_auth_token: str = ""
    blinkit_session_cookie: str = ""
    blinkit_device_id: str = "e404f0500c9f9a9c"
    blinkit_session_uuid: str = "49533066-1615-4f6c-85ce-80a9db84f21d"
    blinkit_app_version: str = "1010101010"
    blinkit_web_app_version: str = "1008010016"
    blinkit_rn_bundle_version: str = "1009003012"
    use_mock_adapter: bool = False

    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    host: str = "127.0.0.1"
    port: int = 8000
    debug: bool = True

    default_lat: float = 28.6431676
    default_lon: float = 77.0476425
    default_block_km: float = 1.5
    default_radius_km: float = 5.0
    max_requests_per_minute: int = 20
    min_delay_seconds: float = 1.5
    max_delay_seconds: float = 3.0
    store_cache_ttl_days: int = 7
    watch_mode_interval_minutes: int = 20

    class Config:
        env_file = (_ROOT_DIR / ".env", _BASE_DIR / ".env", ".env")
        env_file_encoding = "utf-8"
        extra = "ignore"

settings = Settings()
