"""Store Registry — groups block results by store, computes centroids, tracks best pin point."""
import logging
from typing import Optional, Dict
from geo import haversine
from database import upsert_store, update_store_best_point, upsert_store_stock

logger = logging.getLogger(__name__)

class StoreRegistry:
    def __init__(self, home_lat: float, home_lon: float):
        self.home_lat = home_lat
        self.home_lon = home_lon
        self._stores: Dict[str, dict] = {}  # in-memory cache

    async def record(
        self,
        store_id: str,
        store_name: Optional[str],
        center_lat: float,
        center_lon: float,
        in_stock: bool,
        price: Optional[float],
        product_id: Optional[str],
        now: str,
    ) -> dict:
        """Record a block result for a store. Returns the updated store info."""
        if store_id not in self._stores:
            self._stores[store_id] = {
                "store_id": store_id,
                "name": store_name,
                "points": [],
                "in_stock_points": [],
                "centroid_lat": center_lat,
                "centroid_lon": center_lon,
                "best_lat": center_lat,
                "best_lon": center_lon,
                "best_dist": haversine(self.home_lat, self.home_lon, center_lat, center_lon),
            }

        store = self._stores[store_id]
        store["points"].append((center_lat, center_lon))
        if store_name:
            store["name"] = store_name

        # Update centroid
        lats = [p[0] for p in store["points"]]
        lons = [p[1] for p in store["points"]]
        store["centroid_lat"] = sum(lats) / len(lats)
        store["centroid_lon"] = sum(lons) / len(lons)

        # Update best in-stock point (closest to home)
        if in_stock:
            dist = haversine(self.home_lat, self.home_lon, center_lat, center_lon)
            if dist < store["best_dist"]:
                store["best_dist"] = dist
                store["best_lat"] = center_lat
                store["best_lon"] = center_lon

        # Persist
        await upsert_store(store_id, {
            "name": store["name"],
            "center_lat": center_lat,
            "center_lon": center_lon,
            "now": now,
        })
        if in_stock and product_id:
            await upsert_store_stock(store_id, product_id, True, price, now)
            await update_store_best_point(store_id, store["best_lat"], store["best_lon"])

        return store

    def get_all(self) -> list:
        return list(self._stores.values())
