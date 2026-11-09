import aiosqlite
import json
import os
from typing import Optional, List
from pathlib import Path

DB_PATH = os.environ.get("DB_PATH", "blinkit_scanner.db")

CREATE_TABLES = """
CREATE TABLE IF NOT EXISTS scans (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    product_query TEXT NOT NULL,
    product_id TEXT,
    home_lat REAL NOT NULL,
    home_lon REAL NOT NULL,
    block_km REAL NOT NULL,
    radius_km REAL NOT NULL,
    mode TEXT NOT NULL DEFAULT 'first_hit',
    total_blocks INTEGER DEFAULT 0,
    done_blocks INTEGER DEFAULT 0,
    in_stock_count INTEGER DEFAULT 0,
    error_count INTEGER DEFAULT 0,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS blocks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_id TEXT NOT NULL,
    idx INTEGER NOT NULL,
    center_lat REAL NOT NULL,
    center_lon REAL NOT NULL,
    dist_km REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'QUEUED',
    store_id TEXT,
    price REAL,
    error TEXT,
    checked_at TEXT,
    FOREIGN KEY (scan_id) REFERENCES scans(id)
);

CREATE TABLE IF NOT EXISTS stores (
    store_id TEXT PRIMARY KEY,
    name TEXT,
    centroid_lat REAL NOT NULL,
    centroid_lon REAL NOT NULL,
    best_lat REAL NOT NULL,
    best_lon REAL NOT NULL,
    sample_count INTEGER DEFAULT 1,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS store_stock (
    store_id TEXT NOT NULL,
    product_id TEXT NOT NULL,
    in_stock INTEGER NOT NULL,
    price REAL,
    checked_at TEXT NOT NULL,
    PRIMARY KEY (store_id, product_id),
    FOREIGN KEY (store_id) REFERENCES stores(store_id)
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_blocks_scan_idx ON blocks(scan_id, idx);
CREATE INDEX IF NOT EXISTS idx_stores_last_seen ON stores(last_seen);
"""

async def get_db() -> aiosqlite.Connection:
    db = await aiosqlite.connect(DB_PATH)
    db.row_factory = aiosqlite.Row
    await db.execute("PRAGMA journal_mode=WAL")
    await db.execute("PRAGMA foreign_keys=ON")
    return db

async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.executescript(CREATE_TABLES)
        await db.commit()

async def create_scan(scan_id: str, data: dict) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """INSERT INTO scans (id, created_at, status, product_query, product_id,
               home_lat, home_lon, block_km, radius_km, mode, total_blocks, done_blocks)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)""",
            (scan_id, data["created_at"], "pending", data["product_query"],
             data.get("product_id"), data["home_lat"], data["home_lon"],
             data["block_km"], data["radius_km"], data["mode"], data["total_blocks"])
        )
        await db.commit()

async def insert_blocks(scan_id: str, blocks: list) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.executemany(
            """INSERT INTO blocks (scan_id, idx, center_lat, center_lon, dist_km, status)
               VALUES (?, ?, ?, ?, ?, 'QUEUED')""",
            [(scan_id, b["idx"], b["center_lat"], b["center_lon"], b["dist_km"]) for b in blocks]
        )
        await db.commit()

async def update_block(scan_id: str, idx: int, update: dict) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        fields = ", ".join(f"{k} = ?" for k in update.keys())
        values = list(update.values()) + [scan_id, idx]
        await db.execute(f"UPDATE blocks SET {fields} WHERE scan_id = ? AND idx = ?", values)
        await db.commit()

async def update_scan(scan_id: str, update: dict) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        fields = ", ".join(f"{k} = ?" for k in update.keys())
        values = list(update.values()) + [scan_id]
        await db.execute(f"UPDATE scans SET {fields} WHERE id = ?", values)
        await db.commit()

async def get_scan(scan_id: str) -> Optional[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM scans WHERE id = ?", (scan_id,)) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None

async def get_scan_blocks(scan_id: str) -> list:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM blocks WHERE scan_id = ? ORDER BY idx", (scan_id,)) as cur:
            return [dict(r) for r in await cur.fetchall()]

async def get_pending_blocks(scan_id: str) -> list:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM blocks WHERE scan_id = ? AND status = 'QUEUED' ORDER BY idx",
            (scan_id,)
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]

async def upsert_store(store_id: str, data: dict) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT * FROM stores WHERE store_id = ?", (store_id,)) as cur:
            existing = await cur.fetchone()
        if existing:
            existing = dict(existing)
            new_count = existing["sample_count"] + 1
            new_clat = (existing["centroid_lat"] * existing["sample_count"] + data["center_lat"]) / new_count
            new_clon = (existing["centroid_lon"] * existing["sample_count"] + data["center_lon"]) / new_count
            await db.execute(
                """UPDATE stores SET centroid_lat=?, centroid_lon=?, sample_count=?, last_seen=?, name=?
                   WHERE store_id=?""",
                (new_clat, new_clon, new_count, data["now"], data.get("name", existing["name"]), store_id)
            )
        else:
            await db.execute(
                """INSERT INTO stores (store_id, name, centroid_lat, centroid_lon, best_lat, best_lon,
                   sample_count, first_seen, last_seen) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)""",
                (store_id, data.get("name"), data["center_lat"], data["center_lon"],
                 data["center_lat"], data["center_lon"], data["now"], data["now"])
            )
        await db.commit()

async def update_store_best_point(store_id: str, lat: float, lon: float) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE stores SET best_lat=?, best_lon=? WHERE store_id=?", (lat, lon, store_id))
        await db.commit()

async def upsert_store_stock(store_id: str, product_id: str, in_stock: bool, price: Optional[float], now: str) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """INSERT OR REPLACE INTO store_stock (store_id, product_id, in_stock, price, checked_at)
               VALUES (?, ?, ?, ?, ?)""",
            (store_id, product_id, 1 if in_stock else 0, price, now)
        )
        await db.commit()

async def get_all_stores() -> list:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM stores ORDER BY last_seen DESC") as cur:
            return [dict(r) for r in await cur.fetchall()]

async def get_scan_history(limit: int = 20) -> list:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM scans ORDER BY created_at DESC LIMIT ?", (limit,)
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]
