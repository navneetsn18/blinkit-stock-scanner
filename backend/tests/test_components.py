"""
Integration & Contract tests for Blinkit Stock Scanner (PRD Phase 1, 2, 3, 5).
Uses standard library unittest with zero extra dependencies.
"""

import sys
import os
import unittest
import asyncio

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from models import BlockStatus, CheckResult
from rate_limiter import RateLimiter, BreakerState
from store_registry import StoreRegistry
from adapters.mock_adapter import MockAdapter
from adapters.blinkit_adapter import BlinkitAdapter
from geo import haversine, generate_grid


class TestBlinkitComponents(unittest.TestCase):

    # ── Geo Math ──────────────────────────────────────────────
    def test_haversine(self):
        self.assertEqual(haversine(28.5, 77.2, 28.5, 77.2), 0.0)
        dist = haversine(28.6139, 77.2090, 28.5355, 77.3910)
        self.assertTrue(18 < dist < 23)

    def test_grid_generation(self):
        grid = generate_grid(28.56, 77.21, 1.5, 5.0)
        self.assertLess(grid[0]["dist_km"], 0.01)
        self.assertEqual(len(grid), len(set(b["idx"] for b in grid)))
        for b in grid:
            self.assertLessEqual(b["dist_km"], 5.05)

    # ── MockAdapter ───────────────────────────────────────────
    def test_mock_adapter_serviceable(self):
        async def _run():
            adapter = MockAdapter()
            res = await adapter.check(28.5676, 77.2432, "milk")
            self.assertIn(res.status, (BlockStatus.IN_STOCK, BlockStatus.ERROR))
            if res.status == BlockStatus.IN_STOCK:
                self.assertEqual(res.store_id, "store_001")
                self.assertEqual(res.price, 68.0)
        asyncio.run(_run())

    def test_mock_adapter_out_of_stock(self):
        async def _run():
            adapter = MockAdapter(out_of_stock_stores=["store_003"])
            res = await adapter.check(28.5248, 77.2135, "bread")
            if res.status != BlockStatus.ERROR:
                self.assertEqual(res.status, BlockStatus.OUT_OF_STOCK)
                self.assertEqual(res.store_id, "store_003")
        asyncio.run(_run())

    def test_mock_adapter_not_serviceable(self):
        async def _run():
            adapter = MockAdapter()
            adapter._error_rate = 0.0
            res = await adapter.check(0.0, 0.0, "milk")
            self.assertEqual(res.status, BlockStatus.NOT_SERVICEABLE)
        asyncio.run(_run())

    # ── Circuit Breaker ───────────────────────────────────────
    def test_circuit_breaker_transitions(self):
        limiter = RateLimiter()
        self.assertEqual(limiter.breaker_state, BreakerState.CLOSED)
        limiter.record_failure()
        self.assertEqual(limiter.breaker_state, BreakerState.CLOSED)
        limiter.record_failure()
        self.assertEqual(limiter.breaker_state, BreakerState.CLOSED)
        limiter.record_failure()
        self.assertEqual(limiter.breaker_state, BreakerState.OPEN)
        status = limiter.get_status()
        self.assertEqual(status["state"], BreakerState.OPEN)
        self.assertEqual(status["consecutive_failures"], 3)

    # ── Store Registry ────────────────────────────────────────
    def test_store_registry_centroid(self):
        async def _run():
            home_lat, home_lon = 28.56, 77.21
            reg = StoreRegistry(home_lat, home_lon)
            await reg.record("store_101", "Dark Store South", 28.50, 77.20, False, None, "prod_1", "2026-11-10T00:00:00")
            await reg.record("store_101", "Dark Store South", 28.60, 77.20, True, 50.0, "prod_1", "2026-11-10T00:01:00")
            stores = reg.get_all()
            self.assertEqual(len(stores), 1)
            s = stores[0]
            self.assertEqual(s["store_id"], "store_101")
            self.assertAlmostEqual(s["centroid_lat"], 28.55, places=3)
            self.assertEqual(s["best_lat"], 28.60)
        asyncio.run(_run())

    # ── BlinkitAdapter Contract Tests ─────────────────────────
    def test_blinkit_adapter_parser_in_stock(self):
        adapter = BlinkitAdapter()
        fake_response = {
            "response": {
                "tracking": {
                    "le_meta": {
                        "custom_data": {
                            "seo": {
                                "product_name": "Philips AC0920 Air Purifier",
                                "price": 9499,
                                "inventory": 5
                            }
                        }
                    }
                },
                "snippets": [{"data": {"merchant_id": 42108, "merchant_type": "express", "state": "in_stock"}}]
            }
        }
        res = adapter._parse_product_response(fake_response, "air purifier", "566368")
        self.assertEqual(res.status, BlockStatus.IN_STOCK)
        self.assertEqual(res.store_id, "42108")
        self.assertEqual(res.price, 9499.0)
        self.assertEqual(res.product_name, "Philips AC0920 Air Purifier")

    def test_blinkit_adapter_dummy_merchant_rejected(self):
        """Dummy merchants must be rejected as OUT_OF_STOCK even if marked 'available'."""
        adapter = BlinkitAdapter()
        fake_response = {
            "response": {
                "tracking": {
                    "le_meta": {
                        "custom_data": {
                            "seo": {
                                "product_name": "Philips AC0920 Air Purifier",
                                "price": 9499,
                                "inventory": 18
                            }
                        }
                    }
                },
                "snippets": [
                    {
                        "widget_type": "product_atc_strip",
                        "data": {
                            "merchant_id": 46897,
                            "merchant_type": "dummy",
                            "is_sold_out": False,
                            "product_state": "available",
                            "inventory": 18
                        }
                    }
                ]
            }
        }
        res = adapter._parse_product_response(fake_response, "air purifier", "566368")
        self.assertEqual(res.status, BlockStatus.OUT_OF_STOCK)
        self.assertEqual(res.product_name, "Philips AC0920 Air Purifier")
        # Ensure dummy store ID is not treated as a valid store
        self.assertNotEqual(res.store_id, "46897")

    def test_blinkit_adapter_parser_out_of_stock(self):
        adapter = BlinkitAdapter()
        fake_response = {
            "response": {
                "tracking": {
                    "le_meta": {
                        "custom_data": {
                            "seo": {
                                "product_name": "Philips AC0920 Air Purifier",
                                "price": 9499,
                                "inventory": 0
                            }
                        }
                    }
                },
                "snippets": [{"data": {"merchant_id": 42108, "state": "out_of_stock"}}]
            }
        }
        res = adapter._parse_product_response(fake_response, "air purifier", "566368")
        self.assertEqual(res.status, BlockStatus.OUT_OF_STOCK)
        self.assertEqual(res.store_id, "42108")
        self.assertEqual(res.price, 9499.0)

    def test_blinkit_adapter_parser_not_serviceable(self):
        adapter = BlinkitAdapter()
        res = adapter._parse_product_response({"response": {}}, "milk", None)
        self.assertEqual(res.status, BlockStatus.NOT_SERVICEABLE)

    def test_blinkit_adapter_custom_and_auto_init(self):
        # Empty / auto-session init
        auto_adapter = BlinkitAdapter(auth_token="", session_cookie="", device_id="", session_uuid="")
        self.assertTrue(len(auto_adapter.device_id) > 0)
        self.assertTrue(len(auto_adapter.session_uuid) > 0)
        auto_adapter._sync_location_cookies(28.64, 77.04)
        headers = auto_adapter._build_headers(28.64, 77.04, "561268")
        self.assertEqual(headers["access_token"], "null")
        self.assertEqual(headers["lat"], "28.640000")

        # Explicit user_config init (as called from main.build_adapter)
        from main import build_adapter
        from models import UserConfig
        cfg = UserConfig(
            auth_token="tok_123",
            session_cookie="_cfuvid=abc; gr_1_lat=1.0; gr_1_lon=2.0",
            device_id="dev_xyz",
            session_uuid="uuid_999",
            use_mock_adapter=False,
        )
        built = build_adapter(cfg)
        self.assertIsInstance(built, BlinkitAdapter)
        self.assertEqual(built.auth_token, "tok_123")
        self.assertEqual(built.device_id, "dev_xyz")
        self.assertEqual(built.session_uuid, "uuid_999")


if __name__ == "__main__":
    unittest.main()
