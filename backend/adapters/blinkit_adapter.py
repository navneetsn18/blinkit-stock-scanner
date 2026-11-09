"""
Real Blinkit Adapter — Phase 2.

IMPORTANT: This adapter requires Phase 0 (API discovery) to work.
Run Phase 0 first:
  1. Open blinkit.com in Chrome, set a location, open DevTools Network tab.
  2. Search for a product, capture the request.
  3. Right-click -> Copy as cURL, paste into .env after removing your auth token.
  4. Fill in BLINKIT_AUTH_TOKEN and BLINKIT_SESSION_COOKIE in .env.

Until Phase 0 is done, this adapter raises NotImplementedError.
The app uses MockAdapter by default (set USE_MOCK_ADAPTER=true in .env).
"""

import httpx
import json
import logging
from typing import Optional
from models import CheckResult, BlockStatus
from adapters.base import BaseAdapter
from config import settings

logger = logging.getLogger(__name__)

# --- Phase 0 findings go here ---
# Replace these placeholders after capturing real API calls.
SEARCH_URL = "https://blinkit.com/prn/x/prid/566368"  # TODO: verify in Phase 0
SERVICEABILITY_URL = "https://blinkit.com/v1/layout/product/566368"  # TODO: verify


def _build_headers(lat: float, lon: float) -> dict:
    """
    Build request headers for Blinkit API.
    TODO (Phase 0): Fill in actual required headers.
    The location is typically sent as lat/lon in a header or query param.
    """
    return {
        "Authorization": f"Bearer {settings.blinkit_auth_token}",
        "Cookie": settings.blinkit_session_cookie,
        # TODO: add exact headers from Phase 0 capture
        # e.g. "lat": str(lat), "lon": str(lon), "app_version": settings.blinkit_app_version
        "User-Agent": "Mozilla/5.0 (compatible; BlinkitStockScanner/1.0; personal use)",
        "Accept": "application/json",
    }


def _parse_response(data: dict, product_query: str) -> CheckResult:
    """
    Parse Blinkit API response into CheckResult.
    TODO (Phase 0): Fill in actual response field names.
    """
    # TODO: implement once real response shape is known from Phase 0
    # Example structure (to be verified):
    # {
    #   "products": [...],
    #   "store_id": "...",
    #   "serviceable": true/false
    # }
    raise NotImplementedError(
        "BlinkitAdapter._parse_response is not implemented. "
        "Complete Phase 0 (API discovery) first. See adapters/blinkit_adapter.py"
    )


class BlinkitAdapter(BaseAdapter):
    """
    Real Blinkit API adapter.
    Requires .env to have valid BLINKIT_AUTH_TOKEN and BLINKIT_SESSION_COOKIE.
    """

    def __init__(self):
        if not settings.blinkit_auth_token:
            logger.warning(
                "BLINKIT_AUTH_TOKEN is not set in .env. "
                "Calls to BlinkitAdapter.check() will return error until configured."
            )
        self._client = httpx.AsyncClient(timeout=10.0)

    async def check(self, lat: float, lon: float, product_query: str, product_id: str = None) -> CheckResult:
        if not settings.blinkit_auth_token:
            return CheckResult(
                status=BlockStatus.ERROR,
                error_message="BLINKIT_AUTH_TOKEN is empty in .env. Complete Phase 0 discovery and set credentials in .env",
                retryable=False
            )
        headers = _build_headers(lat, lon)
        params = {
            "search_key": product_query,
            # TODO: add lat/lon params from Phase 0
        }
        try:
            response = await self._client.get(SEARCH_URL, headers=headers, params=params)
            if response.status_code == 429 or response.status_code == 403:
                return CheckResult(
                    status=BlockStatus.ERROR,
                    error_message=f"Rate limited ({response.status_code})",
                    retryable=False
                )
            if response.status_code >= 500:
                return CheckResult(
                    status=BlockStatus.ERROR,
                    error_message=f"Server error ({response.status_code})",
                    retryable=True
                )
            response.raise_for_status()
            return _parse_response(response.json(), product_query)
        except httpx.TimeoutException:
            return CheckResult(status=BlockStatus.ERROR, error_message="Request timed out", retryable=True)
        except httpx.RequestError as e:
            return CheckResult(status=BlockStatus.ERROR, error_message=str(e), retryable=True)
        except NotImplementedError:
            raise
        except Exception as e:
            logger.error("Unexpected error in BlinkitAdapter.check: %s", e)
            return CheckResult(status=BlockStatus.ERROR, error_message=str(e), retryable=False)

    async def close(self):
        await self._client.aclose()
