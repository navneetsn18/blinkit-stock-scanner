#!/usr/bin/env python3
"""
CLI Scanner for Blinkit Stock Scanner (Phase 1 & Phase 2).
Runs a scan directly from terminal with ordered results, live progress,
resolved product name, and Google Maps navigation links.

Usage:
  python cli.py --product "566368"
  python cli.py --product "milk" --mode find_all
"""

import argparse
import asyncio
import os
import sys
import time

from config import settings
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


def is_mock_enabled() -> bool:
    env_val = os.environ.get("USE_MOCK_ADAPTER")
    if env_val is not None:
        return env_val.lower() == "true"
    return settings.use_mock_adapter


def get_adapter():
    if is_mock_enabled():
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
    adapter_label = "MOCK (Fake Delhi test stores)" if is_mock_enabled() else "REAL BLINKIT API"

    print(f"\n{BOLD}{CYAN}🛒 BLINKIT STOCK SCANNER — CLI RUNNER{RESET}")
    print(f"{DIM}────────────────────────────────────────────────────────────{RESET}")
    print(f"Target Input:   {BOLD}{product}{RESET}")
    print(f"Home Pin:       {home_lat:.6f}, {home_lon:.6f} {DIM}(from .env DEFAULT_LAT/LON){RESET}")
    print(f"Radius / Block: {radius_km} km radius | {block_km} km blocks | Mode: {mode}")
    print(f"Active Adapter: {BOLD}{adapter_label}{RESET}")
    print(f"{DIM}────────────────────────────────────────────────────────────{RESET}\n")

    blocks = generate_grid(home_lat, home_lon, block_km, radius_km)
    total_blocks = len(blocks)
    print(f"📐 Generated {BOLD}{total_blocks}{RESET} sampling blocks in spiral order outward from home.\n")

    start_time = time.time()
    in_stock_hits = []
    seen_stores = set()
    resolved_product_name = None

    for idx, b in enumerate(blocks, 1):
        dist = b["dist_km"]
        sys.stdout.write(f"\rChecking block {idx}/{total_blocks} (dist: {dist:.2f} km)... ")
        sys.stdout.flush()

        await limiter.acquire()
        res = await adapter.check(b["center_lat"], b["center_lon"], product)

        # Capture and display the resolved product name as soon as it's returned
        if res.product_name and not resolved_product_name:
            resolved_product_name = res.product_name
            sys.stdout.write(f"\r📦 Product identified: {BOLD}{CYAN}{resolved_product_name}{RESET}\n")

        display_name = res.product_name or resolved_product_name or product

        if res.status == BlockStatus.IN_STOCK:
            price_str = f" | ₹{res.price:.2f}" if res.price else ""
            sys.stdout.write(f"\r[{idx}/{total_blocks}] {GREEN}✔ IN STOCK{RESET} at {BOLD}{res.store_name or res.store_id}{RESET} (dist: {dist:.1f} km{price_str}) — {BOLD}{CYAN}{display_name}{RESET}\n")
            if res.store_id not in seen_stores:
                seen_stores.add(res.store_id)
                in_stock_hits.append({
                    "store_id": res.store_id,
                    "store_name": res.store_name,
                    "dist_km": dist,
                    "lat": b["center_lat"],
                    "lon": b["center_lon"],
                    "price": res.price,
                    "product_name": display_name,
                })
            if mode == ScanMode.FIRST_HIT.value:
                print(f"\n{YELLOW}⚡ First-hit mode: Stopping scan after finding available stock.{RESET}")
                break
        elif res.status == BlockStatus.OUT_OF_STOCK:
            price_str = f" | ₹{res.price:.2f}" if res.price else ""
            sys.stdout.write(f"\r[{idx}/{total_blocks}] {RED}✘ NOT FOUND / OUT OF STOCK{RESET} at {res.store_name or res.store_id} (dist: {dist:.1f} km{price_str}) — {display_name}\n")
        elif res.status == BlockStatus.NOT_SERVICEABLE:
            sys.stdout.write(f"\r[{idx}/{total_blocks}] {RED}✘ NOT SERVICEABLE{RESET} at ({b['center_lat']:.4f}, {b['center_lon']:.4f}) (dist: {dist:.1f} km) — {display_name}\n")
        elif res.status == BlockStatus.ERROR:
            sys.stdout.write(f"\r[{idx}/{total_blocks}] {YELLOW}⚠ RESTRICTED / ERROR{RESET}: {res.error_message} ({dist:.1f} km)\n")

    elapsed = time.time() - start_time
    print(f"\n{BOLD}════════════════════════════════════════════════════════════{RESET}")
    print(f"{BOLD}SCAN COMPLETE in {elapsed:.1f}s{RESET}")
    if resolved_product_name:
        print(f"Product: {BOLD}{CYAN}{resolved_product_name}{RESET}")
    print(f"{BOLD}════════════════════════════════════════════════════════════{RESET}\n")

    if not in_stock_hits:
        prod_title = resolved_product_name or product
        print(f"{RED}No dark stores found with '{prod_title}' in stock within {radius_km} km.{RESET}")
        return

    in_stock_hits.sort(key=lambda s: s["dist_km"])

    print(f"{GREEN}{BOLD}Found {len(in_stock_hits)} available store(s) ranked by distance from home:{RESET}\n")
    for rank, hit in enumerate(in_stock_hits, 1):
        gmaps_url = f"https://www.google.com/maps/search/?api=1&query={hit['lat']},{hit['lon']}"
        print(f"{BOLD}#{rank} {hit['store_name'] or hit['store_id']}{RESET}")
        print(f"   Product:    {CYAN}{hit['product_name']}{RESET}")
        print(f"   Distance:   {CYAN}{hit['dist_km']:.2f} km{RESET}")
        if hit["price"]:
            print(f"   Price:      {GREEN}₹{hit['price']:.2f}{RESET}")
        print(f"   Pin Coords: {hit['lat']:.6f}, {hit['lon']:.6f}")
        print(f"   Navigate:   {BLUE}{gmaps_url}{RESET}")
        print()


def main():
    parser = argparse.ArgumentParser(description="Blinkit Stock Scanner CLI")
    parser.add_argument("--product", "-p", default="566368", help="Product name or Product ID (default: 566368)")
    parser.add_argument("--lat", type=float, default=settings.default_lat, help=f"Home latitude (default: {settings.default_lat})")
    parser.add_argument("--lon", type=float, default=settings.default_lon, help=f"Home longitude (default: {settings.default_lon})")
    parser.add_argument("--radius", "-r", type=float, default=settings.default_radius_km, help=f"Scan radius in km (default: {settings.default_radius_km})")
    parser.add_argument("--block", "-b", type=float, default=settings.default_block_km, help=f"Block size in km (default: {settings.default_block_km})")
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
