from pydantic import BaseModel
from typing import Optional, List
from enum import Enum

class BlockStatus(str, Enum):
    QUEUED = "QUEUED"
    CHECKING = "CHECKING"
    IN_STOCK = "IN_STOCK"
    OUT_OF_STOCK = "OUT_OF_STOCK"
    NOT_SERVICEABLE = "NOT_SERVICEABLE"
    ERROR = "ERROR"

class ScanMode(str, Enum):
    FIRST_HIT = "first_hit"
    FIND_ALL = "find_all"

class ScanStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    PAUSED = "paused"
    FINISHED = "finished"
    STOPPED = "stopped"
    ERROR = "error"

class CheckResult(BaseModel):
    status: BlockStatus
    store_id: Optional[str] = None
    store_name: Optional[str] = None
    product_name: Optional[str] = None
    product_id: Optional[str] = None
    price: Optional[float] = None
    delivery_time_min: Optional[int] = None
    error_message: Optional[str] = None
    retryable: bool = False
    raw_response: Optional[dict] = None

class BlockResult(BaseModel):
    id: int
    scan_id: str
    idx: int
    center_lat: float
    center_lon: float
    dist_km: float
    status: BlockStatus
    store_id: Optional[str] = None
    price: Optional[float] = None
    error: Optional[str] = None
    checked_at: Optional[str] = None

class StoreInfo(BaseModel):
    store_id: str
    name: Optional[str] = None
    centroid_lat: float
    centroid_lon: float
    best_lat: float
    best_lon: float
    sample_count: int
    first_seen: str
    last_seen: str
    dist_from_home: Optional[float] = None
    in_stock: Optional[bool] = None
    price: Optional[float] = None

class AreaBounds(BaseModel):
    north: float
    south: float
    east: float
    west: float

class UserConfig(BaseModel):
    auth_token: Optional[str] = None
    session_cookie: Optional[str] = None
    device_id: Optional[str] = None
    session_uuid: Optional[str] = None
    use_mock_adapter: Optional[bool] = None
    telegram_bot_token: Optional[str] = None
    telegram_chat_id: Optional[str] = None
    default_lat: Optional[float] = None
    default_lon: Optional[float] = None
    min_delay_seconds: Optional[float] = None
    max_delay_seconds: Optional[float] = None
    max_requests_per_minute: Optional[int] = None

class ScanCreate(BaseModel):
    home_lat: float
    home_lon: float
    product_query: str
    product_id: Optional[str] = None
    block_km: float = 1.5
    radius_km: float = 5.0
    mode: ScanMode = ScanMode.FIRST_HIT
    fast_rescan: bool = True
    bounds: Optional[AreaBounds] = None
    user_config: Optional[UserConfig] = None

class ScanResponse(BaseModel):
    id: str
    status: ScanStatus
    product_query: str
    product_id: Optional[str] = None
    home_lat: float
    home_lon: float
    block_km: float
    radius_km: float
    mode: ScanMode
    total_blocks: int
    done_blocks: int
    in_stock_count: int
    error_count: int
    created_at: str
    finished_at: Optional[str] = None
    blocks: List[BlockResult] = []
    stores: List[StoreInfo] = []

class WatchConfig(BaseModel):
    scan_id: Optional[str] = None
    home_lat: Optional[float] = None
    home_lon: Optional[float] = None
    product_query: Optional[str] = None
    interval_minutes: int = 20
    active: bool = True
    user_config: Optional[UserConfig] = None
