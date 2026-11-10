"""
Blinkit Stock Scanner — FastAPI Backend (Phases 1–6 Complete).
"""
import asyncio
import logging
import os
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, StreamingResponse

from config import settings
from database import init_db, get_scan, get_scan_blocks, get_all_stores, get_scan_history
from models import ScanCreate, WatchConfig, ScanResponse, UserConfig
from orchestrator import create_and_start_scan, get_orchestrator
from rate_limiter import rate_limiter
from geo import haversine
from notifications import test_telegram_connection
from watch_service import watch_service
from pydantic import BaseModel

logging.basicConfig(
    level=logging.DEBUG if settings.debug else logging.INFO,
    format="%(asctime)s %(name)s %(levelname)s %(message)s"
)
logger = logging.getLogger(__name__)

class TelegramTestRequest(BaseModel):
    bot_token: Optional[str] = None
    chat_id: Optional[str] = None


class BlinkitTestRequest(BaseModel):
    lat: float = 28.643168
    lon: float = 77.047642
    user_config: Optional[UserConfig] = None

# Check if mock adapter is requested via env or config
def is_mock_enabled() -> bool:
    env_val = os.environ.get("USE_MOCK_ADAPTER")
    if env_val is not None:
        return env_val.lower() == "true"
    return settings.use_mock_adapter


def build_adapter(user_config: Optional[UserConfig] = None):
    use_mock = None
    if user_config and user_config.use_mock_adapter is not None:
        use_mock = user_config.use_mock_adapter
    else:
        use_mock = is_mock_enabled()

    if use_mock:
        from adapters.mock_adapter import MockAdapter
        return MockAdapter()
    else:
        from adapters.blinkit_adapter import BlinkitAdapter
        return BlinkitAdapter(
            auth_token=user_config.auth_token if (user_config and user_config.auth_token) else None,
            session_cookie=user_config.session_cookie if (user_config and user_config.session_cookie) else None,
            device_id=user_config.device_id if (user_config and user_config.device_id) else None,
            session_uuid=user_config.session_uuid if (user_config and user_config.session_uuid) else None,
        )


def get_adapter():
    return build_adapter()


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    adapter_name = "Mock (fake Delhi stores)" if is_mock_enabled() else "Real Blinkit API"
    logger.info("Database initialized. Active adapter: %s", adapter_name)
    yield
    if watch_service.is_active:
        await watch_service.stop()
    logger.info("Application shutdown complete.")


app = FastAPI(title="Blinkit Stock Scanner", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

frontend_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "frontend"))
if os.path.exists(frontend_path):
    app.mount("/static", StaticFiles(directory=frontend_path), name="static")


@app.get("/")
async def root():
    index_path = os.path.join(frontend_path, "index.html")
    if os.path.exists(index_path):
        return FileResponse(index_path)
    return {"status": "ok", "message": "Blinkit Stock Scanner API"}


@app.get("/style.css")
async def get_css():
    css_path = os.path.join(frontend_path, "style.css")
    if os.path.exists(css_path):
        return FileResponse(css_path, media_type="text/css")
    raise HTTPException(404, "style.css not found")


@app.get("/app.js")
async def get_js():
    js_path = os.path.join(frontend_path, "app.js")
    if os.path.exists(js_path):
        return FileResponse(js_path, media_type="application/javascript")
    raise HTTPException(404, "app.js not found")


@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "adapter": "mock" if is_mock_enabled() else "blinkit",
        "default_lat": settings.default_lat,
        "default_lon": settings.default_lon,
        "default_radius_km": settings.default_radius_km,
        "default_block_km": settings.default_block_km,
        "watch_mode_active": watch_service.is_active,
        "circuit_breaker": rate_limiter.get_status(),
    }


@app.get("/api/config/defaults")
async def get_config_defaults():
    return {
        "auth_token": "",
        "session_cookie": "",
        "device_id": "",
        "session_uuid": "",
        "use_mock_adapter": is_mock_enabled(),
        "telegram_bot_token": "",
        "telegram_chat_id": "",
        "auto_session_supported": True,
        "default_lat": settings.default_lat,
        "default_lon": settings.default_lon,
        "default_block_km": settings.default_block_km,
        "default_radius_km": settings.default_radius_km,
        "min_delay_seconds": settings.min_delay_seconds,
        "max_delay_seconds": settings.max_delay_seconds,
        "max_requests_per_minute": settings.max_requests_per_minute,
    }


@app.post("/api/scans")
async def create_scan_endpoint(body: ScanCreate):
    adapter = build_adapter(body.user_config)
    scan_id = await create_and_start_scan(adapter, {
        "home_lat": body.home_lat,
        "home_lon": body.home_lon,
        "product_query": body.product_query,
        "product_id": body.product_id,
        "block_km": body.block_km,
        "radius_km": body.radius_km,
        "mode": body.mode.value,
        "fast_rescan": body.fast_rescan,
        "bounds": body.bounds.model_dump() if body.bounds else None,
        "user_config": body.user_config.model_dump() if body.user_config else None,
    })
    return {"scan_id": scan_id}


@app.get("/api/scans/{scan_id}")
async def get_scan_endpoint(scan_id: str):
    scan = await get_scan(scan_id)
    if not scan:
        raise HTTPException(404, "Scan not found")
    blocks = await get_scan_blocks(scan_id)
    stores = await get_all_stores()
    for store in stores:
        store["dist_from_home"] = haversine(
            scan["home_lat"], scan["home_lon"],
            store["centroid_lat"], store["centroid_lon"]
        )
    stores.sort(key=lambda s: s["dist_from_home"])
    return {**scan, "blocks": blocks, "stores": stores}


@app.get("/api/scans/{scan_id}/events")
async def scan_events(scan_id: str):
    orch = get_orchestrator(scan_id)
    if not orch:
        raise HTTPException(404, "Scan not active (may be finished or not found)")

    return StreamingResponse(
        orch.events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        }
    )


@app.post("/api/scans/{scan_id}/pause")
async def pause_scan(scan_id: str):
    orch = get_orchestrator(scan_id)
    if not orch:
        raise HTTPException(404, "Scan not active")
    orch.pause()
    return {"status": "paused"}


@app.post("/api/scans/{scan_id}/resume")
async def resume_scan(scan_id: str):
    orch = get_orchestrator(scan_id)
    if not orch:
        raise HTTPException(404, "Scan not active")
    orch.resume()
    return {"status": "resumed"}


@app.post("/api/scans/{scan_id}/stop")
async def stop_scan(scan_id: str):
    orch = get_orchestrator(scan_id)
    if not orch:
        raise HTTPException(404, "Scan not active")
    orch.stop()
    return {"status": "stopped"}


@app.get("/api/stores")
async def get_stores():
    stores = await get_all_stores()
    return {"stores": stores}


@app.get("/api/history")
async def get_history():
    history = await get_scan_history(limit=20)
    return {"scans": history}


# --- Phase 5: Watch Mode & Alerts ---
@app.get("/api/watch/status")
async def watch_status():
    return watch_service.get_status()


@app.post("/api/watch/start")
async def start_watch(body: WatchConfig):
    if not body.home_lat or not body.home_lon or not body.product_query:
        raise HTTPException(400, "home_lat, home_lon, and product_query are required to watch")
    adapter = build_adapter(body.user_config)
    await watch_service.start(
        adapter=adapter,
        product_query=body.product_query,
        home_lat=body.home_lat,
        home_lon=body.home_lon,
        radius_km=settings.default_radius_km,
        interval_minutes=body.interval_minutes or settings.watch_mode_interval_minutes,
        user_config=body.user_config.model_dump() if body.user_config else None,
    )
    return {"status": "started", "config": watch_service.get_status()}


@app.post("/api/watch/stop")
async def stop_watch():
    await watch_service.stop()
    return {"status": "stopped"}


@app.post("/api/telegram/test")
async def telegram_test(body: Optional[TelegramTestRequest] = None):
    token = body.bot_token if body else None
    chat_id = body.chat_id if body else None
    result = await test_telegram_connection(bot_token=token, chat_id=chat_id)
    return result


@app.post("/api/blinkit/session/test")
async def blinkit_session_test(body: Optional[BlinkitTestRequest] = None):
    """Test live Blinkit auto-session (or custom cookies) at the given coordinates."""
    from adapters.blinkit_adapter import BlinkitAdapter
    cfg = body.user_config if body else None
    lat = body.lat if body else settings.default_lat
    lon = body.lon if body else settings.default_lon
    adapter = BlinkitAdapter(
        auth_token=cfg.auth_token if (cfg and cfg.auth_token) else None,
        session_cookie=cfg.session_cookie if (cfg and cfg.session_cookie) else None,
        device_id=cfg.device_id if (cfg and cfg.device_id) else None,
        session_uuid=cfg.session_uuid if (cfg and cfg.session_uuid) else None,
    )
    try:
        res = await adapter.check(lat, lon, "561268", "561268")
        cookies = list(adapter._session.cookies.keys()) if adapter._session else []
        ok = res.status.value in ("IN_STOCK", "OUT_OF_STOCK", "NOT_SERVICEABLE")
        return {
            "ok": ok,
            "status": res.status.value,
            "product_name": res.product_name,
            "store_name": res.store_name,
            "cookies_acquired": cookies,
            "error": res.error_message,
        }
    finally:
        await adapter.close()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host=settings.host, port=settings.port, reload=settings.debug)
