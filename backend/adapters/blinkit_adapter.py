"""
Real Blinkit API Adapter (Phase 2).
Uses browser TLS impersonation (curl_cffi) or httpx with DevTools-captured headers
to check product stock and dark store identity at given lat/lon coordinates.
"""

import asyncio
import json
import logging
import uuid
from typing import Optional

from models import CheckResult, BlockStatus
from adapters.base import BaseAdapter
from config import settings

logger = logging.getLogger(__name__)

# Try importing curl_cffi for Cloudflare TLS fingerprint bypass
try:
    from curl_cffi import requests as cffi_requests, CurlOpt
    HAS_CURL_CFFI = True
except ImportError:
    HAS_CURL_CFFI = False
    CurlOpt = None
    import httpx


class BlinkitAdapter(BaseAdapter):
    """
    Blinkit API Adapter.
    Automatically establishes a live Chrome TLS session with Blinkit's endpoints,
    manages Cloudflare session cookies automatically (zero manual setup needed),
    and injects per-block lat/lon coordinates into both headers and cookie jar.
    """

    def __init__(
        self,
        base_url: Optional[str] = None,
        auth_token: Optional[str] = None,
        session_cookie: Optional[str] = None,
        device_id: Optional[str] = None,
        session_uuid: Optional[str] = None,
    ):
        self.base_url = (base_url or settings.blinkit_base_url).rstrip("/")
        self.auth_token = auth_token if auth_token is not None else settings.blinkit_auth_token
        self.session_cookie = session_cookie if session_cookie is not None else settings.blinkit_session_cookie
        self.device_id = (device_id if device_id else settings.blinkit_device_id) or uuid.uuid4().hex[:16]
        self.session_uuid = (session_uuid if session_uuid else settings.blinkit_session_uuid) or str(uuid.uuid4())
        self._session = None
        if HAS_CURL_CFFI:
            self._init_cffi_session()
        else:
            self._client = httpx.AsyncClient(timeout=15.0)
        logger.info("BlinkitAdapter initialized (curl_cffi=%s, auto_session=True)", HAS_CURL_CFFI)

    def _init_cffi_session(self):
        # Force IPv4 resolution (IPRESOLVE = 1) to avoid stalled IPv6 Happy Eyeballs timeouts
        curl_opts = {CurlOpt.IPRESOLVE: 1} if CurlOpt is not None else None
        self._session = cffi_requests.Session(impersonate="chrome", curl_options=curl_opts)
        # Seed optional user-provided cookies into the session jar (if any), while
        # keeping the jar active so Blinkit's __cf_bm / _cfuvid cookies auto-update.
        if self.session_cookie:
            for part in self.session_cookie.split(";"):
                part = part.strip()
                if "=" in part:
                    k, v = part.split("=", 1)
                    self._session.cookies.set(k.strip(), v.strip(), domain="blinkit.com")

    def _reset_auto_session(self, lat: float, lon: float):
        """Rotate device/session identifiers and recreate TLS session if challenged."""
        self.device_id = uuid.uuid4().hex[:16]
        self.session_uuid = str(uuid.uuid4())
        if HAS_CURL_CFFI:
            self._init_cffi_session()
            self._sync_location_cookies(lat, lon)

    def _sync_location_cookies(self, lat: float, lon: float):
        if HAS_CURL_CFFI and self._session is not None:
            self._session.cookies.set("gr_1_lat", f"{lat:.6f}", domain="blinkit.com")
            self._session.cookies.set("gr_1_lon", f"{lon:.6f}", domain="blinkit.com")

    def _build_headers(self, lat: float, lon: float, product_id: Optional[str] = None) -> dict:
        referer = f"{self.base_url}/prn/x/prid/{product_id}" if product_id else f"{self.base_url}/"

        headers = {
            "accept": "*/*",
            "accept-language": "en-GB,en-US;q=0.9,en;q=0.8",
            "access_token": self.auth_token or "null",
            "app_client": "consumer_web",
            "app_version": settings.blinkit_app_version,
            "content-type": "application/json",
            "device_id": self.device_id,
            "lat": f"{lat:.6f}",
            "lon": f"{lon:.6f}",
            "origin": self.base_url,
            "referer": referer,
            "rn_bundle_version": settings.blinkit_rn_bundle_version,
            "session_uuid": self.session_uuid,
            "web_app_version": settings.blinkit_web_app_version,
        }
        if not HAS_CURL_CFFI:
            headers["user-agent"] = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            cookie = self.session_cookie or ""
            if "gr_1_lat=" in cookie:
                import re
                cookie = re.sub(r"gr_1_lat=[^;]+", f"gr_1_lat={lat:.6f}", cookie)
                cookie = re.sub(r"gr_1_lon=[^;]+", f"gr_1_lon={lon:.6f}", cookie)
            elif cookie:
                cookie = f"gr_1_lat={lat:.6f}; gr_1_lon={lon:.6f}; " + cookie
            else:
                cookie = f"gr_1_lat={lat:.6f}; gr_1_lon={lon:.6f};"
            headers["cookie"] = cookie
        return headers

    async def check(
        self,
        lat: float,
        lon: float,
        product_query: str,
        product_id: Optional[str] = None
    ) -> CheckResult:
        # Detect if product_query is actually a numeric product ID
        target_product_id = product_id
        if not target_product_id and product_query.isdigit():
            target_product_id = product_query

        self._sync_location_cookies(lat, lon)
        headers = self._build_headers(lat, lon, target_product_id)

        try:
            if target_product_id:
                url = f"{self.base_url}/v1/layout/product/{target_product_id}"
                data, status_code = await self._send_post(url, headers)
                if status_code == 403:
                    # Auto-refresh session once on Cloudflare 403
                    logger.info("Got 403 from Blinkit; refreshing auto-session and retrying once")
                    self._reset_auto_session(lat, lon)
                    headers = self._build_headers(lat, lon, target_product_id)
                    data, status_code = await self._send_post(url, headers)
            else:
                url = f"{self.base_url}/v1/layout/search?q={product_query}"
                data, status_code = await self._send_post(url, headers)
                if status_code == 403:
                    self._reset_auto_session(lat, lon)
                    headers = self._build_headers(lat, lon, target_product_id)
                    data, status_code = await self._send_post(url, headers)
                if status_code != 200 or not data:
                    fallback_url = f"{self.base_url}/v1/search?q={product_query}"
                    data, status_code = await self._send_get(fallback_url, headers)

            if status_code in (403, 429):
                return CheckResult(
                    status=BlockStatus.ERROR,
                    error_message=f"Blinkit access restricted ({status_code}) — Rate limited or Cloudflare challenge",
                    retryable=False
                )
            if status_code >= 500:
                return CheckResult(
                    status=BlockStatus.ERROR,
                    error_message=f"Blinkit server error ({status_code})",
                    retryable=True
                )
            if status_code != 200 or not data:
                return CheckResult(
                    status=BlockStatus.NOT_SERVICEABLE,
                    error_message=f"Service unavailable at this location (HTTP {status_code})"
                )

            return self._parse_product_response(data, product_query, target_product_id)

        except Exception as e:
            logger.error("BlinkitAdapter check error at (%.4f, %.4f): %s", lat, lon, e)
            return CheckResult(
                status=BlockStatus.ERROR,
                error_message=str(e),
                retryable=True
            )

    async def _send_post(self, url: str, headers: dict) -> tuple:
        if HAS_CURL_CFFI:
            def _req():
                resp = self._session.post(url, headers=headers, data=b"", timeout=15)
                try:
                    return resp.json(), resp.status_code
                except Exception:
                    return None, resp.status_code
            return await asyncio.to_thread(_req)
        else:
            resp = await self._client.post(url, headers=headers, content=b"")
            try:
                return resp.json(), resp.status_code
            except Exception:
                return None, resp.status_code

    async def _send_get(self, url: str, headers: dict) -> tuple:
        if HAS_CURL_CFFI:
            def _req():
                resp = self._session.get(url, headers=headers, timeout=15)
                try:
                    return resp.json(), resp.status_code
                except Exception:
                    return None, resp.status_code
            return await asyncio.to_thread(_req)
        else:
            resp = await self._client.get(url, headers=headers)
            try:
                return resp.json(), resp.status_code
            except Exception:
                return None, resp.status_code

    def _parse_product_response(self, data: dict, query: str, product_id: Optional[str]) -> CheckResult:
        """Parse Blinkit layout JSON response."""
        response_obj = data.get("response", {})
        if not response_obj:
            return CheckResult(status=BlockStatus.NOT_SERVICEABLE)

        snippets = response_obj.get("snippets", [])

        # 1. Extract merchant ID & merchant type
        merchant_id = None
        merchant_type = None

        for s in snippets:
            s_data = s.get("data", {})
            if s_data.get("merchant_type"):
                merchant_type = str(s_data["merchant_type"]).lower()
            if s_data.get("merchant_id"):
                merchant_id = str(s_data["merchant_id"])
            common = s.get("tracking", {}).get("common_attributes", {})
            if common.get("merchant_id") and not merchant_id:
                merchant_id = str(common["merchant_id"])
            imp = s.get("tracking", {}).get("impression_map", {})
            if imp.get("merchant_type") and not merchant_type:
                merchant_type = str(imp["merchant_type"]).lower()
            if merchant_id and merchant_type:
                break

        # 2. Extract Product Name (from snippet title first, then SEO)
        product_name = None
        for s in snippets:
            t = s.get("tracking", {}).get("widget_meta", {}).get("child_widget_title")
            if t:
                product_name = t
                break
        seo = response_obj.get("tracking", {}).get("le_meta", {}).get("custom_data", {}).get("seo", {})
        if not product_name:
            product_name = seo.get("product_name") or query

        # 3. Extract Add to Cart (ATC) Strip & Stock signals
        atc_data = None
        for s in snippets:
            if s.get("widget_type") == "product_atc_strip" or s.get("tracking", {}).get("widget_meta", {}).get("widget_name") == "product_atc_strip":
                atc_data = s.get("data", {})
                break

        if not atc_data:
            for s in snippets:
                d = s.get("data", {})
                if "is_sold_out" in d or "product_state" in d:
                    atc_data = d
                    break

        # Also support product_card snippets from layout search responses
        card_data = None
        if not atc_data:
            for s in snippets:
                if "product_card" in str(s.get("widget_type", "")).lower():
                    card_data = s.get("data", {})
                    break

        is_in_stock = False
        price = seo.get("price")

        if atc_data:
            atc_merchant_type = str(atc_data.get("merchant_type", "")).lower()
            if not atc_merchant_type:
                try:
                    atc_merchant_type = str(
                        atc_data.get("stepper_data_v2", {})
                        .get("increment_actions", {})
                        .get("default", [{}])[0]
                        .get("add_to_cart", {})
                        .get("cart_item", {})
                        .get("merchant_type", "")
                    ).lower()
                except Exception:
                    pass

            if atc_merchant_type:
                merchant_type = atc_merchant_type

            is_sold_out = atc_data.get("is_sold_out")
            product_state = str(atc_data.get("product_state", "")).lower()
            inv = atc_data.get("inventory")

            # Extract price from ATC strip normal_price text if available
            norm_price = atc_data.get("normal_price")
            if isinstance(norm_price, dict) and norm_price.get("text"):
                import re
                clean_p = re.sub(r"[^\d.]", "", norm_price["text"])
                if clean_p:
                    try:
                        price = float(clean_p)
                    except ValueError:
                        pass

            # Availability: Blinkit shows Add to Cart button ONLY when:
            # 1. merchant_type is NOT 'dummy' (dummy merchants show catalog price but NO Add to Cart button)
            # 2. is_sold_out is NOT True
            # 3. product_state == 'available'
            # 4. inventory > 0 if specified
            if merchant_type == "dummy":
                is_in_stock = False
            elif is_sold_out is True:
                is_in_stock = False
            elif product_state in ("back_soon", "sold_out", "out_of_stock", "not_serviceable"):
                is_in_stock = False
            elif product_state == "available" and is_sold_out is False:
                # Real express merchant required for quick delivery orderability
                if merchant_type == "express" or (merchant_type and merchant_type != "dummy"):
                    is_in_stock = True
                else:
                    is_in_stock = False
            elif inv is not None:
                is_in_stock = (inv > 0 and merchant_type != "dummy")

        elif card_data:
            # Handle search listing card
            card_merchant_type = str(card_data.get("merchant_type", "")).lower()
            card_is_sold_out = card_data.get("is_sold_out", False)
            card_state = str(card_data.get("product_state", "")).lower()
            card_inv = card_data.get("inventory")
            card_name = card_data.get("name", {}).get("text") or card_data.get("title", {}).get("text")
            if card_name and not product_name:
                product_name = card_name

            if card_merchant_type == "dummy" or card_is_sold_out or card_state in ("back_soon", "sold_out", "out_of_stock"):
                is_in_stock = False
            elif card_state == "available" or (card_is_sold_out is False and card_inv and card_inv > 0):
                is_in_stock = (card_merchant_type != "dummy")
        else:
            # Fallback to SEO metadata inventory if ATC strip not returned
            seo_inv = seo.get("inventory")
            if seo_inv is not None and merchant_type != "dummy":
                is_in_stock = (seo_inv > 0)

        # Do not use dummy merchant as a valid store ID (to avoid polluting store cache)
        valid_store_id = merchant_id if (merchant_id and merchant_type != "dummy") else None
        store_name = f"Blinkit Store #{merchant_id}" if valid_store_id else "Blinkit Dark Store"

        if is_in_stock:
            return CheckResult(
                status=BlockStatus.IN_STOCK,
                store_id=valid_store_id or "blinkit_store",
                store_name=store_name,
                product_name=product_name,
                product_id=str(product_id) if product_id else None,
                price=float(price) if price else None,
                delivery_time_min=15,
            )
        else:
            return CheckResult(
                status=BlockStatus.OUT_OF_STOCK,
                store_id=valid_store_id or "blinkit_store",
                store_name=store_name,
                product_name=product_name,
                product_id=str(product_id) if product_id else None,
                price=float(price) if price else None,
            )

    async def close(self):
        if HAS_CURL_CFFI and self._session is not None:
            try:
                self._session.close()
            except Exception:
                pass
        elif not HAS_CURL_CFFI and hasattr(self, "_client"):
            await self._client.aclose()
