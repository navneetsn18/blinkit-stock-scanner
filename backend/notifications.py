"""
Telegram Notification Service for Blinkit Stock Scanner.
Sends free instant notifications when tracked products come back in stock.
"""

import logging
import httpx
from config import settings

logger = logging.getLogger(__name__)


async def send_telegram_alert(
    product_name: str,
    store_name: str,
    dist_km: float,
    lat: float,
    lon: float,
    price: float = None,
    bot_token: str = None,
    chat_id: str = None,
) -> bool:
    """
    Send an instant stock alert to the user's Telegram chat.
    Uses custom bot_token/chat_id if provided, otherwise falls back to .env settings.
    """
    token = bot_token or settings.telegram_bot_token
    cid = chat_id or settings.telegram_chat_id

    if not token or not cid:
        logger.debug("Telegram notifications disabled: token or chat_id not provided")
        return False

    gmaps_url = f"https://www.google.com/maps/search/?api=1&query={lat},{lon}"
    price_str = f" for *₹{price:.2f}*" if price else ""

    text = (
        f"🚨 *STOCK ALERT: Product Found!*\n\n"
        f"📦 *Product:* {product_name}\n"
        f"🏬 *Store:* {store_name}\n"
        f"📍 *Distance:* {dist_km:.1f} km from home\n"
        f"💰 *Price:*{price_str}\n"
        f"📌 *Coordinates:* `{lat:.6f}, {lon:.6f}`\n\n"
        f"[🗺️ Open in Google Maps]({gmaps_url})"
    )

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": cid,
        "text": text,
        "parse_mode": "Markdown",
        "disable_web_page_preview": False,
    }

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(url, json=payload)
            if resp.status_code == 200:
                logger.info("Telegram notification sent successfully to %s", cid)
                return True
            else:
                logger.error("Failed to send Telegram message: %s %s", resp.status_code, resp.text)
                return False
    except Exception as e:
        logger.error("Error dispatching Telegram alert: %s", e)
        return False


async def test_telegram_connection(bot_token: str = None, chat_id: str = None) -> dict:
    """Test Telegram bot connection and chat_id."""
    token = bot_token or settings.telegram_bot_token
    cid = chat_id or settings.telegram_chat_id

    if not token:
        return {"ok": False, "error": "TELEGRAM_BOT_TOKEN not provided"}
    if not cid:
        return {"ok": False, "error": "TELEGRAM_CHAT_ID not provided"}

    success = await send_telegram_alert(
        product_name="Test Product (Blinkit Stock Scanner)",
        store_name="Test Store",
        dist_km=1.2,
        lat=28.5676,
        lon=77.2432,
        price=99.0,
        bot_token=token,
        chat_id=cid,
    )
    return {"ok": success}

