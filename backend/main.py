"""
Blinkit Stock Scanner — FastAPI Backend
Run with: uvicorn main:app --host 127.0.0.1 --port 8000 --reload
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
from models import ScanCreate, WatchConfig, ScanResponse
from orchestrator import create_and_start_scan, get_orchestrator
from rate_limiter import rate_limiter
from geo import haversine

logging.basicConfig(level=logging.DEBUG if settings.debug else logging.INFO,
                    format="%(asctime)s %(name)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

USE_MOCK = os.environ.get("USE_MOCK_ADAPTER", "true").lower() == "true"

def get_adapter():
    if USE_MOCK:
        from adapters.mock_adapter import MockAdapter
        return MockAdapter()
    else:
        from adapters.blinkit_adapter import BlinkitAdapter
        return BlinkitAdapter()

@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    logger.info("DB initialized. Using %s adapter.", "Mock" if USE_MOCK else "Blinkit")
    yield
    logger.info("Shutting down.")

app = FastAPI(title="Blinkit Stock Scanner", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve frontend static files
frontend_path = os.path.join(os.path.dirname(__file__), "..", "frontend")
if os.path.exists(frontend_path):
    app.mount("/static", StaticFiles(directory=frontend_path), name="static")

@app.get("/")
async def root():
    index_path = os.path.join(frontend_path, "index.html")
    if os.path.exists(index_path):
        return FileResponse(index_path)
    return {"status": "ok", "message": "Blinkit Stock Scanner API"}

@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "adapter": "mock" if USE_MOCK else "blinkit",
        "circuit_breaker": rate_limiter.get_status(),
    }

@app.post("/api/scans")
async def create_scan_endpoint(body: ScanCreate):
    adapter = get_adapter()
    scan_id = await create_and_start_scan(adapter, {
        "home_lat": body.home_lat,
        "home_lon": body.home_lon,
        "product_query": body.product_query,
        "product_id": body.product_id,
        "block_km": body.block_km,
        "radius_km": body.radius_km,
        "mode": body.mode.value,
    })
    return {"scan_id": scan_id}

@app.get("/api/scans/{scan_id}")
async def get_scan_endpoint(scan_id: str):
    scan = await get_scan(scan_id)
    if not scan:
        raise HTTPException(404, "Scan not found")
    blocks = await get_scan_blocks(scan_id)
    stores = await get_all_stores()
    # Enrich stores with distance from home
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

@app.post("/api/watch")
async def watch_mode(body: WatchConfig):
    # TODO Phase 5: implement watch mode with Telegram notifications
    return {"status": "not_implemented", "message": "Watch mode coming in Phase 5"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host=settings.host, port=settings.port, reload=settings.debug)
