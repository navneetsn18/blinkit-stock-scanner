"""
Scan Orchestrator — owns the lifecycle of a scan (Phase 3 & Phase 5).
Features:
- Spiral outward block iteration
- FR9: Fast cached rescan (checks known store centroids first)
- Live Server-Sent Events (SSE)
- Pause, Resume, Stop controls
- Crash resilience (state saved per block in SQLite)
- Exponential backoff retry with jitter
- Error-rate circuit breaker (>30% errors aborts scan)
- Instant Telegram notifications on stock hit
"""

import asyncio
import logging
import uuid
from datetime import datetime, timezone
from typing import AsyncIterator, Optional, Dict
import json

from geo import generate_grid, generate_bounds_grid, haversine
from models import BlockStatus, ScanMode, ScanStatus, CheckResult
from database import (
    create_scan, insert_blocks, update_block, update_scan,
    get_scan, get_pending_blocks, get_scan_blocks, get_all_stores
)
from rate_limiter import rate_limiter, RateLimiter, BreakerState
from store_registry import StoreRegistry
from notifications import send_telegram_alert

logger = logging.getLogger(__name__)

# Active scans in memory: scan_id -> ScanOrchestrator
_active_scans: Dict[str, "ScanOrchestrator"] = {}


def get_orchestrator(scan_id: str) -> Optional["ScanOrchestrator"]:
    return _active_scans.get(scan_id)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class ScanOrchestrator:
    def __init__(
        self,
        scan_id: str,
        adapter,
        home_lat: float,
        home_lon: float,
        product_query: str,
        product_id: Optional[str],
        mode: ScanMode,
        blocks: list,
        radius_km: float = 5.0,
        fast_rescan: bool = True,
        user_config: Optional[dict] = None,
    ):
        self.scan_id = scan_id
        self.adapter = adapter
        self.home_lat = home_lat
        self.home_lon = home_lon
        self.product_query = product_query
        self.product_id = product_id
        self.mode = mode
        self.blocks = blocks
        self.radius_km = radius_km
        self.fast_rescan = fast_rescan
        self.user_config = user_config or {}
        self.user_telegram_bot_token = self.user_config.get("telegram_bot_token")
        self.user_telegram_chat_id = self.user_config.get("telegram_chat_id")
        if any(self.user_config.get(k) is not None for k in ("max_requests_per_minute", "min_delay_seconds", "max_delay_seconds")):
            self._limiter = RateLimiter(
                max_requests_per_minute=self.user_config.get("max_requests_per_minute"),
                min_delay_seconds=self.user_config.get("min_delay_seconds"),
                max_delay_seconds=self.user_config.get("max_delay_seconds"),
            )
        else:
            self._limiter = rate_limiter
        self._paused = False
        self._stopped = False
        self._event_queue: asyncio.Queue = asyncio.Queue()
        self._store_registry = StoreRegistry(home_lat, home_lon)
        self._task: Optional[asyncio.Task] = None
        self._in_stock_count = 0
        self._error_count = 0
        self._resolved_product_name: Optional[str] = None

    def pause(self):
        self._paused = True

    def resume(self):
        self._paused = False

    def stop(self):
        self._stopped = True
        self._paused = False

    def _emit(self, event_type: str, data: dict):
        self._event_queue.put_nowait({"type": event_type, "data": data})

    async def events(self) -> AsyncIterator[str]:
        """SSE event generator — yields formatted SSE strings."""
        while True:
            try:
                event = await asyncio.wait_for(self._event_queue.get(), timeout=25)
                yield f"event: {event['type']}\ndata: {json.dumps(event['data'])}\n\n"
                if event["type"] in ("done", "error"):
                    break
            except asyncio.TimeoutError:
                yield ": keepalive\n\n"

    async def start(self):
        """Start the scan loop in background task."""
        self._task = asyncio.create_task(self._run())

    async def _run(self):
        try:
            await update_scan(self.scan_id, {"status": "running"})
            all_blocks = await get_scan_blocks(self.scan_id)
            self._emit("plan", {"scan_id": self.scan_id, "blocks": all_blocks})

            # --- FR9: Fast Rescan (Check known stores first) ---
            if self.fast_rescan:
                known_stores = await get_all_stores()
                nearby = []
                for s in known_stores:
                    dist = haversine(self.home_lat, self.home_lon, s["best_lat"], s["best_lon"])
                    if dist <= self.radius_km:
                        nearby.append((dist, s))
                nearby.sort(key=lambda x: x[0])

                if nearby:
                    logger.info("FR9 Fast Rescan: Checking %d cached store(s) first", len(nearby))
                    self._emit("cached_check_start", {"count": len(nearby)})
                    for dist, store in nearby:
                        if self._stopped:
                            break
                        res = await self._check_with_retry({
                            "center_lat": store["best_lat"],
                            "center_lon": store["best_lon"],
                            "idx": -1,
                        })
                        now = now_iso()
                        if res.product_name and not self._resolved_product_name:
                            self._resolved_product_name = res.product_name

                        if res.status == BlockStatus.IN_STOCK:
                            self._in_stock_count += 1
                            s_info = await self._store_registry.record(
                                store_id=res.store_id or store["store_id"],
                                store_name=res.store_name or store["name"],
                                center_lat=store["best_lat"],
                                center_lon=store["best_lon"],
                                in_stock=True,
                                price=res.price,
                                product_id=res.product_id or self.product_id,
                                now=now,
                            )
                            self._emit("store_found", {
                                "scan_id": self.scan_id,
                                "store_id": res.store_id or store["store_id"],
                                "store_name": res.store_name or store["name"],
                                "product_name": res.product_name or self._resolved_product_name,
                                "centroid_lat": s_info["centroid_lat"],
                                "centroid_lon": s_info["centroid_lon"],
                                "best_lat": store["best_lat"],
                                "best_lon": store["best_lon"],
                                "in_stock": True,
                                "price": res.price,
                                "dist_km": dist,
                                "cached": True,
                            })
                            await send_telegram_alert(
                                product_name=res.product_name or self.product_query,
                                store_name=res.store_name or store["name"],
                                dist_km=dist,
                                lat=store["best_lat"],
                                lon=store["best_lon"],
                                price=res.price,
                                bot_token=self.user_telegram_bot_token,
                                chat_id=self.user_telegram_chat_id,
                            )
                            if self.mode == ScanMode.FIRST_HIT:
                                final_status = "finished"
                                await update_scan(self.scan_id, {
                                    "status": final_status,
                                    "in_stock_count": self._in_stock_count,
                                    "finished_at": now_iso(),
                                })
                                self._emit("done", {
                                    "scan_id": self.scan_id,
                                    "status": final_status,
                                    "in_stock_count": self._in_stock_count,
                                    "product_name": self._resolved_product_name or self.product_query,
                                    "stores": self._store_registry.get_all(),
                                    "cache_hit": True,
                                })
                                return

            # --- Full Grid Scan Loop ---
            pending = await get_pending_blocks(self.scan_id)
            done = len(all_blocks) - len(pending)

            for block in pending:
                if self._stopped:
                    break

                while self._paused and not self._stopped:
                    self._emit("paused", {"scan_id": self.scan_id})
                    await asyncio.sleep(1)

                if self._limiter.breaker_state == BreakerState.OPEN:
                    status = self._limiter.get_status()
                    self._emit("breaker_open", {
                        "scan_id": self.scan_id,
                        "cooldown_remaining": status["cooldown_remaining"],
                    })

                self._emit("block_start", {
                    "scan_id": self.scan_id,
                    "idx": block["idx"],
                    "lat": block["center_lat"],
                    "lon": block["center_lon"],
                    "dist_km": block.get("dist_km", 0),
                    "total": len(all_blocks),
                    "done": done,
                })
                await update_block(self.scan_id, block["idx"], {"status": "CHECKING"})

                result = await self._check_with_retry(block)
                now = now_iso()
                if result.product_name and not self._resolved_product_name:
                    self._resolved_product_name = result.product_name

                is_rate_error = result.status == BlockStatus.ERROR and (
                    "429" in (result.error_message or "") or "403" in (result.error_message or "")
                )

                if result.status == BlockStatus.ERROR:
                    self._limiter.record_failure(is_rate_limit=is_rate_error)
                    self._error_count += 1
                else:
                    self._limiter.record_success()

                store_event = None
                if result.store_id and result.store_id != "blinkit_store" and not str(result.store_id).startswith("dummy"):
                    store = await self._store_registry.record(
                        store_id=result.store_id,
                        store_name=result.store_name,
                        center_lat=block["center_lat"],
                        center_lon=block["center_lon"],
                        in_stock=(result.status == BlockStatus.IN_STOCK),
                        price=result.price,
                        product_id=result.product_id or self.product_id,
                        now=now,
                    )
                    dist = haversine(self.home_lat, self.home_lon, block["center_lat"], block["center_lon"])
                    store_event = {
                        "scan_id": self.scan_id,
                        "store_id": result.store_id,
                        "store_name": result.store_name,
                        "product_name": result.product_name or self._resolved_product_name,
                        "centroid_lat": store["centroid_lat"],
                        "centroid_lon": store["centroid_lon"],
                        "best_lat": store["best_lat"],
                        "best_lon": store["best_lon"],
                        "in_stock": (result.status == BlockStatus.IN_STOCK),
                        "price": result.price,
                        "dist_km": dist,
                    }

                if result.status == BlockStatus.IN_STOCK:
                    self._in_stock_count += 1
                    dist = haversine(self.home_lat, self.home_lon, block["center_lat"], block["center_lon"])
                    await send_telegram_alert(
                        product_name=result.product_name or self.product_query,
                        store_name=result.store_name or result.store_id,
                        dist_km=dist,
                        lat=block["center_lat"],
                        lon=block["center_lon"],
                        price=result.price,
                        bot_token=self.user_telegram_bot_token,
                        chat_id=self.user_telegram_chat_id,
                    )

                update_data = {
                    "status": result.status.value,
                    "store_id": result.store_id,
                    "price": result.price,
                    "error": result.error_message,
                    "checked_at": now,
                }
                await update_block(self.scan_id, block["idx"], update_data)
                done += 1
                await update_scan(self.scan_id, {
                    "done_blocks": done,
                    "in_stock_count": self._in_stock_count,
                    "error_count": self._error_count,
                })

                self._emit("block_result", {
                    "scan_id": self.scan_id,
                    "idx": block["idx"],
                    "lat": block["center_lat"],
                    "lon": block["center_lon"],
                    "dist_km": block.get("dist_km", 0),
                    "status": result.status.value,
                    "store_id": result.store_id,
                    "store_name": result.store_name,
                    "product_name": result.product_name or self._resolved_product_name,
                    "price": result.price,
                    "done": done,
                    "total": len(all_blocks),
                    "in_stock_count": self._in_stock_count,
                    "error_count": self._error_count,
                })

                if store_event:
                    self._emit("store_found", store_event)

                if self.mode == ScanMode.FIRST_HIT and result.status == BlockStatus.IN_STOCK:
                    break

                # Error rate guard: abort if >30% errors after 10 requests
                if done > 10 and (self._error_count / done) > 0.3:
                    await update_scan(self.scan_id, {"status": "error"})
                    self._emit("error", {
                        "scan_id": self.scan_id,
                        "message": "More than 30% of requests failed. Circuit breaker engaged.",
                    })
                    return

            final_status = "stopped" if self._stopped else "finished"
            await update_scan(self.scan_id, {"status": final_status, "finished_at": now_iso()})
            self._emit("done", {
                "scan_id": self.scan_id,
                "status": final_status,
                "in_stock_count": self._in_stock_count,
                "product_name": self._resolved_product_name or self.product_query,
                "stores": self._store_registry.get_all(),
            })

        except Exception as e:
            logger.exception("Scan %s crashed: %s", self.scan_id, e)
            await update_scan(self.scan_id, {"status": "error"})
            self._emit("error", {"scan_id": self.scan_id, "message": str(e)})
        finally:
            _active_scans.pop(self.scan_id, None)
            if hasattr(self.adapter, "close"):
                try:
                    await self.adapter.close()
                except Exception:
                    pass

    async def _check_with_retry(self, block: dict) -> CheckResult:
        delays = [2, 4, 8]
        last_result = None
        for attempt, delay in enumerate(delays + [None]):
            await self._limiter.acquire()
            result = await self.adapter.check(
                block["center_lat"], block["center_lon"],
                self.product_query, self.product_id
            )
            last_result = result
            if result.status != BlockStatus.ERROR or not result.retryable:
                return result
            if delay is not None:
                import random
                jitter = random.uniform(0, delay * 0.5)
                logger.info("Block %s retry %d in %.1fs", block.get("idx"), attempt + 1, delay + jitter)
                await asyncio.sleep(delay + jitter)
        return last_result


async def create_and_start_scan(adapter, data: dict) -> str:
    scan_id = str(uuid.uuid4())
    now = now_iso()
    bounds = data.get("bounds")
    if bounds:
        blocks = generate_bounds_grid(
            north=bounds["north"],
            south=bounds["south"],
            east=bounds["east"],
            west=bounds["west"],
            block_km=data["block_km"],
            origin_lat=data["home_lat"],
            origin_lon=data["home_lon"],
        )
        mid_lat = (bounds["north"] + bounds["south"]) / 2.0
        mid_lon = (bounds["east"] + bounds["west"]) / 2.0
        radius_km = haversine(data["home_lat"], data["home_lon"], bounds["north"], bounds["east"])
    else:
        blocks = generate_grid(data["home_lat"], data["home_lon"], data["block_km"], data["radius_km"])
        radius_km = data["radius_km"]

    scan_data = {
        "home_lat": data["home_lat"],
        "home_lon": data["home_lon"],
        "product_query": data["product_query"],
        "product_id": data.get("product_id"),
        "block_km": data["block_km"],
        "radius_km": radius_km,
        "mode": data["mode"],
        "created_at": now,
        "total_blocks": len(blocks),
    }
    await create_scan(scan_id, scan_data)
    await insert_blocks(scan_id, blocks)

    orch = ScanOrchestrator(
        scan_id=scan_id,
        adapter=adapter,
        home_lat=data["home_lat"],
        home_lon=data["home_lon"],
        product_query=data["product_query"],
        product_id=data.get("product_id"),
        mode=ScanMode(data["mode"]),
        blocks=blocks,
        radius_km=radius_km,
        fast_rescan=data.get("fast_rescan", True),
        user_config=data.get("user_config"),
    )
    _active_scans[scan_id] = orch
    await orch.start()
    return scan_id
