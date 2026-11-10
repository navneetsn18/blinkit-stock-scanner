"""
Watch Mode Service (FR10).
Periodically checks known store pins within radius and dispatches
instant Telegram notifications when an out-of-stock product appears.
"""

import asyncio
import logging
from datetime import datetime, timezone
from typing import Optional, Dict

from geo import haversine
from models import BlockStatus, CheckResult
from database import get_all_stores, upsert_store_stock
from notifications import send_telegram_alert
from rate_limiter import rate_limiter

logger = logging.getLogger(__name__)


class WatchService:
    def __init__(self):
        self._running = False
        self._task: Optional[asyncio.Task] = None
        self._adapter = None
        self._config: Dict = {}
        self._last_run: Optional[str] = None
        self._last_results: list = []
        self._found_stores: set = set()

    @property
    def is_active(self) -> bool:
        return self._running

    def get_status(self) -> dict:
        return {
            "active": self._running,
            "product_query": self._config.get("product_query"),
            "interval_minutes": self._config.get("interval_minutes", 20),
            "home_lat": self._config.get("home_lat"),
            "home_lon": self._config.get("home_lon"),
            "radius_km": self._config.get("radius_km", 5.0),
            "last_run": self._last_run,
            "found_count": len(self._found_stores),
            "last_results": self._last_results,
        }

    async def start(
        self,
        adapter,
        product_query: str,
        home_lat: float,
        home_lon: float,
        radius_km: float = 5.0,
        interval_minutes: int = 20,
        user_config: Optional[dict] = None,
    ):
        if self._running:
            await self.stop()

        self._adapter = adapter
        self._config = {
            "product_query": product_query,
            "home_lat": home_lat,
            "home_lon": home_lon,
            "radius_km": radius_km,
            "interval_minutes": interval_minutes,
            "user_config": user_config or {},
        }
        self._running = True
        self._found_stores.clear()
        self._task = asyncio.create_task(self._loop(adapter))
        logger.info("Watch mode started for '%s' every %d minutes", product_query, interval_minutes)

    async def stop(self):
        self._running = False
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None
        if self._adapter and hasattr(self._adapter, "close"):
            try:
                await self._adapter.close()
            except Exception:
                pass
        self._adapter = None
        logger.info("Watch mode stopped")

    async def _loop(self, adapter):
        while self._running:
            try:
                await self._run_single_check(adapter)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("Error in watch loop: %s", e)

            # Sleep for interval
            interval_sec = self._config.get("interval_minutes", 20) * 60
            logger.info("Watch mode sleeping for %d seconds", interval_sec)
            try:
                await asyncio.sleep(interval_sec)
            except asyncio.CancelledError:
                break

    async def _run_single_check(self, adapter):
        home_lat = self._config["home_lat"]
        home_lon = self._config["home_lon"]
        radius_km = self._config["radius_km"]
        product_query = self._config["product_query"]
        now = datetime.now(timezone.utc).isoformat()
        self._last_run = now

        all_stores = await get_all_stores()
        # Filter stores within home radius
        eligible = []
        for s in all_stores:
            dist = haversine(home_lat, home_lon, s["best_lat"], s["best_lon"])
            if dist <= radius_km:
                eligible.append((dist, s))
        eligible.sort(key=lambda x: x[0])

        logger.info("Watch check running across %d known store(s) within %.1f km", len(eligible), radius_km)
        results = []

        for dist, store in eligible:
            if not self._running:
                break
            await rate_limiter.acquire()
            res = await adapter.check(store["best_lat"], store["best_lon"], product_query)

            in_stock = res.status == BlockStatus.IN_STOCK
            results.append({
                "store_id": store["store_id"],
                "store_name": store["name"] or store["store_id"],
                "dist_km": dist,
                "in_stock": in_stock,
                "price": res.price,
                "checked_at": now,
            })

            if in_stock:
                await upsert_store_stock(store["store_id"], res.product_id or "tracked", True, res.price, now)
                if store["store_id"] not in self._found_stores:
                    self._found_stores.add(store["store_id"])
                    logger.info("Watch mode: NEW STOCK FOUND at %s! Sending alert.", store["name"])
                    user_cfg = self._config.get("user_config") or {}
                    await send_telegram_alert(
                        product_name=res.product_name or product_query,
                        store_name=store["name"] or store["store_id"],
                        dist_km=dist,
                        lat=store["best_lat"],
                        lon=store["best_lon"],
                        price=res.price,
                        bot_token=user_cfg.get("telegram_bot_token"),
                        chat_id=user_cfg.get("telegram_chat_id"),
                    )

        self._last_results = results


watch_service = WatchService()

