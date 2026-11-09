import sqlite3
import json
import os
import asyncio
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

def _get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn

def _init_db_sync():
    with _get_conn() as conn:
        conn.executescript(CREATE_TABLES)
        conn.commit()

async def init_db():
    await asyncio.to_thread(_init_db_sync)

def _create_scan_sync(scan_id: str, data: dict):
    with _get_conn() as conn:
        conn.execute(
            """INSERT INTO scans (id, created_at, status, product_query, product_id,
               home_lat, home_lon, block_km, radius_km, mode, total_blocks, done_blocks)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)""",
            (scan_id, data["created_at"], "pending", data["product_query"],
             data.get("product_id"), data["home_lat"], data["home_lon"],
             data["block_km"], data["radius_km"], data["mode"], data["total_blocks"])
        )
        conn.commit()

async def create_scan(scan_id: str, data: dict) -> None:
    await asyncio.to_thread(_create_scan_sync, scan_id, data)

def _insert_blocks_sync(scan_id: str, blocks: list):
    with _get_conn() as conn:
        conn.executemany(
            """INSERT INTO blocks (scan_id, idx, center_lat, center_lon, dist_km, status)
               VALUES (?, ?, ?, ?, ?, 'QUEUED')""",
            [(scan_id, b["idx"], b["center_lat"], b["center_lon"], b["dist_km"]) for b in blocks]
        )
        conn.commit()

async def insert_blocks(scan_id: str, blocks: list) -> None:
    await asyncio.to_thread(_insert_blocks_sync, scan_id, blocks)

def _update_block_sync(scan_id: str, idx: int, update: dict):
    with _get_conn() as conn:
        fields = ", ".join(f"{k} = ?" for k in update.keys())
        values = list(update.values()) + [scan_id, idx]
        conn.execute(f"UPDATE blocks SET {fields} WHERE scan_id = ? AND idx = ?", values)
        conn.commit()

async def update_block(scan_id: str, idx: int, update: dict) -> None:
    await asyncio.to_thread(_update_block_sync, scan_id, idx, update)

def _update_scan_sync(scan_id: str, update: dict):
    with _get_conn() as conn:
        fields = ", ".join(f"{k} = ?" for k in update.keys())
        values = list(update.values()) + [scan_id]
        conn.execute(f"UPDATE scans SET {fields} WHERE id = ?", values)
        conn.commit()

async def update_scan(scan_id: str, update: dict) -> None:
    await asyncio.to_thread(_update_scan_sync, scan_id, update)

def _get_scan_sync(scan_id: str) -> Optional[dict]:
    with _get_conn() as conn:
        cur = conn.execute("SELECT * FROM scans WHERE id = ?", (scan_id,))
        row = cur.fetchone()
        return dict(row) if row else None

async def get_scan(scan_id: str) -> Optional[dict]:
    return await asyncio.to_thread(_get_scan_sync, scan_id)

def _get_scan_blocks_sync(scan_id: str) -> list:
    with _get_conn() as conn:
        cur = conn.execute("SELECT * FROM blocks WHERE scan_id = ? ORDER BY idx", (scan_id,))
        return [dict(r) for r in cur.fetchall()]

async def get_scan_blocks(scan_id: str) -> list:
    return await asyncio.to_thread(_get_scan_blocks_sync, scan_id)

def _get_pending_blocks_sync(scan_id: str) -> list:
    with _get_conn() as conn:
        cur = conn.execute(
            "SELECT * FROM blocks WHERE scan_id = ? AND status = 'QUEUED' ORDER BY idx",
            (scan_id,)
        )
        return [dict(r) for r in cur.fetchall()]

async def get_pending_blocks(scan_id: str) -> list:
    return await asyncio.to_thread(_get_pending_blocks_sync, scan_id)

def _upsert_store_sync(store_id: str, data: dict):
    with _get_conn() as conn:
        cur = conn.execute("SELECT * FROM stores WHERE store_id = ?", (store_id,))
        existing = cur.fetchone()
        if existing:
            existing = dict(existing)
            new_count = existing["sample_count"] + 1
            new_clat = (existing["centroid_lat"] * existing["sample_count"] + data["center_lat"]) / new_count
            new_clon = (existing["centroid_lon"] * existing["sample_count"] + data["center_lon"]) / new_count
            conn.execute(
                """UPDATE stores SET centroid_lat=?, centroid_lon=?, sample_count=?, last_seen=?, name=?
                   WHERE store_id=?""",
                (new_clat, new_clon, new_count, data["now"], data.get("name", existing["name"]), store_id)
            )
        else:
            conn.execute(
                """INSERT INTO stores (store_id, name, centroid_lat, centroid_lon, best_lat, best_lon,
                   sample_count, first_seen, last_seen) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)""",
                (store_id, data.get("name"), data["center_lat"], data["center_lon"],
                 data["center_lat"], data["center_lon"], data["now"], data["now"])
            )
        conn.commit()

async def upsert_store(store_id: str, data: dict) -> None:
    await asyncio.to_thread(_upsert_store_sync, store_id, data)

def _update_store_best_point_sync(store_id: str, lat: float, lon: float):
    with _get_conn() as conn:
        conn.execute("UPDATE stores SET best_lat=?, best_lon=? WHERE store_id=?", (lat, lon, store_id))
        conn.commit()

async def update_store_best_point(store_id: str, lat: float, lon: float) -> None:
    await asyncio.to_thread(_update_store_best_point_sync, store_id, lat, lon)

def _upsert_store_stock_sync(store_id: str, product_id: str, in_stock: bool, price: Optional[float], now: str):
    with _get_conn() as conn:
        conn.execute(
            """INSERT OR REPLACE INTO store_stock (store_id, product_id, in_stock, price, checked_at)
               VALUES (?, ?, ?, ?, ?)""",
            (store_id, product_id, 1 if in_stock else 0, price, now)
        )
        conn.commit()

async def upsert_store_stock(store_id: str, product_id: str, in_stock: bool, price: Optional[float], now: str) -> None:
    await asyncio.to_thread(_upsert_store_stock_sync, store_id, product_id, in_stock, price, now)

def _get_all_stores_sync() -> list:
    with _get_conn() as conn:
        cur = conn.execute("SELECT * FROM stores ORDER BY last_seen DESC")
        return [dict(r) for r in cur.fetchall()]

async def get_all_stores() -> list:
    return await asyncio.to_thread(_get_all_stores_sync)

def _get_scan_history_sync(limit: int = 20) -> list:
    with _get_conn() as conn:
        cur = conn.execute("SELECT * FROM scans ORDER BY created_at DESC LIMIT ?", (limit,))
        return [dict(r) for r in cur.fetchall()]

async def get_scan_history(limit: int = 20) -> list:
    return await asyncio.to_thread(_get_scan_history_sync, limit)
