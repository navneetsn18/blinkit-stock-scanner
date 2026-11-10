# Blinkit Stock Scanner 🛒

> Automatically scan dark stores in expanding rings around your location to find where out-of-stock products are available.

A complete personal tool implementing **all phases** of the Product Requirements Document (PRD v1.0).

---

## ⚡ Quick Start

From the project root:
```bash
cd /Users/navneetsn18/Downloads/blinkit
bash run.sh
```

Then open **http://127.0.0.1:8000** in your browser.

*(Or run directly via Python):*
```bash
cd backend
.venv/bin/python3 -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```

---

## 💻 Headless CLI Mode (Phase 1)

You can run scans directly in your terminal without opening a browser:

```bash
cd backend

# Search by product name (stops at first hit)
.venv/bin/python3 cli.py --product "milk" --lat 28.5676 --lon 77.2432 --mode first_hit

# Scan for specific Blinkit Product ID across 5km radius (find all options)
.venv/bin/python3 cli.py --product "566368" --lat 28.6431 --lon 77.0476 --radius 5.0 --mode find_all
```

---

## 🏗️ Architecture & Completed Phases

### **Phase 0 & Phase 2: Real Blinkit Adapter**
- Extracted endpoints and session patterns directly from real network traffic (`https://blinkit.com/v1/layout/product/{product_id}`).
- Uses `curl_cffi` Chrome TLS impersonation (`impersonate="chrome"`) to bypass bot challenge gates.
- Coordinates injected dynamically into headers and session cookies (`gr_1_lat`, `gr_1_lon`, `lat`, `lon`).
- Maps responses into four distinct states: `IN_STOCK`, `OUT_OF_STOCK`, `NOT_SERVICEABLE`, `ERROR`.
- Extracts `merchant_id` (dark store ID), `inventory`, `price`, `mrp`, and product name.

### **Phase 1: Core Engine**
- `geo.py`: Pure math Haversine distance and outward spiral grid generator.
- `rate_limiter.py`: Token-bucket rate limiter with jitter and circuit breaker (3-strike auto-cooldown).
- `MockAdapter`: Simulated Delhi dark stores with realistic zones for offline development.

### **Phase 3: Backend & Persistence**
- `database.py`: Zero-external-dependency SQLite persistence using Python standard library `sqlite3` + `asyncio.to_thread`.
- Stores scan runs, block outcomes, dark store centroids, and stock records.
- Crash recovery: resume interrupted scans seamlessly.
- Server-Sent Events (SSE) native streaming via FastAPI `StreamingResponse`.

### **Phase 4: Mobile-First Interactive Map UI**
- Leaflet.js with dark-mode OpenStreetMap tiles.
- Click to set home pin 🏠 with real-time radius circle rendering.
- **📐 Mark Search Area Tool**: Click and drag directly on the map to define custom rectangular search zones; automatically divided into small scanning chunks.
- Live block pulse animations (green = in stock, red = not found / out of stock, gold = scanning).
- Ranked results list with product name, distance, price, and one-click **Google Maps navigation links**.

### **Phase 5: Cache, Watch Mode & Telegram Alerts**
- **FR9 Fast Rescan**: Checks known dark stores' centroids first before running the full block grid (finishes in seconds).
- **FR10 Watch Mode**: Continuous periodic monitoring (default 20 min) over known store pins.
- **Telegram Bot Alerts**: Dispatches instant Markdown alerts with Google Maps links when stock appears.
- **History Modal**: Replays past scans with a single click.

### **Phase 6: Hardening & Testing**
- Structured `.env` configuration with sanitized loading across root and backend directories.
- 18 comprehensive unit and integration tests passing (`python3 -m unittest discover tests`).
- Circuit breaker auto-pauses when repeated 403/429 responses are encountered.

---

## ⚙️ Configuration (`.env`)

```ini
# --- Home Location ---
DEFAULT_LAT=28.6431676
DEFAULT_LON=77.0476425
DEFAULT_RADIUS_KM=5.0
DEFAULT_BLOCK_KM=1.5

# --- Real Blinkit Settings ---
BLINKIT_BASE_URL=https://blinkit.com
BLINKIT_AUTH_TOKEN=your_token_here
BLINKIT_SESSION_COOKIE=your_cookie_here
USE_MOCK_ADAPTER=false

# --- Telegram Notifications (Optional) ---
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=

# --- Rate Limiting ---
MAX_REQUESTS_PER_MINUTE=20
MIN_DELAY_SECONDS=1.5
MAX_DELAY_SECONDS=3.0
```

---

## 🧪 Running Tests

```bash
cd backend
.venv/bin/python3 -m unittest discover tests
```
*(Runs geo bounds tests, MockAdapter, circuit breaker transitions, store centroid clustering, and Blinkit contract parser).*
