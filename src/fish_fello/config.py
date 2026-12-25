"""Load project settings from the environment.

Why a separate config file?
- One place to read model names, file paths, and API keys.
- Notebooks and later FastAPI can import the same settings.
- We never print the raw API key, so it does not leak into traces or screenshots.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

# config.py lives at: project/src/fish_fello/config.py
# parents[0] = fish_fello, [1] = src, [2] = project root
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
DEMO_DATA_DIR = DATA_DIR / "demo"
KNOWLEDGE_DIR = DATA_DIR / "knowledge"

INVENTORY_PATH = DEMO_DATA_DIR / "inventory.json"
ORDERS_PATH = DEMO_DATA_DIR / "orders.json"

# Load .env from the project root, even if the notebook working directory differs.
load_dotenv(PROJECT_ROOT / ".env")

# Names match the student's .env file. MODEL_API_KEY holds the Gemini key.
MODEL_API_KEY = os.getenv("MODEL_API_KEY", "")
PRIMARY_MODEL = os.getenv("FISH_FELLO_PRIMARY_MODEL", "gemini-3.1-flash-lite")
FALLBACK_MODEL = os.getenv("FISH_FELLO_FALLBACK_MODEL", "gemini-2.0-flash-lite")


DATABASE_URL = os.getenv("DATABASE_URL", "")
STAFF_API_KEY = os.getenv("STAFF_API_KEY", "")
SUPABASE_URL = os.getenv("SUPABASE_URL", "")
SUPABASE_SERVICE_KEY = os.getenv("SUPABASE_SERVICE_KEY", "")


LANGSMITH_TRACING = os.getenv("LANGSMITH_TRACING", "false").strip().lower() == "true"
LANGSMITH_API_KEY = os.getenv("LANGSMITH_API_KEY", "")
LANGSMITH_PROJECT = os.getenv("LANGSMITH_PROJECT", "fish-fello-assistant")


VAPID_PUBLIC_KEY = os.getenv("VAPID_PUBLIC_KEY", "")
VAPID_PRIVATE_KEY = os.getenv("VAPID_PRIVATE_KEY", "")
VAPID_CLAIM_EMAIL = os.getenv("VAPID_CLAIM_EMAIL", "")


def langsmith_tracing_enabled() -> bool:
    """Tracing is opt-in and requires a key; never log or print that key."""
    return LANGSMITH_TRACING and bool(LANGSMITH_API_KEY.strip())


def has_model_api_key() -> bool:
    """True when a Gemini key is present. Does not return the key itself."""
    return bool(MODEL_API_KEY.strip())

def has_staff_api_key() -> bool:
    """True when a staff key is configured. Does not return the key itself."""
    return bool(STAFF_API_KEY.strip())


def masked_model_api_key() -> str:
    """Safe string for debugging: shows only that a key exists, not the value."""
    key = MODEL_API_KEY.strip()
    if not key:
        return "(missing)"
    if len(key) < 8:
        return "(set, short)"
    return f"(set, ends with ...{key[-4:]})"

