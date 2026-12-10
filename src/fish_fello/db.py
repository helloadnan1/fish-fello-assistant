"""Shared Postgres connection (Supabase)."""
from __future__ import annotations

from contextlib import contextmanager

import psycopg2
import psycopg2.extras

from fish_fello.config import DATABASE_URL


@contextmanager
def get_cursor(*, commit: bool = False):
    """Yield a dict-row cursor on its own short-lived connection."""
    conn = psycopg2.connect(DATABASE_URL)
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            yield cur
        if commit:
            conn.commit()
    finally:
        conn.close()