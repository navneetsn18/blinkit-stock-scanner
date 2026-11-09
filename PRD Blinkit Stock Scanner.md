# PRD: Blinkit Stock Scanner

*Product Requirements Document, v1.0. Author: Navneet. Budget: ₹0. Scope: personal use.*

---

## 1. Summary

Blinkit shows a product as available or unavailable based on the delivery location you set, because each location maps to the nearest dark store. When a product is out of stock at your store, you have to change the location by hand, again and again, to find a store that has it.

This app automates that. You pick your location on a map, enter a product, and press **Start**. The app divides the area around you into blocks, checks each block in order from nearest to farthest, and shows live which blocks and which dark stores have the product. At the end you get a ranked list of places you can go to, each with a Google Maps link.

**Goal in one line:** tell me the nearest place where I can set my delivery pin and get this product, without me changing locations manually.

## 2. Problem and goals

### Problem

- The product is out of stock at the home dark store.
- Trying nearby pin codes by hand is slow and misses places.
- Pin codes are a poor proxy; Blinkit serves areas by dark-store zones, not pin codes.

### Goals

1. Check many locations around a point automatically, nearest first.
2. Show progress live on a map.
3. Group results by dark store, so one store is not counted ten times.
4. Rank in-stock locations by real distance from home.
5. Run entirely free, on a laptop, with free tools.
6. Be gentle on Blinkit's servers and survive blocking, errors and restarts.

### Non-goals (v1)

- Placing orders automatically.
- Anything multi-user, public, or commercial.
- Supporting other apps (Zepto, Instamart). The design allows it later through an adapter, but v1 is Blinkit only.
- A native mobile app. A web page that also opens on the phone is enough.

## 3. Users and key scenarios

**User:** one person (Navneet), technical, in Delhi NCR, on a laptop and Android phone.

| # | Scenario | Expected result |
| --- | --- | --- |
| S1 | Product is gone at home. Set pin, enter product, press Start. | Blocks light up outward from home; first in-stock hit appears within about a minute. |
| S2 | Want every option, not just the first. | "Find all" mode finishes the radius and lists all in-stock stores. |
| S3 | Scan again tomorrow. | Cached stores are checked first, so results arrive in seconds. |
| S4 | Product not found anywhere. | App says so clearly and offers to watch and notify when it appears. |
| S5 | Blinkit blocks or rate-limits. | Scan pauses, backs off, and tells me. It never hammers. |

## 4. Critical assumptions and honest constraints

A reliable design starts with what is unknown. These are the risks to validate first.

1. **Blinkit's API is not public.** Its endpoints, headers and response shape can change at any time. I could not verify them, so **Phase 0 is a discovery step**: capture a real search request in Chrome DevTools (Network tab) and record it. Everything Blinkit-specific lives in one replaceable module (the adapter), so a change breaks one file, not the app.
2. **Location is probably sent as lat/lon** with each request (headers or parameters). This is the core assumption of the whole app. Phase 0 confirms it.
3. **The response may or may not include a store/merchant ID.** If it does, store grouping is exact. If not, the app falls back to grouping by identical product price, stock count and delivery-time signals, which is less reliable. Phase 0 settles this.
4. **A session or token may be required.** If so, it is copied from your own logged-in browser into a local `.env` file. It is never committed to git or shared.
5. **Terms of service.** Automated access may be against Blinkit's terms. This tool is for personal, low-volume use only, and the design deliberately limits request rate. Treat this as a risk you accept.
6. **A browser page cannot call Blinkit directly** because of CORS. This forces a small local backend, which is also the right design for rate limiting and caching.
7. **Serviceability is not the same as stock.** A location can be outside every store's zone. The adapter must tell these apart: "not serviceable", "serviceable, product out of stock" and "serviceable, product in stock".

## 5. Product requirements

### 5.1 Functional requirements

**FR1: Map and location**

- Interactive map (Leaflet, OpenStreetMap tiles).
- Set home location by clicking, dragging a pin, searching a place name, or "use my current location" (browser geolocation).
- Show the home pin and scan radius circle.

**FR2: Scan settings**

- Product query (text).
- Block size: 1.0, 1.5 (default), 2.0 km.
- Max radius: 3, 5 (default), 8, 12 km.
- Mode: *Stop at first hit* or *Find all*.
- Optional: exact product matching rule (see FR5).

**FR3: Grid generation**

- Divide the area into square blocks centered on home, clipped to the circle.
- Each block has a center point (lat/lon); the check is done at that point.
- Use a hex or square grid with spacing of at most the block size. Square is the default for simplicity.

**FR4: Scan order**

- Order blocks by distance from home (ring by ring, a spiral outward). Nearest are checked first.
- Ties inside a ring are broken by angle so movement looks continuous.

**FR5: Availability check** For each block center, the adapter returns one of:

- `IN_STOCK` (with store ID, price, name)
- `OUT_OF_STOCK` (serviceable but unavailable)
- `NOT_SERVICEABLE`
- `ERROR` (with reason and whether retryable)

Product matching: normalize the query and the returned product names (lowercase, trim, remove extra spaces); match on a name-contains rule, with an optional manual pick. If several products match, show them and let me choose one product ID for the rest of the scan.

**FR6: Live visualization**

- The block being checked pulses.
- Colors: green = in stock, red = out of stock, grey = not serviceable, orange = error, light blue = queued.
- A progress bar with count, elapsed time and estimated remaining time.
- Start, Pause, Resume, Stop controls.

**FR7: Store discovery and grouping**

- Every response carrying a store ID adds the block to that store's group.
- A store's approximate location is the centroid of all block centers that returned it.
- Show each discovered store as a marker with status (in stock, out, unknown) and distance from home.
- Persist stores in a local database.

**FR8: Results panel**

- Distinct stores that have the product, sorted by distance from home.
- For each: distance, price, a recommended "pin point" (the in-stock block center closest to home), and an **Open in Google Maps** link (`https://www.google.com/maps/search/?api=1&query=LAT,LON`).
- A copyable coordinate so I can search it in Blinkit's address box.

**FR9: Fast rescan using the store cache**

- On a new scan, first check one point per known store (its best known center), then run the full grid only if asked or if the cache is older than a set age (default 7 days).
- Store entries expire so closed or moved stores disappear.

**FR10: Watch mode**

- Repeat a scan at an interval (default 20 minutes) over the already-known store points only.
- Notify through a free Telegram bot when the product appears anywhere.

**FR11: History**

- Save each scan: settings, time, results. Show the last 20.

### 5.2 Non-functional requirements

| Area | Requirement |
| --- | --- |
| Cost | ₹0. Only free tools and running locally. |
| Politeness | Max 1 to 2 concurrent requests, a 1.5 to 3 second randomized delay between requests, hard cap of 30 requests per minute. |
| Reliability | Retries with exponential backoff and jitter; a circuit breaker that pauses the scan on repeated 403/429 responses; scans resume after a crash. |
| Performance | Full 5 km scan at 1.5 km blocks (about 35 blocks) finishes in under 3 minutes; cached rescan under 30 seconds. |
| Observability | Structured logs, a debug panel in the UI showing each request outcome. |
| Security | Tokens only in `.env`, never logged, never sent to the browser. Server binds to `127.0.0.1` by default. |
| Maintainability | Blinkit logic isolated in one adapter behind an interface; unit tests with recorded fixtures. |
| Compatibility | Latest Chrome and Android Chrome. |

## 6. Recommended free tech stack

| Layer | Choice | Why |
| --- | --- | --- |
| Map | Leaflet + OpenStreetMap tiles | Free, no API key, light. |
| Place search | Nominatim (OSM), 1 request per second max | Free geocoding; respect its usage policy and send a proper User-Agent. |
| Frontend | Plain HTML/JS or React via Vite | Plain JS is enough for v1; React if you prefer components. |
| Backend | Python 3 + FastAPI + `httpx` (async) | Fast to build, strong async HTTP, auto-generated API docs. Node + Fastify is an equal alternative; pick the one you know better. |
| Live updates | Server-Sent Events (SSE) | Simpler than WebSockets for one-way progress. |
| Database | SQLite | Zero setup, a single file, enough for this scale. |
| Geo math | Own Haversine function (no library needed) | Fewer dependencies. |
| Notifications | Telegram Bot API | Free, easy HTTP calls. |
| Phone access | Same Wi-Fi via laptop's local IP, or Cloudflare Tunnel (free) | No hosting cost. |
| Optional hosting | Keep it local. Free cloud tiers can sleep or block scraping-like traffic. | Avoids cost and surprises. |

Why local and not cloud: your own home IP and browser session look like a normal user, the cost is zero, and a cloud datacenter IP is much more likely to be blocked.

## 7. Architecture

```
Browser (map UI)  <--SSE/HTTP-->  Local backend (FastAPI)
                                    |-- Scan Orchestrator
                                    |-- Grid Service
                                    |-- Rate Limiter + Circuit Breaker
                                    |-- Store Registry (clustering)
                                    |-- SQLite
                                    '-- Provider Adapter (Blinkit)  -->  Blinkit
```

### Components

**Frontend** Renders the map, controls, live block colors, results panel. Subscribes to a scan's event stream. Holds no secrets and calls only the local backend.

**Scan Orchestrator** Owns the lifecycle of a scan: creates the plan, runs a worker loop over blocks, records outcomes, emits events, handles pause, resume and stop. State is saved after every block, so a crash resumes where it left off.

**Grid Service** Pure functions: from (home, block size, radius) produce ordered block centers. Fully unit-testable.

**Provider Adapter (interface)**

```
check(lat, lon, product_query, product_id?) -> CheckResult
```

Only this module knows Blinkit's URLs, headers, and JSON shape. A `MockAdapter` returns fake but realistic data for development. Adding another service later means writing another adapter.

**Rate Limiter and Circuit Breaker** A token-bucket limiter enforces the request cap. The breaker has three states: closed (normal), open (paused after, say, 3 consecutive 403/429 or captcha-like responses, with a cooldown starting at 5 minutes and doubling), half-open (one trial request).

**Store Registry** Groups results by store ID, computes centroids, keeps first-seen and last-seen times, and answers "which known stores should be checked first".

**SQLite** Persistence for scans, block results, stores, settings.

## 8. Data model

```
scans(id, created_at, status, product_query, product_id, home_lat, home_lon,
      block_km, radius_km, mode, total_blocks, done_blocks, finished_at)

blocks(id, scan_id, idx, center_lat, center_lon, dist_km,
       status, store_id, price, error, checked_at)
       -- status: QUEUED | IN_STOCK | OUT_OF_STOCK | NOT_SERVICEABLE | ERROR

stores(store_id PRIMARY KEY, name, centroid_lat, centroid_lon, best_lat, best_lon,
       sample_count, first_seen, last_seen)

store_stock(store_id, product_id, in_stock, price, checked_at)

settings(key, value)
```

Indexes: `blocks(scan_id, idx)`, `stores(last_seen)`.

## 9. API design

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/api/scans` | Create a scan (body: home, product, block\_km, radius\_km, mode) and start it. Returns scan ID. |
| GET | `/api/scans/{id}` | Current state and results. |
| GET | `/api/scans/{id}/events` | SSE stream of progress events. |
| POST | `/api/scans/{id}/pause` | Pause. |
| POST | `/api/scans/{id}/resume` | Resume. |
| POST | `/api/scans/{id}/stop` | Stop. |
| GET | `/api/stores` | Known stores with last status. |
| POST | `/api/watch` | Start or stop watch mode. |
| GET | `/api/health` | Liveness and breaker state. |

SSE event types: `plan` (all blocks), `block_start`, `block_result`, `store_found`, `paused`, `breaker_open`, `done`, `error`.

## 10. Core algorithms

### 10.1 Grid generation

1. Convert block size to degrees: `dlat = block_km / 111.0`; `dlon = block_km / (111.0 * cos(home_lat))`.
2. Generate offsets `i, j` from `-n` to `n`, where `n = ceil(radius_km / block_km)`.
3. Block center = `(home_lat + i*dlat, home_lon + j*dlon)`.
4. Keep blocks whose Haversine distance from home is at most `radius_km`.
5. Sort by distance, then by angle. The home block comes first.

### 10.2 Why spacing equals about 1.5 km

A dark store typically serves a zone of a few kilometres, but zone sizes are not published. Spacing of 1.5 km means almost any store zone contains at least one sample point. If scans seem to miss stores you know exist, reduce block size to 1.0 km. This is a tunable, not a guarantee.

### 10.3 Scan loop

```
for block in ordered_blocks:
    if paused: wait
    if breaker open: wait cooldown
    acquire rate-limit token + random jitter
    result = adapter.check(block.center, product)
    save block result; update store registry
    emit events
    if mode == first_hit and result is IN_STOCK: finish
```

### 10.4 Smart skipping (optimization)

If the same store ID already appeared in a neighbouring block and its stock state is known, the scan can skip a neighbouring block that is entirely inside that store's observed footprint. Because zones are irregular and unknown, v1 does not skip blocks on a guess. It only skips in cached rescans, where stores are already known.

### 10.5 Store clustering

- Primary key: the store or merchant ID from the response.
- Centroid = mean of all block centers where the store was returned.
- `best_point` = the in-stock block center nearest to home. This is the pin to use in Blinkit.
- Fallback when no ID exists: cluster adjacent blocks with identical (product price, delivery time estimate, stock quantity); label the cluster "Store A, B, C" and mark it "approximate".

### 10.6 Retry policy

- Network error, 5xx: retry up to 3 times, delays 2 s, 4 s, 8 s plus random jitter.
- 429 or 403: do not retry immediately; trip the breaker counter.
- Malformed or unexpected JSON: mark the block `ERROR`, log the raw response (with secrets removed), do not crash. If more than 30% of results are malformed, stop and tell me the adapter probably needs updating.

## 11. UI specification (mobile-first)

- **Top bar:** place search, "my location" button.
- **Map area:** takes most of the screen. Home pin, radius circle, colored blocks, store markers.
- **Bottom sheet (phone) or side panel (laptop):**
  - product field, block size, radius, mode
  - Start / Pause / Stop
  - progress bar, counters (checked, in stock, errors), time remaining
  - results list (ranked), each with Navigate and Copy coordinates
  - a Debug tab with the request log
- **States:** idle, running, paused, rate-limited (with countdown), finished with results, finished with none, error.
- **Empty result message:** "Not found within X km. Enable watch mode to be notified."

## 12. Build plan (phases, all free)

### Phase 0: Discovery (about 1 hour)

1. Open blinkit.com in Chrome, set a location, open DevTools, Network tab, filter Fetch/XHR.
2. Search for your product. Find the search request.
3. Right-click it, **Copy as cURL**. Remove tokens before sharing it with me.
4. Change the location, search again, and compare: which header or parameter changed? Does the response show a store or merchant ID?
5. Record: URL, method, headers needed, how "in stock" appears, how "not serviceable" appears.

**Exit criteria:** you can reproduce a search for two different lat/lon values from a terminal with `curl` and get different results.

### Phase 1: Core engine (CLI, no UI)

1. Set up the project, virtual environment, `.env`.
2. Implement Grid Service with unit tests (known distances, ring order, circle clipping).
3. Implement `MockAdapter`.
4. Implement the scan loop with rate limiting, printing results to the terminal.

**Exit criteria:** a mock scan of a 5 km radius prints ordered results correctly.

### Phase 2: Real Blinkit adapter

1. Write `BlinkitAdapter` from your Phase 0 findings.
2. Map responses into the four result states.
3. Add retries, circuit breaker, and fixture-based tests from saved real responses.
4. Run a tiny real scan (5 points) and verify manually against the app.

**Exit criteria:** results from 5 real points match what the Blinkit app shows at those spots.

### Phase 3: Backend and persistence

1. Add SQLite tables and the Store Registry.
2. Add the FastAPI endpoints and the SSE stream.
3. Add pause, resume, stop, and crash recovery.

**Exit criteria:** killing and restarting the server mid-scan resumes the scan.

### Phase 4: Map UI

1. Leaflet map, pin placement, place search, radius circle.
2. Draw blocks from the `plan` event; color them from `block_result` events.
3. Controls, progress, results list, Google Maps links.
4. Responsive layout, test on your phone.

**Exit criteria:** the full flow in scenario S1 works on laptop and phone.

### Phase 5: Cache, watch mode, alerts

1. Cached rescan (one point per known store first).
2. Watch mode with interval and Telegram notifications (create a bot with @BotFather, free).
3. Scan history.

**Exit criteria:** scenario S3 and S4 work; a Telegram message arrives when stock appears.

### Phase 6: Hardening

- Review logs for leaked secrets.
- Tune delays and the request cap.
- Write a short README: how to refresh the token, how to update the adapter, how to run.

## 13. Testing strategy

- **Unit:** grid math, ordering, Haversine, clustering, retry timing, product-name matching.
- **Contract tests:** run the adapter against saved real responses (fixtures), including "out of stock", "not serviceable", "in stock" and a malformed one. When Blinkit changes its format, these fail first and point at the adapter.
- **Integration:** full scan against `MockAdapter` with injected failures (timeouts, 429, malformed JSON).
- **Manual:** compare 5 to 10 scanned points with the real Blinkit app.
- **Acceptance:** each scenario S1 to S5 passes.

## 14. Risks and mitigations

| Risk | Likelihood | Impact | Mitigation |
| --- | --- | --- | --- |
| Blinkit changes its API | High over time | App stops working | Adapter isolation, fixtures, clear error message. |
| IP blocked or rate-limited | Medium | Scan stalls | Low rate, jitter, breaker, cooldown, small grid, cached rescans. |
| Token expires | High | Auth errors | Detect 401, show "refresh token" message, easy `.env` update. |
| No store ID in response | Medium | Weaker grouping | Fallback clustering, marked approximate. |
| Location not read from lat/lon | Low to medium | Core idea needs rework | Phase 0 checks this before any building. |
| Terms-of-service violation | Medium | Account action | Personal use, low volume, no ordering automation, use at your own risk. |
| Stock changes while scanning | Medium | Stale result | Show checked-at time; re-verify the chosen store before travelling. |
| Product matching picks the wrong item | Medium | Wrong result | Show matched product names and let me confirm. |

## 15. Success metrics

- Time to first in-stock result: under 2 minutes in a typical scan.
- Accuracy: at least 90% of in-stock results match the Blinkit app when checked manually.
- Zero rate-limit blocks in normal use.
- Cached rescan: under 30 seconds.
- Total cost: ₹0.

## 16. Out of scope for later

- Other quick-commerce providers via new adapters.
- Auto-selecting the best store by travel time using a free routing service (OSRM public server, with fair use).
- Multiple products at once.
- Installable phone app (PWA).

## 17. Open questions

1. What exactly does the search request look like (Phase 0)?
2. Does the response include a store or merchant ID?
3. Is a login token required, and how long does it last?
4. Backend language: Python (recommended) or Node?
5. Which product are we targeting first, so I can use it for test fixtures?

## 18. Immediate next step

Do Phase 0 and paste the cURL (token removed) plus one sample response for an in-stock and an out-of-stock location. With that, I can write the real adapter, the full backend, and the map UI. If you want to start before that, Phases 1, 3 and 4 can be built now against the mock adapter.
