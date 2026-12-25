"""Small tools that read only the project's data."""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import BaseModel, Field, ValidationError, field_validator

from fish_fello.db import get_cursor
from fish_fello.storage import get_images_for_all_fish
from fish_fello.push import notify_staff_new_order

BD_PHONE_RE = re.compile(r"^01[3-9]\d{8}$")



class InventoryInput(BaseModel):
    fish_id: str | None = Field(default=None, min_length=1)
    query_text: str = ""


class OrderStatusInput(BaseModel):
    order_id: str = Field(min_length=1)


class RequestedItem(BaseModel):
    fish_id: str = Field(min_length=1)
    quantity_kg: float = Field(gt=0)


class PrepareOrderInput(BaseModel):
    items: list[RequestedItem] = Field(min_length=1)
    area: str = Field(min_length=1)
    delivery_charge: float = Field(default=0.0, ge=0)
    customer_name: str = Field(min_length=1)
    customer_phone: str = Field(min_length=1)
    bkash_transaction_id: str = Field(min_length=1)
    customer_note: str = ""

    @field_validator("customer_phone")
    @classmethod
    def phone_must_be_valid_bd_number(cls, value: str) -> str:
        cleaned = value.strip()
        if not BD_PHONE_RE.match(cleaned):
            raise ValueError("Phone must be an 11-digit Bangladeshi number starting with 01 (e.g. 018XXXXXXXX).")
        return cleaned





def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.strip().casefold()).strip("-")
    return slug or "fish"


def _generate_unique_fish_id(banglish_tag: str) -> str:
    base = _slugify(banglish_tag)
    with get_cursor() as cur:
        cur.execute("SELECT fish_id FROM stock_items WHERE fish_id = %s OR fish_id LIKE %s", (base, f"{base}-%"))
        taken = {row["fish_id"] for row in cur.fetchall()}
    if base not in taken:
        return base
    n = 2
    while f"{base}-{n}" in taken:
        n += 1
    return f"{base}-{n}"



def _validate(model: type[BaseModel], values: dict[str, Any]) -> BaseModel:
    try:
        return model.model_validate(values)
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
            for error in exc.errors()
        )
        raise ValueError(f"Invalid tool input: {details}") from exc


_GENERIC_INVENTORY_WORDS = {
    "fish", "fishes", "price", "prices", "rate", "dam", "daam", "দাম", "রেট", "টাকা",
    "stock", "available", "availability", "ase", "ache", "achhe", "aseh", "আছে", "পাওয়া", "যায়",
    "ki", "kiki", "kon", "sob", "shob", "all", "list", "menu", "today", "ajker", "ajke",
    "কী", "কি", "কোন", "সব", "তালিকা", "আজকের", "আজকে",
    "what", "which", "do", "you", "have", "any", "the", "a", "an", "is", "are", "for", "of",
    "koto", "কত", "er", "ta", "gulo", "gulor", "bazarer", "market", "show", "tell", "me",
}

_GENERIC_FISH_WORD_PREFIXES = ("mach", "mas", "maas", "maach", "মাছ")


def _is_general_inventory_query(query_text: str) -> bool:
    """Return True when the query asks for the general fish list rather than a specific fish."""
    tokens = re.findall(r"[a-zA-Z0-9]+|[\u0980-\u09FF]+", query_text.casefold())
    if not tokens:
        return True
    for token in tokens:
        if token in _GENERIC_INVENTORY_WORDS:
            continue
        if any(token.startswith(prefix) for prefix in _GENERIC_FISH_WORD_PREFIXES):
            continue
        return False
    return True


def _matches_fish(item: dict[str, Any], raw_query: str, needle: str) -> bool:
    if item.get("name_bn") and item["name_bn"] in raw_query:
        return True
    if item.get("name_en") and item["name_en"].casefold() in needle:
        return True
    if item["id"].casefold() in needle:
        return True
    return any(
        variant.strip() and variant.casefold() in needle
        for variant in (item.get("name_variants") or [])
    )


def check_inventory(fish_id: str | None = None, query_text: str = "") -> dict[str, Any]:
    args = _validate(InventoryInput, {"fish_id": fish_id, "query_text": query_text})
    with get_cursor() as cur:
        if args.fish_id:
            cur.execute(
                "SELECT fish_id AS id, name_en, name_bn, price_per_kg, stock_kg, listed, name_variants "
                "FROM stock_items WHERE listed = true AND fish_id = %s",
                (args.fish_id,),
            )
        else:
            cur.execute(
                "SELECT fish_id AS id, name_en, name_bn, price_per_kg, stock_kg, listed, name_variants "
                "FROM stock_items"
            )
        all_items = [dict(row) for row in cur.fetchall()]

    if args.fish_id and not all_items:
        raise ValueError(f"No listed fish found for id '{args.fish_id}'.")

    images_by_fish = get_images_for_all_fish()
    for item in all_items:
        item["image_urls"] = images_by_fish.get(item["id"], [])

    listed_items = [item for item in all_items if item.get("listed", True)]
    if not args.query_text.strip():
        return {"items": listed_items}

    needle = args.query_text.casefold()
    matched_all = [item for item in all_items if _matches_fish(item, args.query_text, needle)]

    if matched_all:
        available = [
            item for item in matched_all
            if item.get("listed", True) and float(item.get("stock_kg") or 0) > 0
        ]
        if available:
            return {"items": available}
        return {"items": [], "out_of_stock": True}

    if _is_general_inventory_query(args.query_text):
        available_listed = [
            item for item in listed_items if float(item.get("stock_kg") or 0) > 0
        ]
        return {"items": available_listed}

    return {"items": [], "not_found": True}



def lookup_order_status(order_id: str) -> dict[str, Any]:
    args = _validate(OrderStatusInput, {"order_id": order_id})
    numeric = args.order_id.upper().removeprefix("FF-").strip()
    if not numeric.isdigit():
        return {"found": False, "order_id": args.order_id}
    with get_cursor() as cur:
        cur.execute(
            "SELECT id, status, area, items, staff_note FROM orders WHERE id = %s",
            (int(numeric),),
        )
        order = cur.fetchone()
    if order is None:
        return {"found": False, "order_id": f"FF-{numeric}"}
    order_dict = dict(order)
    order_dict["order_id"] = f"FF-{order_dict['id']}"
    return {"found": True, "order": order_dict}


def prepare_order_request(
    items: list[dict[str, Any]],
    area: str,
    customer_name: str,
    customer_phone: str,
    bkash_transaction_id: str,
    customer_note: str = "",
    delivery_charge: float = 0.0,
) -> dict[str, Any]:
    args = _validate(
        PrepareOrderInput,
        {
            "items": items,
            "area": area,
            "delivery_charge": delivery_charge,
            "customer_name": customer_name,
            "customer_phone": customer_phone,
            "bkash_transaction_id": bkash_transaction_id,
            "customer_note": customer_note,
        },
    )

    with get_cursor() as cur:
        cur.execute("SELECT fish_id, price_per_kg FROM stock_items WHERE listed = true")
        stock = {row["fish_id"]: row["price_per_kg"] for row in cur.fetchall()}

    unknown = [item.fish_id for item in args.items if item.fish_id not in stock]
    if unknown:
        raise ValueError(f"Unknown or unlisted fish id(s): {', '.join(unknown)}")

    priced_items = []
    total_price = 0.0
    for item in args.items:
        price = float(stock[item.fish_id])
        line_total = price * item.quantity_kg
        total_price += line_total
        priced_items.append(
            {"fish_id": item.fish_id, "quantity_kg": item.quantity_kg, "price_per_kg": price}
        )
    total_price += float(args.delivery_charge)

    with get_cursor(commit=True) as cur:
        cur.execute(
            """
            INSERT INTO customers (name, phone, area)
            VALUES (%s, %s, %s)
            ON CONFLICT (phone) DO UPDATE SET
                name = EXCLUDED.name,
                area = EXCLUDED.area,
                orders_count = customers.orders_count + 1
            RETURNING id
            """,
            (args.customer_name, args.customer_phone, args.area),
        )
        customer_id = cur.fetchone()["id"]

        cur.execute(
            """
            INSERT INTO orders (customer_id, items, area, note, status, total_price, bkash_transaction_id)
            VALUES (%s, %s, %s, %s, 'pending_review', %s, %s)
            RETURNING id
            """,
            (customer_id, json.dumps(priced_items), args.area, args.customer_note, total_price, args.bkash_transaction_id),
        )
        order_id = cur.fetchone()["id"]

    try:
        notify_staff_new_order(f"FF-{order_id}", total_price)
    except Exception:
        pass  # never let a push failure break order creation

    return {
        "status": "pending_review",
        "order_id": f"FF-{order_id}",
        "message": "Saved for staff review only; this is not a confirmed order.",
        "area": args.area,
        "delivery_charge": float(args.delivery_charge),
        "items": priced_items,
        "total_price": total_price,
        "bkash_transaction_id": args.bkash_transaction_id,
        "customer_note": args.customer_note,
    }
