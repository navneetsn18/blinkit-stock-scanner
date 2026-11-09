"""
Scan Orchestrator — owns the lifecycle of a scan.
State is persisted after every block so crashes can be resumed.
"""
import asyncio
import logging
import uuid
from datetime import datetime, timezone
from typing import AsyncIterator, Optional, Dict
import json

from geo import generate_grid, haversine
from models import BlockStatus, ScanMode, ScanStatus, CheckResult
from database import (
    create_scan, insert_blocks, update_block, update_scan,
    get_scan, get_pending_blocks, get_scan_blocks
)
from rate_limiter import rate_limiter, BreakerState
from store_registry import StoreRegistry

logger = logging.getLogger(__name__)

# Active scans: scan_id -> Orchestrator instance
_active_scans: Dict[str, "ScanOrchestrator"] = {}

def get_orchestrator(scan_id: str) -> Optional["ScanOrchestrator"]:
    return _active_scans.get(scan_id)

def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()

class ScanOrchestrator:
    def __init__(self, scan_id: str, adapter, home_lat: float, home_lon: float,
                 product_query: str, product_id: Optional[str],
                 mode: ScanMode, blocks: list):
        self.scan_id = scan_id
        self.adapter = adapter
        self.home_lat = home_lat
        self.home_lon = home_lon
        self.product_query = product_query
        self.product_id = product_id
        self.mode = mode
        self.blocks = blocks
        self._paused = False
        self._stopped = False
        self._event_queue: asyncio.Queue = asyncio.Queue()
        self._store_registry = StoreRegistry(home_lat, home_lon)
        self._task: Optional[asyncio.Task] = None
        self._in_stock_count = 0
        self._error_count = 0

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
                event = await asyncio.wait_for(self._event_queue.get(), timeout=30)
                yield f"event: {event['type']}\ndata: {json.dumps(event['data'])}\n\n"
                if event["type"] in ("done", "error"):
                    break
            except asyncio.TimeoutError:
                yield ": keepalive\n\n"  # SSE keepalive comment

    async def start(self):
        """Start or resume the scan loop."""
        self._task = asyncio.create_task(self._run())

    async def _run(self):
        try:
            await update_scan(self.scan_id, {"status": "running"})
            pending = await get_pending_blocks(self.scan_id)

            # Emit plan (all blocks for initial map rendering)
            all_blocks = await get_scan_blocks(self.scan_id)
            self._emit("plan", {"scan_id": self.scan_id, "blocks": all_blocks})

            done = 0
            total = len(pending) + (len(all_blocks) - len(pending))

            for block in pending:
                if self._stopped:
                    break

                while self._paused and not self._stopped:
                    self._emit("paused", {"scan_id": self.scan_id})
                    await asyncio.sleep(1)

                if rate_limiter.breaker_state == BreakerState.OPEN:
                    status = rate_limiter.get_status()
                    self._emit("breaker_open", {
                        "scan_id": self.scan_id,
                        "cooldown_remaining": status["cooldown_remaining"]
                    })

                self._emit("block_start", {"scan_id": self.scan_id, "idx": block["idx"]})
                await update_block(self.scan_id, block["idx"], {"status": "CHECKING"})

                # Retry logic
                result = await self._check_with_retry(block)
                now = now_iso()

                # Determine if rate limited
                is_rate_error = result.status == BlockStatus.ERROR and (
                    "429" in (result.error_message or "") or "403" in (result.error_message or "")
                )

                if result.status == BlockStatus.ERROR:
                    rate_limiter.record_failure(is_rate_limit=is_rate_error)
                    self._error_count += 1
                else:
                    rate_limiter.record_success()

                # Store registration
                store_event = None
                if result.store_id:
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
                        "centroid_lat": store["centroid_lat"],
                        "centroid_lon": store["centroid_lon"],
                        "best_lat": store["best_lat"],
                        "best_lon": store["best_lon"],
                        "in_stock": result.status == BlockStatus.IN_STOCK,
                        "price": result.price,
                        "dist_km": dist,
                    }

                if result.status == BlockStatus.IN_STOCK:
                    self._in_stock_count += 1

                # Persist block result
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

                block_event_data = {
                    "scan_id": self.scan_id,
                    "idx": block["idx"],
                    "status": result.status.value,
                    "store_id": result.store_id,
                    "store_name": result.store_name,
                    "price": result.price,
                    "done": done,
                    "total": len(all_blocks),
                    "in_stock_count": self._in_stock_count,
                    "error_count": self._error_count,
                }
                self._emit("block_result", block_event_data)

                if store_event:
                    self._emit("store_found", store_event)

                # First hit mode
                if self.mode == ScanMode.FIRST_HIT and result.status == BlockStatus.IN_STOCK:
                    break

                # Check error rate
                if done > 10 and self._error_count / done > 0.3:
                    await update_scan(self.scan_id, {"status": "error"})
                    self._emit("error", {
                        "scan_id": self.scan_id,
                        "message": "More than 30% of requests failed. Adapter may need updating."
                    })
                    return

            final_status = "stopped" if self._stopped else "finished"
            await update_scan(self.scan_id, {"status": final_status, "finished_at": now_iso()})
            self._emit("done", {
                "scan_id": self.scan_id,
                "status": final_status,
                "in_stock_count": self._in_stock_count,
                "stores": self._store_registry.get_all()
            })

        except Exception as e:
            logger.exception("Scan %s crashed: %s", self.scan_id, e)
            await update_scan(self.scan_id, {"status": "error"})
            self._emit("error", {"scan_id": self.scan_id, "message": str(e)})
        finally:
            _active_scans.pop(self.scan_id, None)

    async def _check_with_retry(self, block: dict) -> CheckResult:
        """Check a block with exponential backoff retries."""
        from models import BlockStatus, CheckResult
        delays = [2, 4, 8]
        last_result = None
        for attempt, delay in enumerate(delays + [None]):
            await rate_limiter.acquire()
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
                logger.info("Block %d retry %d in %.1fs", block["idx"], attempt + 1, delay + jitter)
                await asyncio.sleep(delay + jitter)
        return last_result


async def create_and_start_scan(adapter, data: dict) -> str:
    """Create a new scan, persist it, and start the orchestrator."""
    scan_id = str(uuid.uuid4())
    now = now_iso()
    blocks = generate_grid(data["home_lat"], data["home_lon"], data["block_km"], data["radius_km"])

    scan_data = {**data, "created_at": now, "total_blocks": len(blocks)}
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
    )
    _active_scans[scan_id] = orch
    await orch.start()
    return scan_id
