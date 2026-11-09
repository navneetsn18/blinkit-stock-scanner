import asyncio
import random
import math
from models import CheckResult, BlockStatus
from adapters.base import BaseAdapter

# Fake store zones centered around Delhi (South and West Delhi)
MOCK_STORES = [
    {"id": "store_001", "name": "Blinkit Lajpat Nagar",    "lat": 28.5676, "lon": 77.2432, "radius": 2.5},
    {"id": "store_002", "name": "Blinkit South Extension",  "lat": 28.5750, "lon": 77.2200, "radius": 2.0},
    {"id": "store_003", "name": "Blinkit Saket",            "lat": 28.5248, "lon": 77.2135, "radius": 2.0},
    {"id": "store_004", "name": "Blinkit Hauz Khas",        "lat": 28.5444, "lon": 77.2050, "radius": 1.8},
    {"id": "store_005", "name": "Blinkit Vasant Kunj",      "lat": 28.5225, "lon": 77.1570, "radius": 2.2},
    {"id": "store_006", "name": "Blinkit Uttam Nagar",      "lat": 28.6430, "lon": 77.0470, "radius": 2.5},
    {"id": "store_007", "name": "Blinkit Janakpuri",        "lat": 28.6219, "lon": 77.0878, "radius": 2.5},
    {"id": "store_008", "name": "Blinkit Dwarka Sector 6",  "lat": 28.5921, "lon": 77.0601, "radius": 2.8},
]

PRODUCTS = {
    "566368": {"id": "566368", "name": "Philips AC0920/60 Air Purifier (21W, Corded)", "price": 9499.0},
    "air purifier": {"id": "566368", "name": "Philips AC0920/60 Air Purifier (21W, Corded)", "price": 9499.0},
    "milk": {"id": "prod_milk_001", "name": "Amul Full Cream Milk 1L", "price": 68.0},
    "eggs": {"id": "prod_eggs_001", "name": "Farm Fresh Eggs (12 pcs)", "price": 89.0},
    "bread": {"id": "prod_bread_001", "name": "Britannia 100% Whole Wheat Bread", "price": 42.0},
    "coke": {"id": "prod_coke_001", "name": "Coca-Cola 750ml", "price": 45.0},
    "water": {"id": "prod_water_001", "name": "Bisleri Mineral Water 1L", "price": 20.0},
}

def haversine(lat1, lon1, lat2, lon2):
    R = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi/2)**2 + math.cos(phi1)*math.cos(phi2)*math.sin(dlambda/2)**2
    return 2 * R * math.asin(math.sqrt(a))


class MockAdapter(BaseAdapter):
    """
    Mock adapter for development and testing.
    Simulates realistic Blinkit behavior with fake Delhi stores.
    """

    def __init__(self, out_of_stock_stores: list = None):
        # By default, store_003 is out of stock for most products
        self.out_of_stock_stores = out_of_stock_stores or ["store_003"]
        # Simulate ~10% error rate
        self._error_rate = 0.05

    async def check(self, lat: float, lon: float, product_query: str, product_id: str = None) -> CheckResult:
        # Simulate network delay
        await asyncio.sleep(random.uniform(0.1, 0.4))

        # Simulate occasional errors
        if random.random() < self._error_rate:
            return CheckResult(
                status=BlockStatus.ERROR,
                error_message="Simulated network timeout",
                retryable=True
            )

        # Find matching product
        query_lower = product_query.lower().strip()
        matched_product = None
        for key, prod in PRODUCTS.items():
            if key in query_lower or query_lower in prod["name"].lower():
                matched_product = prod
                break
        if not matched_product:
            matched_product = {"id": "prod_generic_001", "name": product_query, "price": 50.0}

        # Find which store serves this point
        serving_store = None
        for store in MOCK_STORES:
            dist = haversine(lat, lon, store["lat"], store["lon"])
            if dist <= store["radius"]:
                serving_store = store
                break

        if not serving_store:
            return CheckResult(status=BlockStatus.NOT_SERVICEABLE)

        if serving_store["id"] in self.out_of_stock_stores:
            return CheckResult(
                status=BlockStatus.OUT_OF_STOCK,
                store_id=serving_store["id"],
                store_name=serving_store["name"],
                product_name=matched_product["name"],
                product_id=matched_product["id"],
            )

        return CheckResult(
            status=BlockStatus.IN_STOCK,
            store_id=serving_store["id"],
            store_name=serving_store["name"],
            product_name=matched_product["name"],
            product_id=matched_product["id"],
            price=matched_product["price"],
            delivery_time_min=random.randint(10, 25),
        )
