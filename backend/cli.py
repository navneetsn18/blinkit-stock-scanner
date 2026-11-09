#!/usr/bin/env python3
"""
CLI Scanner for Blinkit Stock Scanner (Phase 1).
Runs a scan directly from terminal with ordered results, live progress,
and Google Maps navigation links.

Usage:
  python cli.py --product "milk" --lat 28.5676 --lon 77.2432 --radius 5.0 --block 1.5 --mode find_all
  python cli.py --product "bread" --mode first_hit
"""

import argparse
import asyncio
import os
import sys
import time

from geo import generate_grid, haversine
from models import BlockStatus, ScanMode
from rate_limiter import RateLimiter


# Terminal styling
GREEN = "\033[92m"
RED = "\033[91m"
YELLOW = "\033[93m"
BLUE = "\033[94m"
CYAN = "\033[96m"
BOLD = "\033[1m"
DIM = "\033[2m"
RESET = "\033[0m"


def get_adapter():
    use_mock = os.environ.get("USE_MOCK_ADAPTER", "true").lower() == "true"
    if use_mock:
        from adapters.mock_adapter import MockAdapter
        return MockAdapter()
    else:
        from adapters.blinkit_adapter import BlinkitAdapter
        return BlinkitAdapter()


async def run_cli_scan(
    product: str,
    home_lat: float,
    home_lon: float,
    radius_km: float,
    block_km: float,
    mode: str,
):
    adapter = get_adapter()
    limiter = RateLimiter()

    print(f"\n{BOLD}{CYAN}🛒 BLINKIT STOCK SCANNER — CLI RUNNER{RESET}")
    print(f"{DIM}────────────────────────────────────────────{RESET}")
    print(f"Product:    {BOLD}{product}{RESET}")
    print(f"Home Pin:   {home_lat:.4f}, {home_lon:.4f}")
    print(f"Radius:     {radius_km} km | Block: {block_km} km | Mode: {mode}")
    print(f"Adapter:    {'MOCK (Delhi test stores)' if os.environ.get('USE_MOCK_ADAPTER', 'true').lower() == 'true' else 'REAL BLINKIT'}")
    print(f"{DIM}────────────────────────────────────────────{RESET}\n")

    blocks = generate_grid(home_lat, home_lon, block_km, radius_km)
    total_blocks = len(blocks)
    print(f"📐 Generated {BOLD}{total_blocks}{RESET} sampling blocks arranged in spiral outward from home.\n")

    start_time = time.time()
    in_stock_hits = []
    seen_stores = set()

    for idx, b in enumerate(blocks, 1):
        # Progress indication
        dist = b["dist_km"]
        sys.stdout.write(f"\rChecking block {idx}/{total_blocks} (dist: {dist:.2f} km)... ")
        sys.stdout.flush()

        await limiter.acquire()
        res = await adapter.check(b["center_lat"], b["center_lon"], product)

        if res.status == BlockStatus.IN_STOCK:
            sys.stdout.write(f"\r[{idx}/{total_blocks}] {GREEN}✔ IN STOCK{RESET} at {BOLD}{res.store_name or res.store_id}{RESET} (dist: {dist:.1f} km, price: ₹{res.price})\n")
            if res.store_id not in seen_stores:
                seen_stores.add(res.store_id)
                in_stock_hits.append({
                    "store_id": res.store_id,
                    "store_name": res.store_name,
                    "dist_km": dist,
                    "lat": b["center_lat"],
                    "lon": b["center_lon"],
                    "price": res.price,
                    "product_name": res.product_name,
                })
            if mode == ScanMode.FIRST_HIT.value:
                print(f"\n{YELLOW}⚡ First-hit mode: Stopping search after finding in-stock location.{RESET}")
                break
        elif res.status == BlockStatus.OUT_OF_STOCK:
            sys.stdout.write(f"\r[{idx}/{total_blocks}] {RED}✘ OUT OF STOCK{RESET} at {res.store_name or res.store_id} ({dist:.1f} km)\n")
        elif res.status == BlockStatus.NOT_SERVICEABLE:
            # Keep line clean unless verbose
            pass
        elif res.status == BlockStatus.ERROR:
            sys.stdout.write(f"\r[{idx}/{total_blocks}] {YELLOW}⚠ ERROR{RESET}: {res.error_message} ({dist:.1f} km)\n")

    elapsed = time.time() - start_time
    print(f"\n\n{BOLD}════════════════════════════════════════════{RESET}")
    print(f"{BOLD}SCAN COMPLETE in {elapsed:.1f}s{RESET}")
    print(f"{BOLD}════════════════════════════════════════════{RESET}\n")

    if not in_stock_hits:
        print(f"{RED}No stores found with '{product}' in stock within {radius_km} km.{RESET}")
        return

    in_stock_hits.sort(key=lambda s: s["dist_km"])

    print(f"{GREEN}{BOLD}Found {len(in_stock_hits)} available store(s) ranked by distance from home:{RESET}\n")
    for rank, hit in enumerate(in_stock_hits, 1):
        gmaps_url = f"https://www.google.com/maps/search/?api=1&query={hit['lat']},{hit['lon']}"
        print(f"{BOLD}#{rank} {hit['store_name'] or hit['store_id']}{RESET}")
        print(f"   Distance:   {CYAN}{hit['dist_km']:.2f} km{RESET}")
        if hit["price"]:
            print(f"   Price:      {GREEN}₹{hit['price']:.2f}{RESET}")
        print(f"   Pin Coords: {hit['lat']:.6f}, {hit['lon']:.6f}")
        print(f"   Navigate:   {BLUE}{gmaps_url}{RESET}")
        print()


def main():
    parser = argparse.ArgumentParser(description="Blinkit Stock Scanner CLI")
    parser.add_argument("--product", "-p", required=True, help="Product query name (e.g. 'milk', 'eggs')")
    parser.add_argument("--lat", type=float, default=28.5676, help="Home latitude (default: Lajpat Nagar, Delhi)")
    parser.add_argument("--lon", type=float, default=77.2432, help="Home longitude (default: Lajpat Nagar, Delhi)")
    parser.add_argument("--radius", "-r", type=float, default=5.0, help="Scan radius in km (default: 5.0)")
    parser.add_argument("--block", "-b", type=float, default=1.5, help="Block size in km (default: 1.5)")
    parser.add_argument("--mode", "-m", choices=["first_hit", "find_all"], default="first_hit", help="Scan mode")

    args = parser.parse_args()

    asyncio.run(run_cli_scan(
        product=args.product,
        home_lat=args.lat,
        home_lon=args.lon,
        radius_km=args.radius,
        block_km=args.block,
        mode=args.mode,
    ))


if __name__ == "__main__":
    main()

