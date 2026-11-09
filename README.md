# Blinkit Stock Scanner 🛒

> Find the nearest dark store that has your product in stock — automatically.

A personal tool that divides the area around your location into a grid, checks each block against Blinkit's availability, and shows live results on a map. Built with Python + FastAPI backend and a plain HTML/Leaflet frontend.

---

## Quick Start

### 1. Setup

```bash
cd backend
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Configure

```bash
cp ../.env.example .env
# Edit .env — set USE_MOCK_ADAPTER=true for development
```

### 3. Run

```bash
# From the backend/ directory, with venv active:
USE_MOCK_ADAPTER=true uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```

Open http://127.0.0.1:8000 in Chrome.

---

## Usage

1. **Click the map** or **search a place** to set your home location.
2. Enter a **product name** (e.g. "milk", "eggs").
3. Choose block size, radius, and mode.
4. Press **▶ Start Scan**.
5. Watch blocks color up — green = in stock, red = out of stock.
6. The **Results** tab shows stores ranked by distance, each with a Google Maps link.

---

## Phase 0: Real Blinkit API Discovery

The app ships with a `MockAdapter` (fake Delhi stores). To use the real Blinkit API:

1. Open [blinkit.com](https://blinkit.com) in Chrome, set a location.
2. Open **DevTools → Network tab**, filter by **Fetch/XHR**.
3. Search for a product. Find the search request.
4. Right-click → **Copy as cURL**. Remove your auth token before saving.
5. Find: URL, method, required headers, how lat/lon is sent.
6. Compare two locations and confirm different results.
7. Fill in `backend/adapters/blinkit_adapter.py` with the findings.
8. Set `USE_MOCK_ADAPTER=false` in `.env` and add your token.

**Key things to discover:**
- Is lat/lon in headers or query params?
- Does the response include a `store_id` or `merchant_id`?
- Is a login session/token required? How long does it last?

---

## Architecture

```
Browser (Leaflet map UI)
  ↕ HTTP + Server-Sent Events (SSE)
Local FastAPI Backend (127.0.0.1:8000)
  ├── Scan Orchestrator    (lifecycle, pause/resume/stop, crash recovery)
  ├── Grid Service         (generate block centers in a spiral outward)
  ├── Rate Limiter         (token bucket + circuit breaker)
  ├── Store Registry       (grouping by store ID, centroids, best pin)
  ├── SQLite               (scans, blocks, stores, history)
  └── Provider Adapter ──► Blinkit API (or MockAdapter for dev)
```

## File Structure

```
blinkit/
├── .env.example          ← copy to .env, fill in tokens
├── .gitignore
├── README.md
├── frontend/
│   ├── index.html        ← full UI (map, panel, results)
│   ├── style.css         ← dark theme, mobile-first
│   └── app.js            ← Leaflet map + SSE client + controls
└── backend/
    ├── main.py           ← FastAPI app, routes
    ├── config.py         ← settings from .env
    ├── models.py         ← Pydantic models
    ├── geo.py            ← Haversine, grid generation
    ├── database.py       ← SQLite async CRUD
    ├── orchestrator.py   ← scan lifecycle, event emitter
    ├── rate_limiter.py   ← token bucket + circuit breaker
    ├── store_registry.py ← store grouping and centroids
    ├── adapters/
    │   ├── base.py           ← abstract adapter interface
    │   ├── mock_adapter.py   ← fake Delhi stores (dev/test)
    │   └── blinkit_adapter.py ← real API (fill in after Phase 0)
    ├── tests/
    │   └── test_geo.py    ← unit tests for grid math
    └── requirements.txt
```

---

## API Reference

| Method | Path | Purpose |
|--------|------|---------|
| POST | `/api/scans` | Create and start a scan |
| GET | `/api/scans/{id}` | Scan state + results |
| GET | `/api/scans/{id}/events` | SSE stream |
| POST | `/api/scans/{id}/pause` | Pause |
| POST | `/api/scans/{id}/resume` | Resume |
| POST | `/api/scans/{id}/stop` | Stop |
| GET | `/api/stores` | Known stores |
| GET | `/api/history` | Last 20 scans |
| GET | `/api/health` | Liveness + circuit breaker state |

---

## Rate Limiting

The scanner is intentionally gentle:
- **1–2 concurrent requests** max
- **1.5–3 second randomized delay** between requests
- **Hard cap: 30 requests/minute**
- **Circuit breaker**: auto-pauses on 3+ consecutive 429/403 errors, with exponential cooldown starting at 5 minutes

---

## Phases Remaining

- **Phase 2**: Fill in `blinkit_adapter.py` after Phase 0 API discovery
- **Phase 5**: Watch mode (repeat scan at interval) + Telegram notifications
- **Phase 6**: Hardening, README for token refresh

---

## Important Notes

- Tokens go in `.env` only — never logged, never sent to the browser.
- The server binds to `127.0.0.1` by default (not exposed to the network).
- This is personal, low-volume use only. See PRD §4 for terms-of-service risk.
- Results show `checked_at` timestamps — re-verify before travelling to a store.

