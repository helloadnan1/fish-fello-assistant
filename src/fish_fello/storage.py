"""Supabase Storage helpers for fish photos."""

from __future__ import annotations

import uuid
from typing import Any

from supabase import create_client

from fish_fello.config import SUPABASE_URL, SUPABASE_SERVICE_KEY
from fish_fello.db import get_cursor

BUCKET = "fish-images"
MAX_IMAGES_PER_FISH = 5

_client = None


def _supabase():
    global _client
    if _client is None:
        if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
            raise RuntimeError("Supabase Storage is not configured (missing SUPABASE_URL/SUPABASE_SERVICE_KEY).")
        _client = create_client(SUPABASE_URL, SUPABASE_SERVICE_KEY)
    return _client


def replace_fish_images(fish_id: str, files: list[tuple[bytes, str]]) -> list[str]:
    """Delete this fish's old photos and upload a new set (max 5). Returns the new URLs."""
    if not files:
        raise ValueError("At least one image is required.")
    if len(files) > MAX_IMAGES_PER_FISH:
        raise ValueError(f"Maximum {MAX_IMAGES_PER_FISH} images per fish.")

    client = _supabase()
    bucket = client.storage.from_(BUCKET)

    # Delete old files in storage + old rows in the DB.
    with get_cursor() as cur:
        cur.execute("SELECT image_url FROM stock_item_images WHERE fish_id = %s", (fish_id,))
        old_urls = [row["image_url"] for row in cur.fetchall()]
    old_paths = [url.split(f"/{BUCKET}/")[-1] for url in old_urls if f"/{BUCKET}/" in url]
    if old_paths:
        bucket.remove(old_paths)

    with get_cursor(commit=True) as cur:
        cur.execute("DELETE FROM stock_item_images WHERE fish_id = %s", (fish_id,))

    # Upload new files.
    new_urls: list[str] = []
    with get_cursor(commit=True) as cur:
        for sort_order, (content, content_type) in enumerate(files):
            ext = "jpg" if "jpeg" in content_type or "jpg" in content_type else "png"
            path = f"{fish_id}/{uuid.uuid4().hex}.{ext}"
            bucket.upload(path, content, {"content-type": content_type})
            public_url = bucket.get_public_url(path)
            new_urls.append(public_url)
            cur.execute(
                "INSERT INTO stock_item_images (fish_id, image_url, sort_order) VALUES (%s, %s, %s)",
                (fish_id, public_url, sort_order),
            )
    return new_urls


def get_images_for_fish(fish_id: str) -> list[str]:
    with get_cursor() as cur:
        cur.execute(
            "SELECT image_url FROM stock_item_images WHERE fish_id = %s ORDER BY sort_order",
            (fish_id,),
        )
        return [row["image_url"] for row in cur.fetchall()]


def get_images_for_all_fish() -> dict[str, list[str]]:
    with get_cursor() as cur:
        cur.execute("SELECT fish_id, image_url FROM stock_item_images ORDER BY fish_id, sort_order")
        rows = cur.fetchall()
    result: dict[str, list[str]] = {}
    for row in rows:
        result.setdefault(row["fish_id"], []).append(row["image_url"])
    return result